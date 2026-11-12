"""Upload a signed Desktop release to R2 and request automatic Central publication."""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.services.desktop_releases import canonicalize, validate_manifest
from app.services.license_signing import ProtectedFileKeyProvider
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


def _required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"{name} must be configured in the trusted release pipeline.")
    return value


def _load_release_private_key(key_id: str) -> Ed25519PrivateKey:
    key_directory = _required("AEROGUARD_RELEASE_SIGNING_KEY_DIR")
    provider = ProtectedFileKeyProvider(directory=key_directory)
    return provider.load_private_key(f"protected-file:{key_id}")


def _prepare_manifest(
    manifest: dict,
    *,
    key_loader=_load_release_private_key,
) -> dict:
    if "signature" in manifest:
        return manifest

    key_id = _required("AEROGUARD_RELEASE_SIGNING_KEY_ID")
    public_key_text = _required("AEROGUARD_RELEASE_SIGNING_PUBLIC_KEY_BASE64")
    try:
        public_key = base64.b64decode(public_key_text, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise RuntimeError("Configured release public key is invalid.") from exc
    if len(public_key) != 32:
        raise RuntimeError("Configured release public key is invalid.")

    private_key = key_loader(key_id)
    if not isinstance(private_key, Ed25519PrivateKey):
        raise RuntimeError("Configured release private key is not Ed25519.")
    derived_public_key = private_key.public_key().public_bytes(
        serialization.Encoding.Raw,
        serialization.PublicFormat.Raw,
    )
    if derived_public_key != public_key:
        raise RuntimeError("Release private key does not match the configured public key.")

    signed_manifest = dict(manifest)
    signature = private_key.sign(canonicalize(signed_manifest))
    signed_manifest["signature"] = {
        "algorithm": "Ed25519",
        "keyId": key_id,
        "value": base64.b64encode(signature).decode("ascii"),
    }
    return signed_manifest


def _verify_local_artifact(artifact_path: Path, manifest: dict) -> None:
    digest = hashlib.sha256()
    size = 0
    with artifact_path.open("rb") as artifact:
        while chunk := artifact.read(1024 * 1024):
            size += len(chunk)
            digest.update(chunk)
    if size != manifest.get("artifactSize") or digest.hexdigest() != manifest.get("artifactSha256"):
        raise RuntimeError("Installer size or SHA-256 does not match the signed release manifest.")


def _verify_authenticode(artifact_path: Path) -> None:
    expected_thumbprint = os.getenv("AEROGUARD_RELEASE_AUTHENTICODE_THUMBPRINT", "").strip()
    if not expected_thumbprint:
        raise RuntimeError(
            "AEROGUARD_RELEASE_AUTHENTICODE_THUMBPRINT is required before publication."
        )
    if os.name != "nt" or not re.fullmatch(r"[A-Fa-f0-9]{40}", expected_thumbprint):
        raise RuntimeError("Configured Authenticode verification requires a Windows runner and SHA-1 thumbprint.")
    command = [
        "powershell.exe",
        "-NoProfile",
        "-NonInteractive",
        "-ExecutionPolicy",
        "Bypass",
        "-Command",
        "$s = Get-AuthenticodeSignature -LiteralPath $args[0]; "
        "if ($s.Status -ne 'Valid' -or $null -eq $s.SignerCertificate) { exit 2 }; "
        "if ($s.SignerCertificate.Thumbprint -ne $args[1].ToUpperInvariant()) { exit 3 }",
        str(artifact_path),
        expected_thumbprint,
    ]
    try:
        subprocess.run(
            command,
            check=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except (FileNotFoundError, subprocess.CalledProcessError) as exc:
        raise RuntimeError("Installer Authenticode publisher verification failed.") from exc


def _aws_profile_name() -> str:
    profile = (os.getenv("AWS_PROFILE") or os.getenv("AEROGUARD_R2_PROFILE") or "aeroguard-r2").strip()
    return profile or "aeroguard-r2"


def _aws_environment() -> dict[str, str]:
    env = os.environ.copy()
    env.setdefault("AWS_PROFILE", _aws_profile_name())
    env.setdefault("AWS_DEFAULT_REGION", "auto")
    return env


def _verify_aws_profile(profile_name: str) -> None:
    try:
        result = subprocess.run(
            ["aws", "configure", "list-profiles"],
            check=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=_aws_environment(),
        )
    except FileNotFoundError as exc:
        raise RuntimeError("AWS CLI is required on the trusted R2 release runner.") from exc
    except subprocess.CalledProcessError as exc:
        raise RuntimeError(
            "AWS CLI profile validation failed; the configured release runner profile is unavailable."
        ) from exc
    if profile_name not in {line.strip() for line in result.stdout.splitlines() if line.strip()}:
        raise RuntimeError(
            f"AWS CLI profile '{profile_name}' is not configured on this Windows runner."
        )


def _upload_to_r2(artifact_path: Path, manifest: dict) -> None:
    public_origin = _required("AEROGUARD_RELEASE_ARTIFACT_ORIGIN").rstrip("/")
    endpoint = _required("AEROGUARD_R2_S3_ENDPOINT")
    bucket = _required("AEROGUARD_R2_BUCKET")
    artifact_url = urlparse(manifest["artifactUrl"])
    origin_url = urlparse(public_origin)
    endpoint_url = urlparse(endpoint)
    if not re.fullmatch(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]", bucket):
        raise RuntimeError("The configured R2 bucket name is invalid.")
    if (
        origin_url.scheme != "https"
        or origin_url.netloc.lower() != artifact_url.netloc.lower()
        or origin_url.path not in ("", "/")
        or origin_url.username
        or origin_url.password
        or origin_url.query
        or origin_url.fragment
        or artifact_url.scheme != "https"
        or artifact_url.query
        or artifact_url.fragment
        or endpoint_url.scheme != "https"
        or not endpoint_url.netloc
        or endpoint_url.username
        or endpoint_url.password
        or endpoint_url.path not in ("", "/")
        or endpoint_url.query
        or endpoint_url.fragment
    ):
        raise RuntimeError("Release artifact or R2 endpoint is not a trusted HTTPS URL.")
    expected_name = (
        f"AeroGuard-AI-{manifest['version']}-Windows-x64-Setup.exe"
    )
    expected_path = (
        f"/releases/{manifest['version']}/"
        f"{manifest['artifactSha256']}/{expected_name}"
    )
    if artifact_url.path != expected_path:
        raise RuntimeError("Release artifact path does not match the versioned R2 layout.")

    object_key = artifact_url.path.lstrip("/")
    profile_name = _aws_profile_name()
    _verify_aws_profile(profile_name)
    command = [
        "aws",
        "--profile",
        profile_name,
        "s3",
        "cp",
        str(artifact_path),
        f"s3://{bucket}/{object_key}",
        "--endpoint-url",
        endpoint,
        "--region",
        "auto",
        "--only-show-errors",
        "--content-type",
        "application/vnd.microsoft.portable-executable",
        "--cache-control",
        "public,max-age=31536000,immutable",
    ]
    try:
        subprocess.run(
            command,
            check=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            env=_aws_environment(),
        )
    except FileNotFoundError as exc:
        raise RuntimeError("AWS CLI is required on the trusted R2 release runner.") from exc
    except subprocess.CalledProcessError as exc:
        raise RuntimeError("R2 artifact upload failed; Central publication was not requested.") from exc


def _request_publication(manifest: dict) -> None:
    central_origin = _required("AEROGUARD_CENTRAL_API_ORIGIN").rstrip("/")
    token = _required("AEROGUARD_RELEASE_UPLOAD_TOKEN")
    origin_url = urlparse(central_origin)
    if (
        origin_url.scheme != "https"
        or not origin_url.netloc
        or origin_url.username
        or origin_url.password
        or origin_url.path
        or origin_url.query
        or origin_url.fragment
    ):
        raise RuntimeError("Central release API must be configured as an HTTPS origin.")
    request = urllib.request.Request(
        f"{central_origin}/api/v1/updates/ingest",
        data=json.dumps(manifest, separators=(",", ":"), ensure_ascii=False).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )
    opener = urllib.request.build_opener(_NoRedirect())
    try:
        with opener.open(request, timeout=60) as response:
            if response.status != 201:
                raise RuntimeError(f"Central rejected release publication (HTTP {response.status}).")
            result = json.loads(response.read(64 * 1024).decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"Central rejected release publication (HTTP {exc.code}).") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError("Central release publication request failed.") from exc
    print(f"Published verified AeroGuard Desktop {result['version']} ({result['releaseId']}).")


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if len(args) != 2:
        print(
            "Usage: python backend/scripts/upload_desktop_release.py "
            "<signed-manifest.json> <installer.exe>",
            file=sys.stderr,
        )
        return 2
    manifest_path, artifact_path = map(Path, args)
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if not isinstance(manifest, dict):
            raise RuntimeError("Release manifest must be a JSON object.")
        manifest = _prepare_manifest(manifest)
        manifest = validate_manifest(manifest)
        _verify_local_artifact(artifact_path, manifest)
        _verify_authenticode(artifact_path)
        _upload_to_r2(artifact_path, manifest)
        _request_publication(manifest)
    except (OSError, ValueError, KeyError, RuntimeError) as exc:
        print(f"Release upload failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
