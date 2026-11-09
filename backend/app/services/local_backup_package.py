from __future__ import annotations

import base64
import binascii
import ctypes
import hashlib
import json
import os
import re
import shutil
import subprocess
import struct
import tempfile
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import BinaryIO, Callable, ContextManager, Protocol

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.exceptions import InvalidTag

from .local_backup import LocalBackupError, MediaFile, snapshot_media_files


_MAGIC = b"AEROGUARD-BACKUP\x01"
_FORMAT_VERSION = 1
_ALGORITHM = "AES-256-GCM"
_CHUNK_SIZE = 1024 * 1024
_MAX_HEADER_SIZE = 64 * 1024
_MAX_FILE_COUNT = 100_000
_MAX_MANIFEST_SIZE = 16 * 1024 * 1024
_MAX_ARCHIVE_UNCOMPRESSED_SIZE = 1024 * 1024 * 1024 * 1024


class LocalBackupPackageError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class BackupKeyProtector(Protocol):
    def protect(self, key: bytes) -> bytes: ...

    def unprotect(self, protected_key: bytes) -> bytes: ...


class WindowsDpapiKeyProtector:
    """Protect backup keys for the current Windows user with DPAPI."""

    _DESCRIPTION = "AeroGuard Local Backup AES-256-GCM key"

    @staticmethod
    def _transform(data: bytes, *, protect: bool) -> bytes:
        if os.name != "nt":
            raise LocalBackupPackageError(
                "dpapi_windows_required",
                "Windows DPAPI is required to protect Local backup keys.",
            )

        class DataBlob(ctypes.Structure):
            _fields_ = [
                ("cbData", ctypes.c_uint32),
                ("pbData", ctypes.POINTER(ctypes.c_ubyte)),
            ]

        input_buffer = ctypes.create_string_buffer(data)
        input_blob = DataBlob(
            len(data),
            ctypes.cast(input_buffer, ctypes.POINTER(ctypes.c_ubyte)),
        )
        output_blob = DataBlob()
        crypt32 = ctypes.WinDLL("Crypt32.dll", use_last_error=True)
        if protect:
            transform = crypt32.CryptProtectData
            transform.argtypes = [
                ctypes.POINTER(DataBlob),
                ctypes.c_wchar_p,
                ctypes.POINTER(DataBlob),
                ctypes.c_void_p,
                ctypes.c_void_p,
                ctypes.c_uint32,
                ctypes.POINTER(DataBlob),
            ]
            transform.restype = ctypes.c_int
            succeeded = transform(
                ctypes.byref(input_blob),
                WindowsDpapiKeyProtector._DESCRIPTION,
                None,
                None,
                None,
                0x1,
                ctypes.byref(output_blob),
            )
        else:
            transform = crypt32.CryptUnprotectData
            transform.argtypes = [
                ctypes.POINTER(DataBlob),
                ctypes.POINTER(ctypes.c_wchar_p),
                ctypes.POINTER(DataBlob),
                ctypes.c_void_p,
                ctypes.c_void_p,
                ctypes.c_uint32,
                ctypes.POINTER(DataBlob),
            ]
            transform.restype = ctypes.c_int
            succeeded = transform(
                ctypes.byref(input_blob),
                None,
                None,
                None,
                None,
                0x1,
                ctypes.byref(output_blob),
            )
        if not succeeded:
            raise LocalBackupPackageError(
                "dpapi_key_protection_failed",
                "Windows could not protect or unlock the Local backup key.",
            )
        try:
            return ctypes.string_at(output_blob.pbData, output_blob.cbData)
        finally:
            kernel32 = ctypes.WinDLL("Kernel32.dll", use_last_error=True)
            local_free = kernel32.LocalFree
            local_free.argtypes = [ctypes.c_void_p]
            local_free.restype = ctypes.c_void_p
            local_free(output_blob.pbData)

    def protect(self, key: bytes) -> bytes:
        return self._transform(key, protect=True)

    def unprotect(self, protected_key: bytes) -> bytes:
        return self._transform(protected_key, protect=False)


