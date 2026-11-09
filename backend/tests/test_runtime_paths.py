from pathlib import Path

from app import main
from app.api.v1 import uploads
from app.core import runtime_paths


def test_backend_api_port_defaults_and_uses_configured_port(monkeypatch):
    monkeypatch.delenv("AEROGUARD_API_PORT", raising=False)
    monkeypatch.delenv("PORT", raising=False)
    assert main._resolve_api_port() == 8000

    monkeypatch.setenv("AEROGUARD_API_PORT", "8011")
    assert main._resolve_api_port() == 8011


def test_backend_api_port_preserves_legacy_port_fallback(monkeypatch):
    monkeypatch.delenv("AEROGUARD_API_PORT", raising=False)
    monkeypatch.setenv("PORT", "8012")

    assert main._resolve_api_port() == 8012


def test_runtime_paths_default_to_backend_directories(monkeypatch):
    monkeypatch.delenv("AEROGUARD_DATA_DIR", raising=False)

    backend_root = Path(__file__).resolve().parents[1]

    assert runtime_paths.get_runtime_data_root() == backend_root
    assert runtime_paths.get_upload_root() == backend_root / "uploads"
    assert runtime_paths.get_upload_subdirectory("ai_events") == (
        backend_root / "uploads" / "ai_events"
    )
    assert runtime_paths.get_log_root() == backend_root / "logs"
    assert (backend_root / "uploads").is_dir()
    assert (backend_root / "logs").is_dir()


def test_runtime_paths_use_configured_data_directory(tmp_path, monkeypatch):
    data_root = tmp_path / "customer-data"
    monkeypatch.setenv("AEROGUARD_DATA_DIR", str(data_root))

    assert runtime_paths.get_runtime_data_root() == data_root
    assert runtime_paths.get_upload_root() == data_root / "uploads"
    assert runtime_paths.get_upload_subdirectory("videos") == (
        data_root / "uploads" / "videos"
    )
    assert runtime_paths.get_log_root() == data_root / "logs"
    assert (data_root / "uploads").is_dir()
    assert (data_root / "logs").is_dir()


def test_upload_subdirectory_rejects_path_components(tmp_path, monkeypatch):
    monkeypatch.setenv("AEROGUARD_DATA_DIR", str(tmp_path / "data"))

    for name in ("..", ".", "videos\\..", "videos/..", ""):
        try:
            runtime_paths.get_upload_subdirectory(name)
        except ValueError:
            pass
        else:
            raise AssertionError(f"Expected invalid upload subdirectory {name!r}")


def test_application_and_upload_api_share_upload_root_resolver(
    tmp_path, monkeypatch
):
    data_root = tmp_path / "shared-data"
    monkeypatch.setenv("AEROGUARD_DATA_DIR", str(data_root))

    assert main.get_upload_root is runtime_paths.get_upload_root
    assert uploads.get_upload_root is runtime_paths.get_upload_root
    assert main.get_upload_root() == uploads.get_upload_root()
    assert main.get_upload_root() == data_root / "uploads"
