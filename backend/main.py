import asyncio
import logging
import os
import secrets
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, Request, Response
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware

from api.routes import router
from api.qbit import router as qbit_router
from core.config import get_settings as _get_log_settings
from core.logging_utils import configure_logging, log_startup_banner, sanitize_exception, sanitize_log_value
from core.scheduler import start_scheduler, stop_scheduler
from core.version import read_version
from db.database import init_db, _is_postgres, DB_PATH
from services.aria2_runtime import runtime as aria2_runtime
from services.manager_v2 import manager

_log_cfg = _get_log_settings()
configure_logging(
    getattr(_log_cfg, "log_level", "INFO"),
    bool(getattr(_log_cfg, "log_pretty", False)),
    getattr(_log_cfg, "log_format", "plain"),
)
logger = logging.getLogger("alldebrid.main")

# PostgreSQL connection attempts on startup
_PG_CONNECT_RETRIES = 15
_PG_CONNECT_DELAY   = 10.0  # seconds between attempts (15 × 10s = 150s max wait)


async def _sync_sqlite_to_pg_on_startup() -> int:
    """
    At startup with PostgreSQL active: checks each table for rows that exist
    in SQLite but are missing in PostgreSQL (identified by primary key / hash).
    Copies missing rows without touching existing PG data.
    Returns total number of rows copied.
    """
    import aiosqlite
    from db.database import DB_PATH, _build_dsn
    try:
        import asyncpg
    except ImportError:
        return 0

    if not DB_PATH.exists():
        return 0

    dsn  = _build_dsn()
    try:
        pg = await asyncpg.connect(dsn, timeout=10)
    except Exception as exc:
        logger.warning("Startup sync: cannot connect to PostgreSQL: %s", sanitize_exception(exc))
        return 0

    total_synced = 0
    try:
        async with aiosqlite.connect(DB_PATH, timeout=30) as sl:
            sl.row_factory = aiosqlite.Row

            # ── torrents ────────────────────────────────────────────────────
            sl_rows = await (await sl.execute("SELECT * FROM torrents")).fetchall()
            for row in sl_rows:
                exists = await pg.fetchval(
                    "SELECT 1 FROM torrents WHERE hash=$1", row["hash"]
                )
                if not exists:
                    try:
                        await pg.execute(
                            """INSERT INTO torrents
                               (hash, name, magnet, status, alldebrid_id, size_bytes,
                                progress, download_url, local_path, source,
                                provider_status, provider_status_code, polling_failures,
                                download_client, label, priority, error_message,
                                created_at, updated_at, completed_at)
                               VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16,$17,$18,$19,$20)
                               ON CONFLICT (hash) DO NOTHING""",
                            row["hash"], row["name"], row["magnet"], row["status"],
                            row["alldebrid_id"], row["size_bytes"], row["progress"],
                            row["download_url"], row["local_path"], row["source"],
                            row["provider_status"], row["provider_status_code"],
                            row["polling_failures"], row["download_client"],
                            row["label"], row["priority"], row["error_message"],
                            row["created_at"], row["updated_at"], row["completed_at"],
                        )
                        total_synced += 1
                        logger.debug("Startup sync: copied torrent hash=%s", row["hash"])
                    except Exception as exc:
                        logger.debug("Startup sync: skip torrent %s: %s", row["hash"], sanitize_exception(exc))

            # ── events ──────────────────────────────────────────────────────
            # Events are append-only — copy any not yet in PG
            pg_event_count = await pg.fetchval("SELECT COUNT(*) FROM events")
            sl_events = await (await sl.execute("SELECT * FROM events ORDER BY id")).fetchall()
            if pg_event_count < len(sl_events):
                for ev in sl_events[pg_event_count:]:
                    try:
                        # Get PG torrent_id from hash
                        if ev["torrent_id"]:
                            sl_t = await (await sl.execute(
                                "SELECT hash FROM torrents WHERE id=?", (ev["torrent_id"],)
                            )).fetchone()
                            pg_tid = await pg.fetchval(
                                "SELECT id FROM torrents WHERE hash=$1",
                                sl_t["hash"] if sl_t else None
                            ) if sl_t else None
                        else:
                            pg_tid = None
                        await pg.execute(
                            "INSERT INTO events (torrent_id, level, message, created_at) "
                            "VALUES ($1,$2,$3,$4) ON CONFLICT DO NOTHING",
                            pg_tid, ev["level"], ev["message"], ev["created_at"],
                        )
                        total_synced += 1
                    except Exception as exc:
                        logger.debug("Startup sync: skip event %s: %s", ev["id"], exc)

    except Exception as exc:
        logger.warning("Startup sync error: %s", sanitize_exception(exc))
    finally:
        await pg.close()

    return total_synced


