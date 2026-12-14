"""Regression tests for the v1.9.10 audit fixes (no network, no DB)."""
from __future__ import annotations

import inspect


def test_secret_fields_cover_credentials_only():
    from api.routes import _secret_fields
    names = ["alldebrid_api_key", "auth_password", "discord_webhook_url", "webhook_secret",
             "plex_token", "download_folder", "sonarr_enabled", "extraction_password"]
    assert set(_secret_fields(names)) == {
        "alldebrid_api_key", "auth_password", "discord_webhook_url", "webhook_secret", "plex_token"}


def test_qbit_files_query_uses_existing_columns():
    from api import qbit
    src = inspect.getsource(qbit.qbit_torrent_files)
    assert "download_folder" not in src
    assert "status" in src


def test_qbit_delete_does_not_pass_unknown_kwarg():
    from api import qbit
    from services.manager_v2 import TorrentManager
    assert "delete_files" not in inspect.signature(TorrentManager.delete_torrent).parameters
    assert "delete_files=" not in inspect.getsource(qbit.qbit_torrents_delete)


def test_qbit_create_category_route_exists():
    from api import qbit
    paths = {r.path for r in qbit.router.routes}
    assert "/torrents/createCategory" in paths


def test_qbit_category_comes_from_label():
    from api.qbit import _torrent_row_to_qbit
    out = _torrent_row_to_qbit({"hash": "a" * 40, "status": "completed", "label": "tv", "source": "qbit"})
    assert out["category"] == "tv"


def test_qbit_info_excludes_deleted_rows():
    import inspect
    from api import qbit
    assert "status != 'deleted'" in inspect.getsource(qbit.qbit_torrents_info)
