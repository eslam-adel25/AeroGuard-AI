from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import os
import re
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from functools import cmp_to_key
from typing import Any
from urllib.parse import urlparse

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..models.runtime_models import models_for_session


PRODUCT_ID = "com.aeroguard.ai.desktop"
MAX_ARTIFACT_BYTES = 1024 * 1024 * 1024
MANIFEST_FIELDS = {
    "schemaVersion",
    "productId",
    "platform",
    "architecture",
    "version",
    "minimumSupportedVersion",
    "channel",
    "releaseTimestamp",
    "expiresAt",
    "artifactUrl",
    "artifactSha256",
    "artifactSize",
    "minimumLocalRuntimeVersion",
    "minimumLocalSchemaVersion",
    "releaseNotes",
    "mandatory",
    "signature",
}
VERSION_PATTERN = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$"
)


class ReleaseValidationError(ValueError):
    pass


def canonicalize(value: Any) -> bytes:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def parse_version(value: str) -> tuple[tuple[int, int, int], tuple[Any, ...] | None]:
    match = VERSION_PATTERN.fullmatch(value) if isinstance(value, str) else None
    if not match:
        raise ReleaseValidationError("Release version must use semantic versioning.")
    prerelease = None
    if match[4] is not None:
        parts: list[Any] = []
        for item in match[4].split("."):
            if not item or (item.isdigit() and len(item) > 1 and item.startswith("0")):
                raise ReleaseValidationError("Release prerelease version is invalid.")
            parts.append(int(item) if item.isdigit() else item)
        prerelease = tuple(parts)
    return tuple(int(match.group(index)) for index in range(1, 4)), prerelease


def compare_versions(left: str, right: str) -> int:
    left_core, left_pre = parse_version(left)
    right_core, right_pre = parse_version(right)
    if left_core != right_core:
        return 1 if left_core > right_core else -1
    if left_pre is None or right_pre is None:
        if left_pre == right_pre:
            return 0
        return 1 if left_pre is None else -1
    for left_part, right_part in zip(left_pre, right_pre):
        if left_part == right_part:
            continue
        if isinstance(left_part, int) and isinstance(right_part, str):
            return -1
        if isinstance(left_part, str) and isinstance(right_part, int):
            return 1
        return 1 if left_part > right_part else -1
    if len(left_pre) == len(right_pre):
        return 0
    return 1 if len(left_pre) > len(right_pre) else -1


def latest_release(records):
    return max(
        records,
        key=cmp_to_key(lambda left, right: compare_versions(left.version, right.version)),
    )


def authenticate_uploader(provided_token: str | None) -> None:
    expected = os.getenv("AEROGUARD_RELEASE_UPLOAD_TOKEN", "")
    if (
        not expected
        or not provided_token
        or not hmac.compare_digest(expected.encode("utf-8"), provided_token.encode("utf-8"))
    ):
        raise PermissionError("Release upload authorization failed.")


