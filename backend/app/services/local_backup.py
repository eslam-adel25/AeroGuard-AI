from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from ..core.runtime_paths import get_upload_root
from ..models.runtime_models import models_for_session


class LocalBackupError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class MediaFile:
    path: str
    size: int
    sha256: str
    source_path: Path

    def manifest_entry(self) -> dict[str, int | str]:
        return {"path": self.path, "size": self.size, "sha256": self.sha256}


def _contains_reparse_point(path: Path, root: Path) -> bool:
    for component in reversed((path, *path.parents)):
        if component == root:
            break
        details = component.lstat()
        if component.is_symlink() or (
            getattr(details, "st_file_attributes", 0) & 0x400
        ):
            return True
    return False


def _sha256_file(path: Path) -> tuple[int, str]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as source:
        while chunk := source.read(1024 * 1024):
            size += len(chunk)
            digest.update(chunk)
    return size, digest.hexdigest()


def resolve_media_file(
    reference: str,
    upload_root: Path | None = None,
) -> MediaFile:
    root = (upload_root or get_upload_root()).resolve(strict=True)
    if not isinstance(reference, str) or not reference:
        raise LocalBackupError(
            "media_path_invalid",
            "Referenced media path is invalid.",
        )
    if any(part == ".." for part in reference.replace("\\", "/").split("/")):
        raise LocalBackupError("media_path_traversal", "Media path contains traversal.")
    raw_path = Path(reference)
    candidate = raw_path if raw_path.is_absolute() else root / raw_path
    try:
        resolved = candidate.resolve(strict=True)
        relative = resolved.relative_to(root)
    except (OSError, ValueError, RuntimeError) as exc:
        raise LocalBackupError(
            "media_path_outside_root",
            "Referenced media is missing or outside the Local media directory.",
        ) from exc
    if not resolved.is_file():
        raise LocalBackupError(
            "media_not_file",
            "Referenced media is not a regular file.",
        )
    try:
        size, digest = _sha256_file(resolved)
    except OSError as exc:
        raise LocalBackupError(
            "media_read_failed",
            "Referenced media could not be read.",
        ) from exc
    return MediaFile(
        path=PurePosixPath(*relative.parts).as_posix(),
        size=size,
        sha256=digest,
        source_path=resolved,
    )


def collect_referenced_media(db) -> list[MediaFile]:
    if db.info.get("aeroguard_runtime_profile") != "local":
        raise LocalBackupError(
            "local_runtime_required",
            "Media backup is available only in the Local runtime.",
        )
    models = models_for_session(db)
    referenced_paths: set[str] = set()
    for screenshot_path, metadata in db.query(
        models.AIEvent.screenshot_path,
        models.AIEvent.event_metadata,
    ).all():
        if screenshot_path:
            referenced_paths.add(screenshot_path)
        if metadata is None:
            continue
        if not isinstance(metadata, dict):
            raise LocalBackupError(
                "invalid_media_metadata",
                "AI event media metadata is invalid.",
            )
        screenshot_paths = metadata.get("screenshot_paths", [])
        if not isinstance(screenshot_paths, list) or any(
            not isinstance(path, str) or not path for path in screenshot_paths
        ):
            raise LocalBackupError(
                "invalid_media_metadata",
                "AI event media references are invalid.",
            )
        referenced_paths.update(screenshot_paths)

    for camera_type, stream_url in db.query(
        models.Camera.camera_type,
        models.Camera.stream_url,
    ).all():
        if (camera_type or "").upper() == "UPLOAD" and stream_url:
            referenced_paths.add(stream_url)

    root = get_upload_root().resolve(strict=True)
    files_by_path: dict[str, MediaFile] = {}
    for reference in referenced_paths:
        media_file = resolve_media_file(reference, root)
        previous = files_by_path.get(media_file.path)
        if previous and (
            previous.size != media_file.size or previous.sha256 != media_file.sha256
        ):
            raise LocalBackupError(
                "media_changed_during_backup",
                "Referenced media changed during inventory.",
            )
        files_by_path[media_file.path] = media_file
    return [files_by_path[path] for path in sorted(files_by_path)]