def _canonical_json(value: dict) -> bytes:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("ascii")


def _reject_duplicate_json_keys(pairs: list[tuple[str, object]]) -> dict:
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("Duplicate JSON key.")
        value[key] = item
    return value


def _sha256_file(path: Path) -> tuple[int, str]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as source:
        while chunk := source.read(_CHUNK_SIZE):
            size += len(chunk)
            digest.update(chunk)
    return size, digest.hexdigest()


def _encrypt_file(
    source: Path,
    destination: Path,
    *,
    backup_id: str,
    protector: BackupKeyProtector,
) -> dict:
    key = os.urandom(32)
    nonce = os.urandom(12)
    aad = _canonical_json(
        {
            "algorithm": _ALGORITHM,
            "backup_id": backup_id,
            "format_version": _FORMAT_VERSION,
        }
    )
    header = {
        "algorithm": _ALGORITHM,
        "backup_id": backup_id,
        "format_version": _FORMAT_VERSION,
        "key_protection": "windows-dpapi-current-user",
        "nonce": base64.b64encode(nonce).decode("ascii"),
        "protected_key": base64.b64encode(protector.protect(key)).decode("ascii"),
    }
    header_bytes = _canonical_json(header)
    if len(header_bytes) > _MAX_HEADER_SIZE:
        raise LocalBackupPackageError("backup_header_too_large", "Backup header is too large.")
    encryptor = Cipher(algorithms.AES(key), modes.GCM(nonce)).encryptor()
    encryptor.authenticate_additional_data(aad)
    try:
        with source.open("rb") as input_file, destination.open("xb") as output_file:
            output_file.write(_MAGIC)
            output_file.write(struct.pack(">I", len(header_bytes)))
            output_file.write(header_bytes)
            while chunk := input_file.read(_CHUNK_SIZE):
                output_file.write(encryptor.update(chunk))
            output_file.write(encryptor.finalize())
            output_file.write(encryptor.tag)
            output_file.flush()
            os.fsync(output_file.fileno())
    except OSError as exc:
        destination.unlink(missing_ok=True)
        raise LocalBackupPackageError(
            "backup_encryption_failed",
            "Encrypted backup could not be written.",
        ) from exc
    size, digest = _sha256_file(destination)
    return {"size": size, "sha256": digest, **header}


def _read_header(source: BinaryIO) -> tuple[dict, bytes]:
    if source.read(len(_MAGIC)) != _MAGIC:
        raise LocalBackupPackageError(
            "backup_format_invalid",
            "Backup package has an unsupported file format.",
        )
    size_bytes = source.read(4)
    if len(size_bytes) != 4:
        raise LocalBackupPackageError("backup_header_invalid", "Backup header is truncated.")
    header_size = struct.unpack(">I", size_bytes)[0]
    if not 1 <= header_size <= _MAX_HEADER_SIZE:
        raise LocalBackupPackageError("backup_header_invalid", "Backup header size is invalid.")
    raw_header = source.read(header_size)
    if len(raw_header) != header_size:
        raise LocalBackupPackageError("backup_header_invalid", "Backup header is truncated.")
    try:
        header = json.loads(
            raw_header.decode("ascii"),
            object_pairs_hook=_reject_duplicate_json_keys,
        )
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise LocalBackupPackageError("backup_header_invalid", "Backup header is invalid.") from exc
    if (
        not isinstance(header, dict)
        or set(header)
        != {
            "algorithm",
            "backup_id",
            "format_version",
            "key_protection",
            "nonce",
            "protected_key",
        }
        or header["algorithm"] != _ALGORITHM
        or header["format_version"] != _FORMAT_VERSION
        or header["key_protection"] != "windows-dpapi-current-user"
        or not isinstance(header["backup_id"], str)
        or not re.fullmatch(r"[a-f0-9]{32}", header["backup_id"])
    ):
        raise LocalBackupPackageError("backup_header_invalid", "Backup metadata is invalid.")
    try:
        nonce = base64.b64decode(header["nonce"], validate=True)
        protected_key = base64.b64decode(header["protected_key"], validate=True)
    except (ValueError, TypeError) as exc:
        raise LocalBackupPackageError("backup_header_invalid", "Backup key metadata is invalid.") from exc
    if len(nonce) != 12 or not protected_key:
        raise LocalBackupPackageError("backup_header_invalid", "Backup key metadata is invalid.")
    return header, nonce


