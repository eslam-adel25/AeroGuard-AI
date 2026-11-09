import hashlib
import json
import os
import shutil
import zipfile
from contextlib import contextmanager
from pathlib import Path

import pytest

from app.services import local_backup_package as backup_package
from app.services.local_backup import MediaFile


class _MemoryProtector:
    def protect(self, key: bytes) -> bytes:
        return b"protected:" + key[::-1]

    def unprotect(self, protected_key: bytes) -> bytes:
        if not protected_key.startswith(b"protected:"):
            raise ValueError("invalid protected key")
        return protected_key.removeprefix(b"protected:")[::-1]


@contextmanager
def _quiesced():
    yield True


def _archive_factory(source: Path):
    def create(destination: Path) -> Path:
        shutil.copyfile(source, destination)
        return destination

    return create


def _source_media(root: Path) -> list[MediaFile]:
    path = root / "uploads" / "ai_events" / "event.jpg"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"event-image")
    return [
        backup_package.MediaFile(
            path="ai_events/event.jpg",
            size=len(b"event-image"),
            sha256=hashlib.sha256(b"event-image").hexdigest(),
            source_path=path,
        )
    ]


def _fake_pg_restore(path: Path) -> Path:
    path.write_text("test-only archive validator")
    return path


def _validating_subprocess(monkeypatch, *, returncode=0):
    class Result:
        def __init__(self):
            self.returncode = returncode
            self.stdout = b"database archive listing"
            self.stderr = b""

    calls = []

    def run(args, **kwargs):
        calls.append((args, kwargs))
        return Result()

    monkeypatch.setattr(backup_package.subprocess, "run", run)
    return calls


def test_encrypted_backup_package_contains_verified_db_and_media(
    tmp_path, monkeypatch
):
    db_dump = tmp_path / "database.dump"
    db_dump.write_bytes(b"custom-format-dump")
    output = tmp_path / "backups" / "backup.agbackup"
    restore_tool = _fake_pg_restore(tmp_path / "pg_restore.exe")
    calls = _validating_subprocess(monkeypatch)
    state = {"quiesced": False}

    @contextmanager
    def barrier():
        state["quiesced"] = True
        try:
            yield True
        finally:
            state["quiesced"] = False

    def create_database_archive(destination: Path) -> Path:
        assert state["quiesced"]
        return _archive_factory(db_dump)(destination)

    def collect_media() -> list[MediaFile]:
        assert state["quiesced"]
        return _source_media(tmp_path)

    created = backup_package.create_backup_package(
        database_archive_factory=create_database_archive,
        media_files_factory=collect_media,
        output_path=output,
        application_version="test",
        postgres_version="17.11",
        database_name="aeroguard_local",
        alembic_revision="c9317d50a6e2",
        protector=_MemoryProtector(),
        maintenance_barrier=barrier(),
    )

    manifest, staged_dump, staged_media = backup_package.validate_backup_package(
        backup_path=output,
        staging_directory=tmp_path / "restore-stage",
        protector=_MemoryProtector(),
        pg_restore_path=restore_tool,
    )
    assert created["complete"] is True
    assert manifest["database"]["runtime_profile"] == "local"
    assert manifest["consistency"] == "maintenance_quiesced_not_point_in_time"
    assert staged_dump.read_bytes() == db_dump.read_bytes()
    assert (staged_media / "ai_events" / "event.jpg").read_bytes() == b"event-image"
    assert calls[0][0][1] == "--list"
    assert calls[0][1]["shell"] is False


def test_backup_requires_confirmed_quiescence(tmp_path):
    db_dump = tmp_path / "database.dump"
    db_dump.write_bytes(b"dump")

    with pytest.raises(backup_package.LocalBackupPackageError) as error:
        backup_package.create_backup_package(
            database_archive_factory=_archive_factory(db_dump),
            media_files_factory=list,
            output_path=tmp_path / "backup.agbackup",
            application_version="test",
            postgres_version="17.11",
            database_name="aeroguard_local",
            alembic_revision="c9317d50a6e2",
            protector=_MemoryProtector(),
            maintenance_barrier=None,
        )

    assert error.value.code == "backup_quiescence_required"

    @contextmanager
    def not_quiesced():
        yield False

    with pytest.raises(backup_package.LocalBackupPackageError) as error:
        backup_package.create_backup_package(
            database_archive_factory=_archive_factory(db_dump),
            media_files_factory=list,
            output_path=tmp_path / "backup-2.agbackup",
            application_version="test",
            postgres_version="17.11",
            database_name="aeroguard_local",
            alembic_revision="c9317d50a6e2",
            protector=_MemoryProtector(),
            maintenance_barrier=not_quiesced(),
        )
    assert error.value.code == "backup_quiescence_unconfirmed"


