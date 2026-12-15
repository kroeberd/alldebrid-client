import json
import os
from pathlib import Path
from typing import List, Optional
from pydantic import BaseModel

CONFIG_PATH = Path(os.getenv("CONFIG_PATH", "/app/config/config.json"))


class AppSettings(BaseModel):
    # AllDebrid
    alldebrid_api_key: str = ""
    alldebrid_agent: str = "AllDebrid-Client"

    # Logging
    log_level: str = "INFO"
    log_pretty: bool = False
    log_format: str = "plain"

    # Database
    db_type: str = "sqlite"
    postgres_host: str = "alldebrid-postgres"
    postgres_port: int = 5432
    postgres_db: str = "alldebrid"
    postgres_user: str = "alldebrid"
    postgres_password: str = ""
    postgres_schema: str = "public"
    postgres_ssl: bool = False
    postgres_application_name: str = "alldebrid-client"

    # Folders
    watch_folder: str = "/app/data/watch"
    processed_folder: str = "/app/data/processed"
    download_folder: str = "/download"
    max_concurrent_downloads: int = 3
    max_speed_mbps: int = 0
    aria2_max_download_limit: int = 0  # bytes/s, 0=unlimited — persisted across restarts
    aria2_max_upload_limit: int = 0    # bytes/s, 0=unlimited

    # Download delivery
    download_client: str = "aria2"  # "aria2" or "symlink"
    # Symlink downloader: instead of downloading files via aria2, create symlinks
    # pointing to the AllDebrid CDN unlocked URLs inside symlink_path.
    # Useful for setups with an rclone AllDebrid mount where the cloud storage is
    # directly accessible. Leave empty to use the main download_folder.
    symlink_path: str = ""
    aria2_mode: str = "builtin"  # built-in is the default; no extra setup required
    aria2_url: str = "http://127.0.0.1:6800/jsonrpc"
    aria2_secret: str = ""
    aria2_download_path: str = ""
    aria2_builtin_auto_start: bool = True
    aria2_builtin_port: int = 6800
    aria2_builtin_log_file: str = "/app/data/aria2/aria2.log"
    aria2_builtin_log_max_mb: int = 25
    aria2_builtin_log_backups: int = 3
    aria2_builtin_session_file: str = "/app/data/aria2/aria2.session"
    aria2_operation_timeout_seconds: int = 15
    aria2_start_paused: bool = False
    aria2_poll_interval_seconds: int = 1  # fast polling for responsive dispatch
    aria2_max_active_downloads: int = 3
    aria2_purge_interval_minutes: int = 5  # purge completed results more often to free RAM
    aria2_max_download_result: int = 20  # lower = less RAM for completed download metadata
    aria2_keep_unfinished_download_result: bool = False
    aria2_waiting_window: int = 100
    aria2_stopped_window: int = 100
    aria2_split: int = 16             # segments per file — more = faster on fast connections
    aria2_min_split_size: str = "10M"  # split files >40 MB with split=16 (aria2 default)
    aria2_max_connection_per_server: int = 16  # parallel connections per server
    aria2_disk_cache: str = "64M"  # 64 MiB write buffer; reduces FUSE/NFS round-trips and syscall overhead
    aria2_file_allocation: str = "falloc"  # prealloc disk space for fewer write syscalls; use 'none' on FUSE/NFSa2
    aria2_continue_downloads: bool = True
    aria2_lowest_speed_limit: str = "0"

    # Sonarr integration
    sonarr_enabled: bool = False
    sonarr_url: str = ""
    sonarr_api_key: str = ""

    # Radarr integration
    radarr_enabled: bool = False
    radarr_url: str = ""
    radarr_api_key: str = ""

    # Discord
    discord_webhook_url: str = ""
    discord_webhook_added: str = ""
    discord_username: str = "AllDebrid-Client"
    discord_avatar_url: str = ""  # Discord only accepts PNG/JPG/WEBP — SVG rejected
    discord_notify_added: bool = True
    discord_notify_finished: bool = True
    discord_notify_error: bool = True
    discord_notify_update: bool = True

    # Filters
    filters_enabled: bool = False
    blocked_extensions: List[str] = [
        ".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp",
        ".svg", ".ico", ".tiff", ".heic", ".nfo", ".sfv"
    ]
    blocked_keywords: List[str] = []
    min_file_size_mb: int = 0

    # ── Smart File Selection ──────────────────────────────────────────────────
    # Automatically block sample files, extras, and featurettes.
    # Works alongside blocked_keywords — enabling this adds the most common
    # sample/extra patterns without requiring manual keyword configuration.
    block_samples:    bool = False   # block files matching common sample patterns
    block_extras:     bool = False   # block extras / featurettes / behind-the-scenes

    # ── Generic Webhook Actions ───────────────────────────────────────────────
    # A generic HTTP webhook called on various torrent lifecycle events.
    # Payload is a JSON object with event type + torrent metadata.
    # Separate from Discord notifications.
    webhook_on_complete:    str = ""   # URL called when a torrent completes
    webhook_on_error:       str = ""   # URL called when a torrent errors
    webhook_on_added:       str = ""   # URL called when a torrent is added
    webhook_secret:         str = ""   # Optional Bearer token / secret header value

    # ── Plex / Jellyfin Post-Import ───────────────────────────────────────────
    # Trigger a library scan after a torrent is completed, so the media server
    # picks up the new files without manual intervention.
    plex_url:            str = ""   # e.g. http://192.168.1.10:32400
    plex_verify_ssl:     bool = False  # set True if Plex uses a valid CA-signed certificate
    jellyfin_verify_ssl: bool = False  # set True if Jellyfin uses a valid CA-signed certificate
    plex_token:          str = ""   # Plex X-Plex-Token
    plex_library_id:     str = ""   # Library section ID (empty = all libs)
    jellyfin_url:        str = ""   # e.g. http://192.168.1.10:8096
    jellyfin_api_key:    str = ""   # Jellyfin API key

    # ── Advanced Extraction ───────────────────────────────────────────────────
    # Optional password applied to all archive extractions (7z -p and unrar -p).
    # Leave empty if archives are not password-protected.
    extraction_password: str = ""

    # Deep aria2 filesystem sync
    # Interval in minutes (0 = disabled). Checks actual file presence on disk
    # independently of aria2 GID/status, resolving same-filename-different-folder issues.
    aria2_deep_sync_interval_minutes: int = 10
    # Periodic built-in aria2 restart to reclaim glibc malloc arena memory.
    # aria2 uses glibc malloc which retains freed pages in arenas even with
    # MALLOC_ARENA_MAX=1. A periodic restart fully resets the process heap.
    # Set to 0 to disable. Downloads are recovered from DB within 1 poll cycle.
    aria2_restart_interval_hours: float = 0  # 0 = disabled; recommended: 4-8h
    # disk-cache for built-in aria2. Set to 0 for native filesystems (ext4/XFS).
    # Set to 16M or higher for FUSE-based mounts (mergerfs, NFS, SMB) to reduce
    # FUSE round-trips and actually lower aria2 heap usage.

    # Polling
    poll_interval_seconds: int = 30
    watch_interval_seconds: int = 10
    paused: bool = False

    # Rate limiting — AllDebrid API calls per minute (0 = unlimited)
    alldebrid_rate_limit_per_minute: int = 60

    # Auto-restart stuck downloads
    # Torrents stuck in queued/downloading for longer than this are reset (0 = disabled)
    stuck_download_timeout_hours: int = 6
    # Full AllDebrid reconciliation interval (minutes) — syncs ALL torrents incl. error/queued
    full_sync_interval_minutes: int = 5

    # Backups
    backup_enabled: bool = True
    backup_folder: str = "/app/data/backups"
    backup_keep_days: int = 7
    backup_interval_hours: int = 24

    # Database maintenance
    db_backup_enabled: bool = True
    db_backup_folder: str = "/app/data/db-backups"
    db_backup_keep_days: int = 7
    db_wipe_enabled: bool = False
    db_backup_before_wipe: bool = True

    # Post-download extraction
    # qBit emulation: report finished torrents as "stopped, seed limit reached" so that
    # Sonarr/Radarr MOVE the files on import (and remove the torrent) instead of copying.
    qbit_import_move: bool = False
    # Import magnets that exist on the AllDebrid account but were not added through
    # this client (source "alldebrid_existing") and download them. Off = only torrents
    # requested via this client (UI, watch folder, Sonarr/Radarr, Jackett...) are handled.
    import_existing_alldebrid: bool = True
    extract_enabled: bool = False          # auto-extract archives after download
    extract_delete_archive: bool = True    # delete archive after successful extraction
    extract_max_concurrent: int = 1        # max parallel extractions
    discord_notify_extract: bool = True    # Discord notification after extraction

    # AllDebrid upload retry (statusCode 5 = upload failed)
    upload_fail_retry_count: int = 3   # max retries for statusCode 5
    upload_fail_retry_delay_minutes: int = 5  # minutes between retries

    # aria2 download retry on error
    # How many times to retry a failed aria2 download before giving up (0 = no retry)
    aria2_error_retry_count: int = 3
    # Seconds to wait between retries
    aria2_error_retry_delay_seconds: int = 60

    # Labels / categories (comma-separated, empty = disabled)
    torrent_labels: List[str] = []

    # ── FlexGet integration ───────────────────────────────────────────────────
    flexget_enabled: bool = False
    flexget_url: str = "http://localhost:5050"
    flexget_api_key: str = ""
    # Comma-separated task names to run (empty = all tasks)
    flexget_tasks_raw: str = ""
    # Webhook URL for FlexGet events (separate from Discord)
    flexget_webhook_url: str = ""
    # JSON array of task schedule objects: [{task, interval_minutes, jitter_seconds, enabled}]
    flexget_task_schedules_json: str = "[]"
    # Minutes to wait before retrying when FlexGet is unreachable (0 = disabled)
    flexget_retry_delay_minutes: int = 5
    # Max seconds to wait for a single FlexGet task (0 = use default of 3600s = 1h)
    flexget_task_timeout_seconds: int = 0

    # Legacy schedule fields (kept for migration compatibility)
    flexget_schedule_minutes: int = 0
    flexget_jitter_seconds: int = 0

    # ── Jackett ───────────────────────────────────────────────────────────────
    jackett_enabled:    bool = False
    jackett_url:        str  = "http://localhost:9117"
    jackett_api_key:    str  = ""
    jackett_webhook_url: str = ""  # if empty, falls back to discord_webhook_url

    # ── Prowlarr ──────────────────────────────────────────────────────────────
    prowlarr_enabled:   bool = False
    prowlarr_url:       str  = "http://localhost:9696"
    prowlarr_api_key:   str  = ""

    # ── Statistics & Reporting ────────────────────────────────────────────────
    # How often to take a stats snapshot (minutes, 0 = disabled)
    stats_snapshot_interval_minutes: int = 60
    # How many days to keep snapshots
    stats_snapshot_keep_days: int = 30
    # Auto-report: interval in hours (0 = disabled)
    stats_report_interval_hours: int = 0
    update_check_interval_hours: int = 12
    # Report window in hours used for manual default display and scheduled reports
    stats_report_window_hours: int = 24
    # Webhook URL that receives automated reporting payloads
    stats_report_webhook_url: str = ""

    # ── Event log TTL ─────────────────────────────────────────────────────────
    # How many days to keep event log entries (0 = keep forever).
    # Only events are pruned — torrent rows are NEVER deleted by TTL, so
    # the unique hash constraint and status fields remain intact and prevent
    # duplicate downloads from being started.
    events_keep_days: int = 30

    # ── Authentication ────────────────────────────────────────────────────────
    # HTTP Basic Auth for the web UI and API (empty = disabled / open access).
    # Set both fields to enable password protection.
    auth_username: str = ""
    auth_password: str = ""

    # ── Disk space guard ─────────────────────────────────────────────────────
    # Minimum free disk space required (GB) on the download folder's filesystem.
    # 0 = disabled.
    #
    # When free space drops below this threshold:
    #   - New downloads are blocked (deferred, not errored)
    #   - Active aria2 downloads are PAUSED automatically
    #
    # When free space rises back above threshold + 0.5 GB hysteresis:
    #   - Paused-by-guard downloads are RESUMED automatically
    #
    # Checked every disk_guard_interval_seconds (default 60 s) — not on every
    # poll cycle — to avoid excessive stat() calls on FUSE/NFS mounts.
    #
    # Compatible with all filesystems: ext4, XFS, ZFS, Btrfs, FUSE, NFS,
    # Unraid's FUSE/shfs, and Windows (shutil fallback).
    min_free_disk_gb: float = 0

    # How often (seconds) to check free disk space. 30–120 is sensible.
    # Lower values = more responsive but more stat() calls on FUSE/NFS.
    disk_guard_interval_seconds: int = 60

    # Hysteresis: resume paused downloads only when free space exceeds
    # min_free_disk_gb + disk_guard_resume_hysteresis_gb to prevent flapping.
    disk_guard_resume_hysteresis_gb: float = 0.5

    # ── Post-processing script ────────────────────────────────────────────────
    # Shell command to run after a torrent is fully downloaded and imported.
    # Supports the following placeholders:
    #   {name}        — torrent name
    #   {path}        — local download path (may be empty)
    #   {torrent_id}  — internal torrent ID
    #   {status}      — final status (completed)
    # Example: /scripts/notify.sh "{name}" "{path}"
    # Leave empty to disable.
    on_torrent_complete: str = ""

    # ── Rule Engine ───────────────────────────────────────────────────────────
    # JSON-serialised list of rules.  Each rule has an "if" condition dict and
    # a "then" action dict.  See services/rules.py for supported keys.
    # Example: [{"if":{"title_contains":"REMUX"},"then":{"priority":-10}}]
    rules_enabled: bool = False
    rules_list:    str  = "[]"

    # ── Saved Searches ────────────────────────────────────────────────────────
    # Interval in minutes for running saved searches (0 = disabled).
    saved_searches_interval_minutes: int = 60

    # ── Priority Queue — Starvation Prevention ────────────────────────────────
    # Every `priority_aging_interval_minutes` minutes, long-waiting torrents get
    # their priority bumped by `priority_aging_step` so they are never starved.
    # Set interval=0 to disable.
    priority_aging_interval_minutes:  int = 15
    priority_aging_threshold_minutes: int = 60   # min wait before aging kicks in
    priority_aging_step:              int = 1    # priority bump per aging cycle

    # ── Download Profiles ─────────────────────────────────────────────────────
    # JSON list of named download profiles.
    # Each: {"name":"...", "download_path":"...", "priority":0, "label":"..."}
    download_profiles: str = "[]"
    active_profile:    str = ""   # name of the active profile ("" = none)

    # ── Smart Scheduler ───────────────────────────────────────────────────────
    # Night-mode: reduce max downloads and apply a speed limit during off-hours.
    # Format: "HH:MM-HH:MM" in 24-h local time, e.g. "08:00-23:00" (day window).
    # Downloads outside this window are considered "night" and use night settings.
    bandwidth_day_window:     str = ""   # e.g. "08:00-23:00"; "" = always day
    bandwidth_night_max_dl:   int = 1    # max concurrent downloads at night
    bandwidth_night_speed_mbps: float = 0.0  # speed limit at night (0 = unlimited)



