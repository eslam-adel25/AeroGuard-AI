import os
from pathlib import Path


_BACKEND_ROOT = Path(__file__).resolve().parents[2]


def get_runtime_data_root() -> Path:
    configured_root = os.getenv("AEROGUARD_DATA_DIR")
    if configured_root and configured_root.strip():
        return Path(configured_root).expanduser().resolve()
    return _BACKEND_ROOT


def get_upload_root() -> Path:
    upload_root = get_runtime_data_root() / "uploads"
    upload_root.mkdir(parents=True, exist_ok=True)
    return upload_root


def get_upload_subdirectory(name: str) -> Path:
    if (
        not name
        or Path(name).name != name
        or "/" in name
        or "\\" in name
        or "\x00" in name
        or name in {".", ".."}
    ):
        raise ValueError("Upload directory name must be a single path component.")
    directory = get_upload_root() / name
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def get_log_root() -> Path:
    log_root = get_runtime_data_root() / "logs"
    log_root.mkdir(parents=True, exist_ok=True)
    return log_root