def snapshot_media_files(
    files: list[MediaFile],
    destination: Path,
) -> list[dict[str, int | str]]:
    try:
        destination.mkdir(parents=True, exist_ok=True)
        root = destination.resolve(strict=True)
    except OSError as exc:
        raise LocalBackupError(
            "media_destination_unavailable",
            "Media backup destination is unavailable.",
        ) from exc

    manifest = []
    for media_file in files:
        relative = PurePosixPath(media_file.path)
        if relative.is_absolute() or ".." in relative.parts or not relative.parts:
            raise LocalBackupError(
                "media_destination_path_invalid",
                "Media backup path is invalid.",
            )
        target = root.joinpath(*relative.parts)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            resolved_parent = target.parent.resolve(strict=True)
            resolved_parent.relative_to(root)
            if _contains_reparse_point(target.parent, root):
                raise ValueError("Reparse points are not allowed in backup paths.")
        except (OSError, ValueError) as exc:
            raise LocalBackupError(
                "media_destination_path_invalid",
                "Media backup path escapes its destination.",
            ) from exc
        try:
            before = media_file.source_path.stat()
            copied_digest = hashlib.sha256()
            copied_size = 0
            with media_file.source_path.open("rb") as source, target.open("xb") as output:
                while chunk := source.read(1024 * 1024):
                    output.write(chunk)
                    copied_size += len(chunk)
                    copied_digest.update(chunk)
                output.flush()
                os.fsync(output.fileno())
            after = media_file.source_path.stat()
            copied_hash = copied_digest.hexdigest()
            source_size, source_hash = _sha256_file(media_file.source_path)
        except FileExistsError as exc:
            raise LocalBackupError(
                "media_destination_exists",
                "Media backup destination already contains a file.",
            ) from exc
        except OSError as exc:
            try:
                target.unlink(missing_ok=True)
            except OSError:
                pass
            raise LocalBackupError(
                "media_copy_failed",
                "Referenced media could not be copied.",
            ) from exc

        if (
            before.st_size != after.st_size
            or before.st_mtime_ns != after.st_mtime_ns
            or copied_size != media_file.size
            or source_size != media_file.size
            or copied_hash != media_file.sha256
            or source_hash != media_file.sha256
        ):
            try:
                target.unlink(missing_ok=True)
            except OSError:
                pass
            raise LocalBackupError(
                "media_changed_during_backup",
                "Referenced media changed during backup capture.",
            )
        manifest.append(media_file.manifest_entry())
    return manifest


def verify_media_snapshot(
    manifest: list[dict[str, int | str]],
    media_root: Path,
) -> None:
    try:
        root = media_root.resolve(strict=True)
    except OSError as exc:
        raise LocalBackupError(
            "media_snapshot_missing",
            "Media backup directory is missing.",
        ) from exc
    seen: set[str] = set()
    for entry in manifest:
        relative_text = entry.get("path")
        if not isinstance(relative_text, str):
            raise LocalBackupError(
                "media_manifest_invalid",
                "Media backup manifest entry is invalid.",
            )
        relative = PurePosixPath(relative_text)
        expected_size = entry.get("size")
        expected_digest = entry.get("sha256")
        if (
            relative.is_absolute()
            or ".." in relative.parts
            or "\\" in relative_text
            or ":" in relative_text
            or not relative.parts
            or relative.as_posix() != relative_text
            or relative_text in seen
            or isinstance(expected_size, bool)
            or not isinstance(expected_size, int)
            or expected_size < 0
            or not isinstance(expected_digest, str)
            or not re.fullmatch(r"[a-f0-9]{64}", expected_digest)
        ):
            raise LocalBackupError(
                "media_manifest_invalid",
                "Media backup manifest path is invalid.",
            )
        seen.add(relative_text)
        try:
            raw_candidate = root.joinpath(*relative.parts)
            if _contains_reparse_point(raw_candidate, root):
                raise ValueError("Reparse points are not allowed in media backups.")
            candidate = raw_candidate.resolve(strict=True)
            candidate.relative_to(root)
            size, digest = _sha256_file(candidate)
        except (OSError, ValueError, RuntimeError) as exc:
            raise LocalBackupError(
                "media_snapshot_invalid",
                "Media backup is missing a file or contains an unsafe path.",
            ) from exc
        if (
            size != expected_size
            or digest != expected_digest
            or not candidate.is_file()
        ):
            raise LocalBackupError(
                "media_checksum_mismatch",
                "Media backup integrity verification failed.",
            )