async def _wait_for_postgres() -> bool:
    """
    Waits until PostgreSQL is reachable.
    Returns True if connected, False after all retries are exhausted.
    Never raises — the caller decides whether to fall back to SQLite.
    """
    from db.database import _build_dsn
    try:
        import asyncpg  # type: ignore
    except ImportError:
        logger.error("asyncpg not installed — cannot connect to PostgreSQL")
        return False

    dsn = _build_dsn()
    for attempt in range(1, _PG_CONNECT_RETRIES + 1):
        try:
            conn = await asyncpg.connect(dsn, timeout=10)
            await conn.close()
            logger.info("PostgreSQL ready (attempt %d/%d)", attempt, _PG_CONNECT_RETRIES)
            return True
        except Exception as exc:
            remaining = _PG_CONNECT_RETRIES - attempt
            if remaining == 0:
                logger.warning(
                    "PostgreSQL not reachable after %d attempts: %s",
                    _PG_CONNECT_RETRIES, sanitize_exception(exc),
                )
                return False
            logger.warning(
                "Waiting for PostgreSQL (attempt %d/%d, %d remaining): %s",
                attempt, _PG_CONNECT_RETRIES, remaining, sanitize_exception(exc),
            )
            await asyncio.sleep(_PG_CONNECT_DELAY)
    return False


def _fallback_to_sqlite():
    """
    Switches the application to SQLite when PostgreSQL is not reachable.
    Updates the live settings in-place and logs a clear warning.
    """
    from core.config import get_settings, apply_settings
    cfg = get_settings()
    logger.warning(
        "PostgreSQL unreachable - falling back to SQLite. "
        "Data will be stored in %s. "
        "Restart with a reachable PostgreSQL instance to use PG.",
        DB_PATH,
    )
    # Switch active settings to SQLite without touching config.json
    new_cfg = cfg.model_copy(update={"db_type": "sqlite"})
    apply_settings(new_cfg)


async def _reset_stuck_downloads_sqlite():
    """Resets torrents that were stuck in 'downloading' state when the app last stopped."""
    import aiosqlite as _aiosqlite
    async with _aiosqlite.connect(DB_PATH, timeout=30) as _db:
        _db.row_factory = _aiosqlite.Row
        stuck = await (await _db.execute(
            """SELECT id, alldebrid_id, name FROM torrents
               WHERE status='downloading'
                 AND id NOT IN (SELECT DISTINCT torrent_id FROM download_files)"""
        )).fetchall()
        for row in stuck:
            await _db.execute(
                "UPDATE torrents SET status='ready', updated_at=CURRENT_TIMESTAMP WHERE id=?",
                (row["id"],),
            )
            await _db.execute(
                "INSERT INTO events (torrent_id, level, message) VALUES (?, 'warn', ?)",
                (row["id"], "Recovered stuck download on startup — re-queuing"),
            )
            logger.info("Startup: reset stuck torrent %s (%s)", row["id"], row["name"])
        await _db.commit()
    return list(stuck)