def validate_manifest(manifest: Any, *, now: datetime | None = None) -> dict[str, Any]:
    if not isinstance(manifest, dict) or set(manifest) != MANIFEST_FIELDS:
        raise ReleaseValidationError("Release manifest is incomplete or has unsupported fields.")
    signature = manifest.get("signature")
    if (
        not isinstance(signature, dict)
        or set(signature) != {"algorithm", "keyId", "value"}
        or signature.get("algorithm") != "Ed25519"
        or not isinstance(signature.get("keyId"), str)
        or not isinstance(signature.get("value"), str)
    ):
        raise ReleaseValidationError("Release signature metadata is invalid.")

    expected_key_id = os.getenv("AEROGUARD_RELEASE_SIGNING_KEY_ID", "")
    public_key_text = os.getenv("AEROGUARD_RELEASE_SIGNING_PUBLIC_KEY_BASE64", "")
    if not expected_key_id or signature["keyId"] != expected_key_id or not public_key_text:
        raise ReleaseValidationError("Trusted release-signing key is not configured.")
    try:
        public_key_bytes = base64.b64decode(public_key_text, validate=True)
        signature_bytes = base64.b64decode(signature["value"], validate=True)
        if len(public_key_bytes) != 32 or len(signature_bytes) != 64:
            raise ValueError("Invalid Ed25519 key or signature length.")
        signed = {key: value for key, value in manifest.items() if key != "signature"}
        Ed25519PublicKey.from_public_bytes(public_key_bytes).verify(
            signature_bytes,
            canonicalize(signed),
        )
    except (ValueError, binascii.Error, InvalidSignature) as exc:
        raise ReleaseValidationError("Release manifest signature verification failed.") from exc

    if (
        manifest["schemaVersion"] != 1
        or manifest["productId"] != PRODUCT_ID
        or manifest["platform"] != "win32"
        or manifest["architecture"] != "x64"
        or manifest["channel"] not in {"stable", "beta", "internal"}
    ):
        raise ReleaseValidationError("Release target or schema is unsupported.")
    parse_version(manifest["version"])
    parse_version(manifest["minimumSupportedVersion"])
    if compare_versions(manifest["version"], manifest["minimumSupportedVersion"]) < 0:
        raise ReleaseValidationError("Release is below its declared minimum supported version.")
    if (
        not isinstance(manifest["artifactSize"], int)
        or isinstance(manifest["artifactSize"], bool)
        or not 1 <= manifest["artifactSize"] <= MAX_ARTIFACT_BYTES
        or not isinstance(manifest["artifactSha256"], str)
        or not re.fullmatch(r"[a-f0-9]{64}", manifest["artifactSha256"])
        or not isinstance(manifest["mandatory"], bool)
        or not isinstance(manifest["minimumLocalRuntimeVersion"], str)
        or not manifest["minimumLocalRuntimeVersion"].strip()
        or not isinstance(manifest["minimumLocalSchemaVersion"], str)
        or not manifest["minimumLocalSchemaVersion"].strip()
        or not isinstance(manifest["releaseNotes"], str)
        or len(manifest["releaseNotes"].encode("utf-8")) > 4096
    ):
        raise ReleaseValidationError("Release metadata or artifact properties are invalid.")

    trusted_origin = os.getenv("AEROGUARD_RELEASE_ARTIFACT_ORIGIN", "")
    parsed_origin = urlparse(trusted_origin)
    parsed_url = urlparse(manifest["artifactUrl"])
    if (
        parsed_origin.scheme != "https"
        or not parsed_origin.netloc
        or parsed_origin.path not in ("", "/")
        or parsed_origin.query
        or parsed_origin.fragment
        or parsed_origin.username
        or parsed_origin.password
        or parsed_url.scheme != "https"
        or parsed_url.netloc.lower() != parsed_origin.netloc.lower()
        or parsed_url.username
        or parsed_url.password
        or parsed_url.query
        or parsed_url.fragment
    ):
        raise ReleaseValidationError("Release artifact URL is not on the trusted HTTPS origin.")
    expected_artifact_path = (
        f"/releases/{manifest['version']}/"
        f"{manifest['artifactSha256']}/"
        f"AeroGuard-AI-{manifest['version']}-Windows-x64-Setup.exe"
    )
    if parsed_url.path != expected_artifact_path:
        raise ReleaseValidationError("Release artifact path does not match the versioned release layout.")

    timestamp_pattern = re.compile(
        r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,3})?Z$"
    )
    parsed_dates = []
    for field in ("releaseTimestamp", "expiresAt"):
        value = manifest[field]
        if not isinstance(value, str) or not timestamp_pattern.fullmatch(value):
            raise ReleaseValidationError(f"Release {field} is invalid.")
        try:
            parsed_dates.append(datetime.fromisoformat(value.replace("Z", "+00:00")))
        except ValueError as exc:
            raise ReleaseValidationError(f"Release {field} is invalid.") from exc
    current_time = now or datetime.now(timezone.utc)
    if (
        parsed_dates[0] > current_time
        or parsed_dates[1] <= current_time
        or parsed_dates[1] <= parsed_dates[0]
    ):
        raise ReleaseValidationError("Release timestamps are outside their valid window.")
    return manifest


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


def verify_artifact(manifest: dict[str, Any]) -> None:
    request = urllib.request.Request(
        manifest["artifactUrl"],
        headers={"Accept": "application/octet-stream"},
    )
    opener = urllib.request.build_opener(_NoRedirect())
    digest = hashlib.sha256()
    size = 0
    try:
        with opener.open(request, timeout=30) as response:
            declared_length = response.headers.get("Content-Length")
            if declared_length and int(declared_length) != manifest["artifactSize"]:
                raise ReleaseValidationError("Release artifact Content-Length is invalid.")
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > manifest["artifactSize"]:
                    raise ReleaseValidationError("Release artifact exceeds its declared size.")
                digest.update(chunk)
    except (urllib.error.URLError, OSError, ValueError) as exc:
        if isinstance(exc, ReleaseValidationError):
            raise
        raise ReleaseValidationError("Could not verify the completed release artifact.") from exc
    if size != manifest["artifactSize"] or digest.hexdigest() != manifest["artifactSha256"]:
        raise ReleaseValidationError("Release artifact size or SHA-256 verification failed.")


def ingest_release(db: Session, manifest: Any, *, verify=verify_artifact):
    checked = validate_manifest(manifest)
    models = models_for_session(db)
    Release = models.CentralRelease
    latest = (
        db.query(Release)
        .filter(
            Release.platform == checked["platform"],
            Release.architecture == checked["architecture"],
            Release.channel == checked["channel"],
        )
        .all()
    )
    if any(compare_versions(checked["version"], item.version) <= 0 for item in latest):
        raise ReleaseValidationError("Release version must be newer than every published release.")
    verify(checked)
    record = Release(
        release_id=uuid.uuid4(),
        version=checked["version"],
        platform=checked["platform"],
        architecture=checked["architecture"],
        channel=checked["channel"],
        manifest=checked,
        status="published",
    )
    db.add(record)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ReleaseValidationError("This release version has already been registered.") from exc
    return record


def policy_payload(record=None) -> dict[str, Any]:
    if record is None:
        return {
            "distributionEnabled": True,
            "mandatory": False,
            "autoDownload": True,
            "minimumSupportedVersion": None,
            "checkIntervalSeconds": 21600,
        }
    return {
        "distributionEnabled": bool(record.distribution_enabled),
        "mandatory": bool(record.mandatory),
        "autoDownload": bool(record.auto_download),
        "minimumSupportedVersion": record.minimum_supported_version,
        "checkIntervalSeconds": record.check_interval_seconds,
    }


def ensure_policy(db: Session):
    Policy = models_for_session(db).CentralUpdatePolicy
    policy = db.query(Policy).filter(Policy.policy_id == 1).first()
    if policy is None:
        policy = Policy(policy_id=1)
        db.add(policy)
        db.flush()
    return policy