def _decrypt_file(
    source: Path,
    destination: Path,
    *,
    protector: BackupKeyProtector,
) -> dict:
    try:
        with source.open("rb") as input_file:
            header, nonce = _read_header(input_file)
            header_end = input_file.tell()
            input_file.seek(0, os.SEEK_END)
            file_size = input_file.tell()
            ciphertext_size = file_size - header_end - 16
            if ciphertext_size < 0:
                raise LocalBackupPackageError(
                    "backup_ciphertext_invalid",
                    "Encrypted backup content is truncated.",
                )
            input_file.seek(file_size - 16)
            tag = input_file.read(16)
            input_file.seek(header_end)
            key = protector.unprotect(base64.b64decode(header["protected_key"]))
            if len(key) != 32:
                raise LocalBackupPackageError(
                    "backup_key_invalid",
                    "Protected backup key has an invalid length.",
                )
            aad = _canonical_json(
                {
                    "algorithm": _ALGORITHM,
                    "backup_id": header["backup_id"],
                    "format_version": _FORMAT_VERSION,
                }
            )
            decryptor = Cipher(
                algorithms.AES(key),
                modes.GCM(nonce, tag),
            ).decryptor()
            decryptor.authenticate_additional_data(aad)
            remaining = ciphertext_size
            with destination.open("xb") as output_file:
                while remaining:
                    chunk = input_file.read(min(_CHUNK_SIZE, remaining))
                    if not chunk:
                        raise LocalBackupPackageError(
                            "backup_ciphertext_invalid",
                            "Encrypted backup content is truncated.",
                        )
                    remaining -= len(chunk)
                    output_file.write(decryptor.update(chunk))
                output_file.write(decryptor.finalize())
                output_file.flush()
                os.fsync(output_file.fileno())
            return header
    except LocalBackupPackageError:
        destination.unlink(missing_ok=True)
        raise
    except (InvalidTag, ValueError, TypeError, binascii.Error) as exc:
        destination.unlink(missing_ok=True)
        raise LocalBackupPackageError(
            "backup_authentication_failed",
            "Backup decryption or authentication failed.",
        ) from exc
    except OSError as exc:
        destination.unlink(missing_ok=True)
        raise LocalBackupPackageError(
            "backup_decryption_io_failed",
            "Backup data could not be read or staged.",
        ) from exc