async def _startup_sync_sqlite_to_postgres() -> dict:
    """
    Startup consistency check: ensures all data from SQLite is present in PostgreSQL.

    Compares row counts per table. If SQLite has more rows than PostgreSQL
    (e.g. after a PG outage where writes went to SQLite fallback, or first-time
    switch to PG), the missing rows are migrated automatically.

    Only runs when PostgreSQL is the active backend.
    Returns a dict with per-table results.
    """
    from db.database import _build_dsn, DB_PATH
    from db.migration import migrate_sqlite_to_postgres, MIGRATION_TABLES
    import aiosqlite as _aiosqlite

    if not DB_PATH.exists():
        logger.info("Startup sync: no SQLite file found, skipping")
        return {}

    results = {}
    needs_migration = False

    try:
        import asyncpg
        dsn = _build_dsn()
        pg_conn = await asyncpg.connect(dsn, timeout=10)
        try:
            for table in MIGRATION_TABLES:
                try:
                    pg_row  = await pg_conn.fetchrow(f"SELECT COUNT(*) AS cnt FROM {table}")
                    pg_cnt  = int(pg_row["cnt"] or 0)
                except Exception:
                    pg_cnt = 0

                async with _aiosqlite.connect(DB_PATH, timeout=10) as sl:
                    cur = await sl.execute(f"SELECT COUNT(*) FROM {table}")
                    row = await cur.fetchone()
                    sl_cnt = int(row[0] or 0) if row else 0

                results[table] = {"sqlite": sl_cnt, "postgres": pg_cnt}
                if sl_cnt > pg_cnt:
                    logger.warning(
                        "Startup sync: table '%s' — SQLite has %d rows, PostgreSQL has %d → migration needed",
                        table, sl_cnt, pg_cnt,
                    )
                    needs_migration = True
                else:
                    logger.info(
                        "Startup sync: table '%s' OK (SQLite %d, PostgreSQL %d)",
                        table, sl_cnt, pg_cnt,
                    )
        finally:
            await pg_conn.close()
    except Exception as exc:
        logger.warning("Startup sync: count check failed: %s", sanitize_exception(exc))
        return {}

    if not needs_migration:
        logger.info("Startup sync: all tables consistent — no migration needed")
        return results

    logger.info("Startup sync: migrating missing data from SQLite to PostgreSQL (force=True)...")
    try:
        dsn = _build_dsn()
        result = await migrate_sqlite_to_postgres(DB_PATH, dsn, force=True, dry_run=False)
        if result.success:
            logger.info("Startup sync migration complete: %s", result.summary())
        else:
            logger.error("Startup sync migration failed: %s", result.error)
    except Exception as exc:
        logger.error("Startup sync migration error: %s", sanitize_exception(exc))

    return results


async def _reset_stuck_downloads_postgres():
    """Same logic as the SQLite variant, using asyncpg."""
    try:
        import asyncpg  # type: ignore
    except ImportError:
        return []
    from db.database import _build_dsn
    conn = await asyncpg.connect(_build_dsn())
    try:
        stuck = await conn.fetch(
            """SELECT id, alldebrid_id, name FROM torrents
               WHERE status='downloading'
                 AND id NOT IN (SELECT DISTINCT torrent_id FROM download_files)"""
        )
        for row in stuck:
            await conn.execute(
                "UPDATE torrents SET status='ready', updated_at=NOW() WHERE id=$1",
                row["id"],
            )
            await conn.execute(
                "INSERT INTO events (torrent_id, level, message) VALUES ($1, 'warn', $2)",
                row["id"], "Recovered stuck download on startup — re-queuing",
            )
            logger.info("Startup: reset stuck torrent %s (%s)", row["id"], row["name"])
    finally:
        await conn.close()
    return list(stuck)