_settings: AppSettings = AppSettings()


def _build_effective_settings(loaded: dict) -> AppSettings:
    env_db_type = os.getenv("DB_TYPE", "").strip()
    if env_db_type:
        loaded["db_type"] = env_db_type
    return AppSettings(**{k: v for k, v in loaded.items() if k in AppSettings.model_fields})


def get_settings() -> AppSettings:
    return _settings


def load_settings() -> AppSettings:
    loaded: dict = {}
    if CONFIG_PATH.exists():
        try:
            with open(CONFIG_PATH, "r") as f:
                data = json.load(f)
            loaded = {k: v for k, v in data.items() if k in AppSettings.model_fields}
        except Exception as exc:
            import logging
            logging.getLogger("alldebrid.config").warning(
                "Config file could not be read (%s) — using defaults", exc
            )

    # ── Performance migration: upgrade old low-performance aria2 defaults ──
    # Versions < 1.8.30 shipped split=4 and max-connection-per-server=4 as a
    # memory-saving measure which unintentionally capped download speed to ~10%
    # of what AllDebrid links support.  If the config still has those values
    # (or 8, the intermediate UI default), bump them to 16 on first load.
    _PERF_UPGRADES = {
        "aria2_split":                    (4, 8, 16),   # old→mid→new
        "aria2_max_connection_per_server": (4, 8, 16),
    }
    for field, (old_low, old_mid, new_val) in _PERF_UPGRADES.items():
        stored = loaded.get(field)
        if stored in (old_low, old_mid):
            import logging
            logging.getLogger("alldebrid.config").info(
                "Config migration: %s %s → %s (performance upgrade)", field, stored, new_val
            )
            loaded[field] = new_val

    return _build_effective_settings(loaded)


def save_settings(s: AppSettings):
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    data = s.model_dump()
    if os.getenv("DB_TYPE") == "postgres_internal":
        data.pop("postgres_password", None)
    with open(CONFIG_PATH, "w") as f:
        json.dump(data, f, indent=2)


def apply_settings(s: AppSettings):
    global _settings
    _settings = s


_settings = load_settings()
settings = _settings