def _safe_zip_members(archive: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    members = archive.infolist()
    if (
        not members
        or len(members) > _MAX_FILE_COUNT
        or sum(info.file_size for info in members) > _MAX_ARCHIVE_UNCOMPRESSED_SIZE
    ):
        raise LocalBackupPackageError("backup_archive_invalid", "Backup archive has an invalid file count.")
    seen = set()
    for info in members:
        name = info.filename
        path = PurePosixPath(name)
        mode = (info.external_attr >> 16) & 0xFFFF
        if (
            not name
            or "\\" in name
            or path.is_absolute()
            or ".." in path.parts
            or ":" in name
            or name in seen
            or (mode and (mode & 0o170000) == 0o120000)
        ):
            raise LocalBackupPackageError(
                "backup_archive_path_invalid",
                "Backup archive contains an unsafe path.",
            )
        seen.add(name)
    return members


def _manifest_from_archive(archive: zipfile.ZipFile) -> dict:
    try:
        info = archive.getinfo("manifest.json")
        if info.file_size > _MAX_MANIFEST_SIZE:
            raise LocalBackupPackageError("backup_manifest_invalid", "Backup manifest is too large.")
        manifest = json.loads(
            archive.read(info).decode("utf-8"),
            object_pairs_hook=_reject_duplicate_json_keys,
        )
    except LocalBackupPackageError:
        raise
    except (KeyError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise LocalBackupPackageError("backup_manifest_invalid", "Backup manifest is missing or invalid.") from exc
    required = {
        "format_version",
        "backup_id",
        "created_at",
        "application_version",
        "postgres_version",
        "database",
        "alembic_revision",
        "database_archive",
        "database_size",
        "database_sha256",
        "media",
        "media_file_count",
        "media_total_size",
        "complete",
        "consistency",
    }
    if (
        not isinstance(manifest, dict)
        or set(manifest) != required
        or manifest["format_version"] != _FORMAT_VERSION
        or not isinstance(manifest["backup_id"], str)
        or not re.fullmatch(r"[a-f0-9]{32}", manifest["backup_id"])
        or manifest["database_archive"] != "database.dump"
        or manifest["complete"] is not True
        or manifest["consistency"] != "maintenance_quiesced_not_point_in_time"
        or isinstance(manifest["media_file_count"], bool)
        or not isinstance(manifest["media_file_count"], int)
        or manifest["media_file_count"] < 0
        or not isinstance(manifest["database"], dict)
        or manifest["database"].get("runtime_profile") != "local"
        or not isinstance(manifest["database"].get("name"), str)
        or not manifest["database"].get("name")
        or not isinstance(manifest["alembic_revision"], str)
        or not manifest["alembic_revision"]
        or not isinstance(manifest["application_version"], str)
        or not isinstance(manifest["postgres_version"], str)
        or not isinstance(manifest["media"], list)
        or len(manifest["media"]) != manifest["media_file_count"]
        or len(manifest["media"]) > _MAX_FILE_COUNT
        or not re.fullmatch(r"[a-f0-9]{64}", str(manifest["database_sha256"]))
        or isinstance(manifest["database_size"], bool)
        or not isinstance(manifest["database_size"], int)
        or manifest["database_size"] < 0
        or isinstance(manifest["media_total_size"], bool)
        or not isinstance(manifest["media_total_size"], int)
        or manifest["media_total_size"] < 0
    ):
        raise LocalBackupPackageError("backup_manifest_invalid", "Backup manifest fields are invalid.")
    if any(not isinstance(entry, dict) for entry in manifest["media"]):
        raise LocalBackupPackageError("backup_manifest_invalid", "Backup manifest fields are invalid.")
    if any(not isinstance(entry.get("path"), str) for entry in manifest["media"]):
        raise LocalBackupPackageError("backup_manifest_invalid", "Backup manifest fields are invalid.")
    try:
        datetime.fromisoformat(manifest["created_at"])
    except (TypeError, ValueError):
        raise LocalBackupPackageError("backup_manifest_invalid", "Backup timestamp is invalid.") from None
    return manifest


def _verify_archive_contents(
    archive_path: Path,
    staging_root: Path,
) -> tuple[dict, Path, list[dict]]:
    try:
        archive = zipfile.ZipFile(archive_path, "r")
        members = _safe_zip_members(archive)
        manifest = _manifest_from_archive(archive)
        names = {member.filename for member in members}
        expected_names = {"manifest.json", "database.dump"} | {
            f"media/{entry.get('path')}" for entry in manifest["media"]
        }
        if names != expected_names:
            raise LocalBackupPackageError(
                "backup_archive_contents_invalid",
                "Backup archive contents do not match its manifest.",
            )
        database_path = staging_root / "database.dump"
        with archive.open("database.dump", "r") as source, database_path.open("xb") as target:
            digest = hashlib.sha256()
            size = 0
            while chunk := source.read(_CHUNK_SIZE):
                target.write(chunk)
                size += len(chunk)
                digest.update(chunk)
        if size != manifest["database_size"] or digest.hexdigest() != manifest["database_sha256"]:
            raise LocalBackupPackageError(
                "backup_database_checksum_mismatch",
                "Database archive integrity verification failed.",
            )

        media_manifest = manifest["media"]
        total_size = 0
        seen_media = set()
        media_root = staging_root / "media"
        for entry in media_manifest:
            if (
                not isinstance(entry, dict)
                or set(entry) != {"path", "size", "sha256"}
                or not isinstance(entry["path"], str)
                or "\\" in entry["path"]
                or ":" in entry["path"]
                or PurePosixPath(entry["path"]).is_absolute()
                or ".." in PurePosixPath(entry["path"]).parts
                or entry["path"] in seen_media
                or isinstance(entry["size"], bool)
                or not isinstance(entry["size"], int)
                or entry["size"] < 0
                or not isinstance(entry["sha256"], str)
                or not re.fullmatch(r"[a-f0-9]{64}", entry["sha256"])
            ):
                raise LocalBackupPackageError(
                    "backup_media_manifest_invalid",
                    "Media manifest entry is invalid.",
                )
            seen_media.add(entry["path"])
            member_name = f"media/{entry['path']}"
            info = archive.getinfo(member_name)
            if info.file_size != entry["size"]:
                raise LocalBackupPackageError(
                    "backup_media_checksum_mismatch",
                    "Media file size does not match the manifest.",
                )
            target_path = media_root.joinpath(*PurePosixPath(entry["path"]).parts)
            target_path.parent.mkdir(parents=True, exist_ok=True)
            target_path.parent.resolve(strict=True).relative_to(media_root.resolve())
            digest = hashlib.sha256()
            size = 0
            with archive.open(info, "r") as source, target_path.open("xb") as target:
                while chunk := source.read(_CHUNK_SIZE):
                    target.write(chunk)
                    digest.update(chunk)
                    size += len(chunk)
            if size != entry["size"] or digest.hexdigest() != entry["sha256"]:
                raise LocalBackupPackageError(
                    "backup_media_checksum_mismatch",
                    "Media integrity verification failed.",
                )
            total_size += size
        if total_size != manifest["media_total_size"]:
            raise LocalBackupPackageError(
                "backup_media_manifest_invalid",
                "Media total size does not match the manifest.",
            )
        return manifest, database_path, media_manifest
    except LocalBackupPackageError:
        raise
    except (OSError, ValueError, zipfile.BadZipFile, KeyError) as exc:
        raise LocalBackupPackageError(
            "backup_archive_invalid",
            "Backup archive is corrupt or invalid.",
        ) from exc
    finally:
        if "archive" in locals():
            archive.close()


def create_backup_package(
    *,
    database_archive_factory: Callable[[Path], Path],
    media_files_factory: Callable[[], list[MediaFile]],
    output_path: Path,
    application_version: str,
    postgres_version: str,
    database_name: str,
    alembic_revision: str,
    protector: BackupKeyProtector,
    maintenance_barrier: ContextManager | None,
) -> dict:
    if maintenance_barrier is None:
        raise LocalBackupPackageError(
            "backup_quiescence_required",
            "A Local maintenance barrier is required for a customer backup.",
        )
    backup_id = uuid.uuid4().hex
    output_path = output_path.resolve()
    if output_path.exists():
        raise LocalBackupPackageError("backup_already_exists", "Backup destination already exists.")
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="aeroguard-backup-", dir=output_path.parent) as temp:
        work_root = Path(temp)
        media_root = work_root / "media"
        try:
            with maintenance_barrier as writes_quiesced:
                if writes_quiesced is not True:
                    raise LocalBackupPackageError(
                        "backup_quiescence_unconfirmed",
                        "Local writes were not confirmed quiesced.",
                    )
                database_archive = database_archive_factory(
                    work_root / "database.dump"
                )
                if (
                    not database_archive.is_file()
                    or database_archive.resolve() != (work_root / "database.dump").resolve()
                ):
                    raise LocalBackupPackageError(
                        "database_archive_missing",
                        "Database archive was not created in the protected backup workspace.",
                    )
                media_files = media_files_factory()
                media_manifest = snapshot_media_files(media_files, media_root)
                db_size, db_hash = _sha256_file(database_archive)
                manifest = {
                    "format_version": _FORMAT_VERSION,
                    "backup_id": backup_id,
                    "created_at": datetime.now(timezone.utc).isoformat(),
                    "application_version": application_version,
                    "postgres_version": postgres_version,
                    "database": {
                        "runtime_profile": "local",
                        "name": database_name,
                    },
                    "alembic_revision": alembic_revision,
                    "database_archive": "database.dump",
                    "database_size": db_size,
                    "database_sha256": db_hash,
                    "media": media_manifest,
                    "media_file_count": len(media_manifest),
                    "media_total_size": sum(item["size"] for item in media_manifest),
                    "complete": True,
                    "consistency": "maintenance_quiesced_not_point_in_time",
                }
                archive_path = work_root / "package.zip"
                with zipfile.ZipFile(
                    archive_path,
                    "x",
                    compression=zipfile.ZIP_DEFLATED,
                    compresslevel=3,
                    allowZip64=True,
                ) as archive:
                    archive.write(database_archive, "database.dump")
                    for entry in media_manifest:
                        archive.write(
                            media_root.joinpath(*PurePosixPath(entry["path"]).parts),
                            f"media/{entry['path']}",
                        )
                    archive.writestr(
                        "manifest.json",
                        json.dumps(manifest, sort_keys=True, separators=(",", ":")),
                    )
                _encrypt_file(
                    archive_path,
                    work_root / "encrypted.backup",
                    backup_id=backup_id,
                    protector=protector,
                )
                os.rename(work_root / "encrypted.backup", output_path)
                result_size, result_hash = _sha256_file(output_path)
                return {
                    "backup_id": backup_id,
                    "path": str(output_path),
                    "size": result_size,
                    "sha256": result_hash,
                    "complete": True,
                    "key_protection": "windows-dpapi-current-user",
                }
        except LocalBackupError as exc:
            raise LocalBackupPackageError(exc.code, str(exc)) from exc
        except OSError as exc:
            raise LocalBackupPackageError(
                "backup_package_failed",
                "Local backup package could not be created.",
            ) from exc


def validate_backup_package(
    *,
    backup_path: Path,
    staging_directory: Path,
    protector: BackupKeyProtector,
    pg_restore_path: Path,
) -> tuple[dict, Path, Path]:
    staging_directory = staging_directory.resolve()
    staging_directory.mkdir(parents=True, exist_ok=True)
    decrypted = staging_directory / f"{uuid.uuid4().hex}.zip"
    archive_root = None
    try:
        header = _decrypt_file(backup_path, decrypted, protector=protector)
        archive_root = staging_directory / f"{header['backup_id']}-validated"
        archive_root.mkdir(exist_ok=False)
        manifest, database_path, _ = _verify_archive_contents(decrypted, archive_root)
        if manifest["backup_id"] != header["backup_id"]:
            raise LocalBackupPackageError(
                "backup_id_mismatch",
                "Encrypted header and backup manifest IDs do not match.",
            )
        if not pg_restore_path.is_file():
            raise LocalBackupPackageError(
                "pg_restore_unavailable",
                "The approved PostgreSQL archive validator is unavailable.",
            )
        try:
            result = subprocess.run(
                [str(pg_restore_path.resolve()), "--list", str(database_path)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=30,
                check=False,
                shell=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise LocalBackupPackageError(
                "database_archive_validation_failed",
                "PostgreSQL could not validate the database archive.",
            ) from exc
        if result.returncode != 0:
            raise LocalBackupPackageError(
                "database_archive_invalid",
                "Database archive validation failed.",
            )
        return manifest, database_path, archive_root / "media"
    except LocalBackupPackageError:
        if archive_root is not None:
            shutil.rmtree(archive_root, ignore_errors=True)
        raise
    except (OSError, ValueError) as exc:
        if archive_root is not None:
            shutil.rmtree(archive_root, ignore_errors=True)
        raise LocalBackupPackageError(
            "backup_validation_failed",
            "Backup validation failed.",
        ) from exc
    finally:
        decrypted.unlink(missing_ok=True)