def test_tampered_ciphertext_and_wrong_key_are_rejected(tmp_path, monkeypatch):
    db_dump = tmp_path / "database.dump"
    db_dump.write_bytes(b"dump")
    output = tmp_path / "backup.agbackup"
    backup_package.create_backup_package(
        database_archive_factory=_archive_factory(db_dump),
        media_files_factory=list,
        output_path=output,
        application_version="test",
        postgres_version="17.11",
        database_name="aeroguard_local",
        alembic_revision="c9317d50a6e2",
        protector=_MemoryProtector(),
        maintenance_barrier=_quiesced(),
    )
    restore_tool = _fake_pg_restore(tmp_path / "pg_restore.exe")
    original = output.read_bytes()
    changed = bytearray(original)
    changed[-17] ^= 0x40
    output.write_bytes(changed)
    with pytest.raises(backup_package.LocalBackupPackageError) as tampered:
        backup_package.validate_backup_package(
            backup_path=output,
            staging_directory=tmp_path / "tamper",
            protector=_MemoryProtector(),
            pg_restore_path=restore_tool,
        )
    assert tampered.value.code == "backup_authentication_failed"

    output.write_bytes(original)

    class _WrongProtector:
        def unprotect(self, _key):
            return os.urandom(32)

        def protect(self, key):
            return key

    with pytest.raises(backup_package.LocalBackupPackageError) as wrong_key:
        backup_package.validate_backup_package(
            backup_path=output,
            staging_directory=tmp_path / "wrong-key",
            protector=_WrongProtector(),
            pg_restore_path=restore_tool,
        )
    assert wrong_key.value.code == "backup_authentication_failed"


def test_invalid_header_and_duplicate_destination_are_rejected(tmp_path):
    malformed = tmp_path / "malformed.agbackup"
    malformed.write_bytes(b"not-a-backup")
    with pytest.raises(backup_package.LocalBackupPackageError) as invalid:
        backup_package.validate_backup_package(
            backup_path=malformed,
            staging_directory=tmp_path / "malformed-stage",
            protector=_MemoryProtector(),
            pg_restore_path=_fake_pg_restore(tmp_path / "pg_restore.exe"),
        )
    assert invalid.value.code == "backup_format_invalid"

    dump = tmp_path / "database.dump"
    dump.write_bytes(b"dump")
    output = tmp_path / "existing.agbackup"
    output.write_bytes(b"keep")
    with pytest.raises(backup_package.LocalBackupPackageError) as duplicate:
        backup_package.create_backup_package(
            database_archive_factory=_archive_factory(dump),
            media_files_factory=list,
            output_path=output,
            application_version="test",
            postgres_version="17.11",
            database_name="aeroguard_local",
            alembic_revision="c9317d50a6e2",
            protector=_MemoryProtector(),
            maintenance_barrier=_quiesced(),
        )
    assert duplicate.value.code == "backup_already_exists"
    assert output.read_bytes() == b"keep"


def test_corrupt_database_archive_is_rejected(monkeypatch, tmp_path):
    db_dump = tmp_path / "database.dump"
    db_dump.write_bytes(b"dump")
    output = tmp_path / "backup.agbackup"
    backup_package.create_backup_package(
        database_archive_factory=_archive_factory(db_dump),
        media_files_factory=list,
        output_path=output,
        application_version="test",
        postgres_version="17.11",
        database_name="aeroguard_local",
        alembic_revision="c9317d50a6e2",
        protector=_MemoryProtector(),
        maintenance_barrier=_quiesced(),
    )
    restore_tool = _fake_pg_restore(tmp_path / "pg_restore.exe")
    calls = _validating_subprocess(monkeypatch, returncode=1)

    with pytest.raises(backup_package.LocalBackupPackageError) as error:
        backup_package.validate_backup_package(
            backup_path=output,
            staging_directory=tmp_path / "invalid-dump",
            protector=_MemoryProtector(),
            pg_restore_path=restore_tool,
        )

    assert error.value.code == "database_archive_invalid"
    assert calls


def test_malformed_media_manifest_is_rejected_without_attribute_error(tmp_path):
    database_dump = b"dump"
    manifest = {
        "format_version": 1,
        "backup_id": "a" * 32,
        "created_at": "2025-01-01T00:00:00+00:00",
        "application_version": "test",
        "postgres_version": "17.11",
        "database": {"runtime_profile": "local", "name": "aeroguard_local"},
        "alembic_revision": "c9317d50a6e2",
        "database_archive": "database.dump",
        "database_size": len(database_dump),
        "database_sha256": hashlib.sha256(database_dump).hexdigest(),
        "media": ["not-an-entry"],
        "media_file_count": 1,
        "media_total_size": 0,
        "complete": True,
        "consistency": "maintenance_quiesced_not_point_in_time",
    }
    archive_path = tmp_path / "malformed.zip"
    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.writestr("database.dump", database_dump)
        archive.writestr("manifest.json", json.dumps(manifest))

    with pytest.raises(backup_package.LocalBackupPackageError) as error:
        backup_package._verify_archive_contents(archive_path, tmp_path / "stage")

    assert error.value.code == "backup_manifest_invalid"


@pytest.mark.skipif(os.name != "nt", reason="DPAPI is available only on Windows")
def test_windows_dpapi_protects_and_recovers_backup_key():
    protector = backup_package.WindowsDpapiKeyProtector()
    key = os.urandom(32)
    protected = protector.protect(key)

    assert protected != key
    assert protector.unprotect(protected) == key