@asynccontextmanager
async def lifespan(app: FastAPI):
    from core.version import read_version
    from core.config import get_settings as _gs
    _cfg = _gs()
    _db  = "PostgreSQL" if _is_postgres() else "SQLite"
    _dl  = "aria2 builtin" if getattr(_cfg, "aria2_mode", "builtin") == "builtin" else "aria2 external"
    _au  = "enabled" if (getattr(_cfg, "auth_username", "") and getattr(_cfg, "auth_password", "")) else "disabled"
    _ver = read_version()
    log_startup_banner(
        logger,
        version=_ver,
        mode="Docker / Unraid",
        database=_db,
        download_client=_dl,
        web_ui=f"http://0.0.0.0:{getattr(_cfg, 'port', 8080)}",
        auth=_au,
    )
    logger.info("Starting AllDebrid-Client v%s", _ver)
    if _au == "disabled":
        logger.warning(
            "SECURITY: web UI/API authentication is disabled (auth_username/auth_password unset). "
            "Anyone who can reach this port has full control. Enable auth in Settings or keep the port private."
        )

    # 0. Validate and sanitise config — fix obvious misconfigurations before anything else
    try:
        from core.config import get_settings, apply_settings, save_settings
        from core.config_validator import validate_and_sanitise
        _raw_cfg = get_settings()
        _clean_cfg = validate_and_sanitise(_raw_cfg)
        if _clean_cfg is not _raw_cfg:
            # Corrections were made — persist them so the user sees clean values
            save_settings(_clean_cfg)
            apply_settings(_clean_cfg)
            logger.info("Config sanitised and saved — check warnings above for details")
    except Exception as _ve:
        logger.warning("Config validation skipped due to error: %s", sanitize_exception(_ve))

    # 1. PostgreSQL: wait for readiness, fall back to SQLite if needed
    if _is_postgres():
        pg_ok = await _wait_for_postgres()
        if not pg_ok:
            _fallback_to_sqlite()
            # _is_postgres() now returns False

    # 2. Initialise schema (idempotent — safe on restart)
    # Note: init_db() always runs _init_db_sqlite() even in PG mode,
    # for WAL setup and backward compatibility with SQLite fallback operations.
    try:
        await init_db()
        logger.info("Database schema initialised (SQLite + %s)",
                    "PostgreSQL" if _is_postgres() else "SQLite only")
    except Exception as e:
        logger.error("Database initialisation failed: %s", sanitize_exception(e))
        if _is_postgres():
            # Last resort: fall back to SQLite
            _fallback_to_sqlite()
            await init_db()

    # 3. If PostgreSQL is active: sync missing rows from SQLite → PG on startup
    #    Ensures no data loss when switching backends or after a migration.
    if _is_postgres():
        try:
            synced = await _sync_sqlite_to_pg_on_startup()
            if synced:
                logger.info("Startup sync: %d row(s) copied from SQLite to PostgreSQL", synced)
        except Exception as exc:
            logger.warning("Startup SQLite to PostgreSQL sync failed (non-fatal): %s", sanitize_exception(exc))

    # 3b. Secondary startup sync: verify row counts match between SQLite and PostgreSQL
    if _is_postgres():
        try:
            sync_results = await _startup_sync_sqlite_to_postgres()
            if sync_results:
                for table, counts in sync_results.items():
                    if counts["sqlite"] > counts["postgres"]:
                        logger.warning(
                            "Startup sync result: %s — SQLite %d > PostgreSQL %d (migrated)",
                            table, counts["sqlite"], counts["postgres"],
                        )
        except Exception as e:
            logger.warning("Startup sync failed (non-fatal): %s", sanitize_exception(e))

    # 4. Reset stuck downloads
    try:
        if _is_postgres():
            stuck = await _reset_stuck_downloads_postgres()
        else:
            stuck = await _reset_stuck_downloads_sqlite()
        for row in stuck:
            if row["alldebrid_id"]:
                asyncio.create_task(
                    manager._start_download(row["id"], str(row["alldebrid_id"]), str(row["name"] or ""))
                )
    except Exception as e:
        logger.warning("Startup stuck-download cleanup failed: %s", sanitize_exception(e))

    # 5. Import existing AllDebrid magnets
    try:
        await manager.import_existing_magnets()
    except Exception as e:
        logger.warning("Initial AllDebrid import skipped: %s", sanitize_exception(e))

    # 6. Reconcile aria2 state on startup
    try:
        await aria2_runtime.ensure_started()
    except Exception as e:
        logger.warning("Built-in aria2 startup skipped: %s", sanitize_exception(e))

    try:
        await manager.reconcile_aria2_on_startup()
    except Exception as e:
        logger.warning("Startup aria2 reconciliation failed: %s", sanitize_exception(e))

    # 7. Apply aria2 memory tuning immediately on startup and run one cleanup pass
    try:
        await manager.run_aria2_housekeeping()
        logger.info("Startup aria2 housekeeping completed")
    except Exception as e:
        logger.warning("Startup aria2 housekeeping failed: %s", sanitize_exception(e))

    await start_scheduler()
    yield
    logger.info("Shutting down AllDebrid-Client...")
    await stop_scheduler()
    try:
        await aria2_runtime.stop()
    except Exception as e:
        logger.warning("Built-in aria2 shutdown failed: %s", sanitize_exception(e))


