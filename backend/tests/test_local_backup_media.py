import hashlib
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services import local_backup


class _Query:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows


class _LocalMediaDatabase:
    def __init__(self, event_rows, camera_rows, *, profile="local"):
        self.ai_event = SimpleNamespace(
            screenshot_path=object(),
            event_metadata=object(),
        )
        self.camera = SimpleNamespace(
            camera_type=object(),
            stream_url=object(),
        )
        self.info = {
            "aeroguard_runtime_profile": profile,
            "aeroguard_models": SimpleNamespace(
                AIEvent=self.ai_event,
                Camera=self.camera,
            ),
        }
        self._event_rows = event_rows
        self._camera_rows = camera_rows

    def query(self, *columns):
        if columns[0] is self.ai_event.screenshot_path:
            return _Query(self._event_rows)
        return _Query(self._camera_rows)


def _file(path: Path, content: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def test_collect_referenced_local_media_and_create_verified_snapshot(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("AEROGUARD_DATA_DIR", str(tmp_path / "data"))
    upload_root = tmp_path / "data" / "uploads"
    screenshot = _file(upload_root / "ai_events" / "event.jpg", b"event-image")
    secondary = _file(upload_root / "ai_events" / "secondary.jpg", b"second-image")
    video = _file(upload_root / "videos" / "camera.mp4", b"video-data")
    db = _LocalMediaDatabase(
        [
            (
                str(screenshot),
                {"screenshot_paths": [str(secondary)]},
            )
        ],
        [("UPLOAD", str(video)), ("LIVE", "rtsp://camera.local/stream")],
    )

    media = local_backup.collect_referenced_media(db)
    assert [item.path for item in media] == [
        "ai_events/event.jpg",
        "ai_events/secondary.jpg",
        "videos/camera.mp4",
    ]

    destination = tmp_path / "backup" / "media"
    manifest = local_backup.snapshot_media_files(media, destination)
    local_backup.verify_media_snapshot(manifest, destination)
    assert manifest[0] == {
        "path": "ai_events/event.jpg",
        "size": len(b"event-image"),
        "sha256": hashlib.sha256(b"event-image").hexdigest(),
    }


def test_media_collection_rejects_non_local_database(tmp_path, monkeypatch):
    monkeypatch.setenv("AEROGUARD_DATA_DIR", str(tmp_path))
    db = _LocalMediaDatabase([], [], profile="central")

    with pytest.raises(local_backup.LocalBackupError) as error:
        local_backup.collect_referenced_media(db)

    assert error.value.code == "local_runtime_required"


@pytest.mark.parametrize(
    "reference",
    [
        "../outside.jpg",
        "ai_events/../../outside.jpg",
        "ai_events\\..\\outside.jpg",
    ],
)
def test_media_resolution_rejects_traversal(tmp_path, reference):
    upload_root = tmp_path / "uploads"
    upload_root.mkdir()

    with pytest.raises(local_backup.LocalBackupError) as error:
        local_backup.resolve_media_file(reference, upload_root)

    assert error.value.code == "media_path_traversal"


def test_media_resolution_rejects_missing_or_external_references(tmp_path):
    upload_root = tmp_path / "uploads"
    upload_root.mkdir()
    outside = _file(tmp_path / "outside.jpg", b"outside")

    for reference, code in (
        ("ai_events/missing.jpg", "media_path_outside_root"),
        (str(outside), "media_path_outside_root"),
    ):
        with pytest.raises(local_backup.LocalBackupError) as error:
            local_backup.resolve_media_file(reference, upload_root)
        assert error.value.code == code


def test_media_snapshot_detects_source_change_during_capture(
    tmp_path, monkeypatch
):
    source = _file(tmp_path / "uploads" / "ai_events" / "event.jpg", b"before")
    media = local_backup.resolve_media_file(str(source), tmp_path / "uploads")
    original_hash_file = local_backup._sha256_file
    hash_calls = 0

    def mutate_before_source_recheck(path):
        nonlocal hash_calls
        hash_calls += 1
        if hash_calls == 1:
            source.write_bytes(b"changed")
        return original_hash_file(path)

    monkeypatch.setattr(local_backup, "_sha256_file", mutate_before_source_recheck)

    with pytest.raises(local_backup.LocalBackupError) as error:
        local_backup.snapshot_media_files(
            [media],
            tmp_path / "backup" / "media",
        )

    assert error.value.code == "media_changed_during_backup"
    assert not (tmp_path / "backup" / "media" / "ai_events" / "event.jpg").exists()


def test_media_snapshot_verification_rejects_tampered_file_and_manifest(
    tmp_path,
):
    source = _file(tmp_path / "uploads" / "ai_events" / "event.jpg", b"image")
    media = local_backup.resolve_media_file(str(source), tmp_path / "uploads")
    destination = tmp_path / "backup" / "media"
    manifest = local_backup.snapshot_media_files([media], destination)
    (destination / "ai_events" / "event.jpg").write_bytes(b"tampered")

    with pytest.raises(local_backup.LocalBackupError) as tampered_file:
        local_backup.verify_media_snapshot(manifest, destination)
    assert tampered_file.value.code == "media_checksum_mismatch"

    with pytest.raises(local_backup.LocalBackupError) as traversal:
        local_backup.verify_media_snapshot(
            [{"path": "../outside.jpg", "size": 1, "sha256": "0" * 64}],
            destination,
        )
    assert traversal.value.code == "media_manifest_invalid"


def test_snapshot_never_overwrites_existing_backup_file(tmp_path):
    source = _file(tmp_path / "uploads" / "ai_events" / "event.jpg", b"image")
    media = local_backup.resolve_media_file(str(source), tmp_path / "uploads")
    destination = tmp_path / "backup" / "media"
    existing = _file(destination / "ai_events" / "event.jpg", b"keep")

    with pytest.raises(local_backup.LocalBackupError) as error:
        local_backup.snapshot_media_files([media], destination)

    assert error.value.code == "media_destination_exists"
    assert existing.read_bytes() == b"keep"