app = FastAPI(
    title="AllDebrid-Client",
    description=(
        "Self-hosted torrent automation via AllDebrid.\n\n"
        "## API structure\n\n"
        "| Prefix | Description |\n"
        "|--------|-------------|\n"
        "| `/api/` | Native AllDebrid-Client REST API |\n"
        "| `/api/v2/` | qBittorrent v4.3.2 Web API emulation (for Sonarr/Radarr) |\n\n"
        "Interactive docs: `/docs` (Swagger UI) · `/redoc` (ReDoc) · `/openapi.json`"
    ),
    version=read_version(),
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in os.getenv("CORS_ORIGINS", "*").split(",") if o.strip()],
    allow_credentials=False,  # "*" + credentials is unsafe; Basic Auth is not cookie-based
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Request-ID Middleware ──────────────────────────────────────────────────────
# Adds X-Request-ID to every response for log correlation.
# Reuses the client-provided ID if present, otherwise generates a new UUID4.

@app.middleware("http")
async def request_id_middleware(request: Request, call_next):
    req_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
    response = await call_next(request)
    response.headers["X-Request-ID"] = req_id
    return response

# ── Optional HTTP Basic Auth ───────────────────────────────────────────────────
# Enabled when auth_username AND auth_password are both set in config.
# The /api/stats endpoint is exempt so health-checkers don't need credentials.
_AUTH_EXEMPT = {"/api/stats", "/api/version", "/api/avatar"}

@app.middleware("http")
async def basic_auth_middleware(request: Request, call_next):
    from core.config import get_settings
    cfg = get_settings()
    username = str(getattr(cfg, "auth_username", "") or "").strip()
    password = str(getattr(cfg, "auth_password", "") or "").strip()

    # Auth disabled when either credential is empty
    if not username or not password:
        return await call_next(request)

    # Exempt health/version endpoints (e.g. Unraid health check)
    if request.url.path in _AUTH_EXEMPT:
        return await call_next(request)

    # qBittorrent emulation: /auth/login validates the credentials itself, and
    # later requests from Sonarr/Radarr carry the SID cookie it issued.
    if request.url.path == "/api/v2/auth/login":
        return await call_next(request)
    if request.url.path.startswith("/api/v2/"):
        from api.qbit import has_valid_session
        if has_valid_session(request):
            return await call_next(request)

    # Check Authorization header
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Basic "):
        import base64
        try:
            decoded = base64.b64decode(auth_header[6:]).decode("utf-8", errors="replace")
            provided_user, _, provided_pass = decoded.partition(":")
            user_ok = secrets.compare_digest(provided_user.encode(), username.encode())
            pass_ok = secrets.compare_digest(provided_pass.encode(), password.encode())
            if user_ok and pass_ok:
                return await call_next(request)
        except Exception:  # noqa: BLE001 — malformed auth header; fall through to 401
            pass

    return Response(
        content="Unauthorized",
        status_code=401,
        headers={"WWW-Authenticate": 'Basic realm="AllDebrid-Client"'},
    )

app.include_router(router, prefix="/api")
# qBittorrent v4.3.2 API emulation — allows Sonarr/Radarr to use AllDebrid-Client
# as a standard qBittorrent download client (host=this server, port=8080).
app.include_router(qbit_router, prefix="/api/v2")

# ── Static files ──────────────────────────────────────────────────────────────
_here = Path(__file__).parent
_candidates = []

_env = os.getenv("STATIC_DIR", "").strip()
if _env:
    _candidates.append(Path(_env))

_candidates.append(_here.parent / "frontend" / "static")
_candidates.append(Path("/app/frontend/static"))
_candidates.append(Path("/app/static"))


def _is_valid(p: Path) -> bool:
    return p.is_dir() and (p / "index.html").exists()


_static = next((p for p in _candidates if _is_valid(p)), None)

if _static is None:
    tried = ", ".join(str(p) for p in _candidates)
    raise RuntimeError(
        f"Frontend index.html not found. Tried: [{tried}]. "
        "Fix your Docker build or set STATIC_DIR."
    )

logger.info("Serving static files from: %s", sanitize_log_value(_static))
app.mount("/", StaticFiles(directory=str(_static), html=True), name="static")
