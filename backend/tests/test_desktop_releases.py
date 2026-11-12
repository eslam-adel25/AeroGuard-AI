import base64
import hashlib
import io
import json
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from app.api.v1.owner import require_owner
from app.main import create_central_app
from app.models.central import CentralBase
from app.models.runtime_models import models_for_profile
from app.services import desktop_releases
from app.services.desktop_releases import ReleaseValidationError
from scripts import provision_desktop_release_key
from scripts import upload_desktop_release


@pytest.fixture
def release_environment(monkeypatch):
    private_key = Ed25519PrivateKey.generate()
    public_key = private_key.public_key().public_bytes(
        serialization.Encoding.Raw,
        serialization.PublicFormat.Raw,
    )
    monkeypatch.setenv("AEROGUARD_RELEASE_SIGNING_KEY_ID", "release-test-1")
    monkeypatch.setenv(
        "AEROGUARD_RELEASE_SIGNING_PUBLIC_KEY_BASE64",
        base64.b64encode(public_key).decode("ascii"),
    )
    monkeypatch.setenv(
        "AEROGUARD_RELEASE_ARTIFACT_ORIGIN",
        "https://downloads.example.test",
    )
    monkeypatch.setenv("AEROGUARD_RELEASE_UPLOAD_TOKEN", "test-upload-token")
    return private_key


def signed_manifest(
    private_key,
    version="1.0.0",
    *,
    artifact=b"installer",
    mandatory=False,
):
    now = datetime.now(timezone.utc)
    manifest = {
        "schemaVersion": 1,
        "productId": desktop_releases.PRODUCT_ID,
        "platform": "win32",
        "architecture": "x64",
        "version": version,
        "minimumSupportedVersion": "1.0.0",
        "channel": "stable",
        "releaseTimestamp": (now - timedelta(minutes=1)).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "expiresAt": (now + timedelta(days=30)).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "artifactUrl": (
            "https://downloads.example.test/releases/"
            f"{version}/{hashlib.sha256(artifact).hexdigest()}/"
            f"AeroGuard-AI-{version}-Windows-x64-Setup.exe"
        ),
        "artifactSha256": hashlib.sha256(artifact).hexdigest(),
        "artifactSize": len(artifact),
        "minimumLocalRuntimeVersion": "1.0.0",
        "minimumLocalSchemaVersion": "local-1",
        "releaseNotes": "Verified desktop update",
        "mandatory": mandatory,
    }
    manifest["signature"] = {
        "algorithm": "Ed25519",
        "keyId": "release-test-1",
        "value": base64.b64encode(
            private_key.sign(desktop_releases.canonicalize(manifest))
        ).decode("ascii"),
    }
    return manifest


@pytest.fixture
def release_db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    CentralBase.metadata.create_all(engine)
    db = Session(engine)
    db.info["aeroguard_runtime_profile"] = "central"
    db.info["aeroguard_models"] = models_for_profile("central")
    try:
        yield db
    finally:
        db.close()
        engine.dispose()


def test_ingest_verifies_signature_then_publishes_only_increasing_versions(
    release_environment,
    release_db,
):
    first = desktop_releases.ingest_release(
        release_db,
        signed_manifest(release_environment),
        verify=lambda _manifest: None,
    )
    assert first.version == "1.0.0"
    assert first.status == "published"

    next_release = desktop_releases.ingest_release(
        release_db,
        signed_manifest(release_environment, "1.0.1"),
        verify=lambda _manifest: None,
    )
    assert next_release.version == "1.0.1"

    with pytest.raises(ReleaseValidationError, match="newer"):
        desktop_releases.ingest_release(
            release_db,
            signed_manifest(release_environment, "1.0.0"),
            verify=lambda _manifest: None,
        )


def test_bad_signature_or_release_target_never_reaches_artifact_verification(
    release_environment,
):
    manifest = signed_manifest(release_environment)
    manifest["releaseNotes"] = "tampered"
    with pytest.raises(ReleaseValidationError, match="signature verification failed"):
        desktop_releases.validate_manifest(manifest)

    manifest = signed_manifest(release_environment)
    manifest["architecture"] = "arm64"
    manifest["signature"]["value"] = base64.b64encode(
        release_environment.sign(desktop_releases.canonicalize({
            key: value for key, value in manifest.items() if key != "signature"
        }))
    ).decode("ascii")
    with pytest.raises(ReleaseValidationError, match="target or schema"):
        desktop_releases.validate_manifest(manifest)


def test_artifact_verification_checks_exact_length_and_sha256(
    release_environment,
    monkeypatch,
):
    artifact = b"complete signed installer"
    manifest = signed_manifest(release_environment, artifact=artifact)

    class Response(io.BytesIO):
        headers = {"Content-Length": str(len(artifact))}

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            self.close()

    class Opener:
        def open(self, request, timeout):
            assert request.full_url == manifest["artifactUrl"]
            assert timeout == 30
            return Response(artifact)

    monkeypatch.setattr(
        desktop_releases.urllib.request,
        "build_opener",
        lambda *_handlers: Opener(),
    )
    desktop_releases.verify_artifact(manifest)

    manifest["artifactSha256"] = "0" * 64
    with pytest.raises(ReleaseValidationError, match="SHA-256"):
        desktop_releases.verify_artifact(manifest)


def test_upload_authentication_fails_closed_without_valid_token(monkeypatch):
    monkeypatch.setenv("AEROGUARD_RELEASE_UPLOAD_TOKEN", "configured-secret")
    with pytest.raises(PermissionError):
        desktop_releases.authenticate_uploader("wrong")
    desktop_releases.authenticate_uploader("configured-secret")

    monkeypatch.delenv("AEROGUARD_RELEASE_UPLOAD_TOKEN")
    with pytest.raises(PermissionError):
        desktop_releases.authenticate_uploader("configured-secret")


def test_upload_runner_signs_and_validates_unsigned_manifests(release_environment):
    manifest = signed_manifest(release_environment)
    manifest.pop("signature")

    prepared = upload_desktop_release._prepare_manifest(
        manifest,
        key_loader=lambda _key_id: release_environment,
    )

    assert prepared["signature"]["keyId"] == "release-test-1"
    assert desktop_releases.validate_manifest(prepared) == prepared


def test_upload_runner_rejects_bad_metadata_before_upload(
    release_environment,
    tmp_path,
    monkeypatch,
):
    manifest = signed_manifest(release_environment)
    manifest["architecture"] = "arm64"
    manifest["signature"]["value"] = base64.b64encode(
        release_environment.sign(desktop_releases.canonicalize({
            key: value for key, value in manifest.items() if key != "signature"
        }))
    ).decode("ascii")
    manifest_path = tmp_path / "manifest.json"
    artifact_path = tmp_path / "installer.exe"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    artifact_path.write_bytes(b"installer")
    uploaded = []
    monkeypatch.setattr(
        upload_desktop_release,
        "_upload_to_r2",
        lambda *_args: uploaded.append(True),
    )

    assert upload_desktop_release.main([str(manifest_path), str(artifact_path)]) == 1
    assert uploaded == []


def test_upload_runner_uploads_then_requests_publication_after_local_checks(
    release_environment,
    tmp_path,
    monkeypatch,
):
    artifact = b"installer"
    manifest = signed_manifest(release_environment, artifact=artifact)
    manifest_path = tmp_path / "manifest.json"
    artifact_path = tmp_path / "installer.exe"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    artifact_path.write_bytes(artifact)
    operations = []
    monkeypatch.setenv("AEROGUARD_RELEASE_AUTHENTICODE_THUMBPRINT", "A" * 40)
    monkeypatch.setattr(
        upload_desktop_release,
        "_verify_authenticode",
        lambda _path: operations.append("authenticode"),
    )
    monkeypatch.setattr(
        upload_desktop_release,
        "_upload_to_r2",
        lambda _path, _manifest: operations.append("upload"),
    )
    monkeypatch.setattr(
        upload_desktop_release,
        "_request_publication",
        lambda _manifest: operations.append("publish"),
    )

    assert upload_desktop_release.main([str(manifest_path), str(artifact_path)]) == 0
    assert operations == ["authenticode", "upload", "publish"]


def test_upload_runner_uses_configured_aws_profile_for_r2_upload(monkeypatch, tmp_path):
    private_key = Ed25519PrivateKey.generate()
    manifest = signed_manifest(
        private_key,
        artifact=b"installer",
    )
    monkeypatch.setenv("AEROGUARD_RELEASE_ARTIFACT_ORIGIN", "https://downloads.example.test")
    monkeypatch.setenv("AEROGUARD_R2_S3_ENDPOINT", "https://c30ebd2c4fff365c23cb35db9bb07cbe.r2.cloudflarestorage.com")
    monkeypatch.setenv("AEROGUARD_R2_BUCKET", "aeroguard-desktop-releases")
    monkeypatch.setenv("AWS_PROFILE", "aeroguard-r2")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "auto")
    artifact_path = tmp_path / "installer.exe"
    artifact_path.write_bytes(b"installer")
    captured = {}

    def fake_run(command, **kwargs):
        captured["command"] = command
        captured["env"] = kwargs.get("env", {})
        return SimpleNamespace(returncode=0, stdout="aeroguard-r2\n", stderr="")

    monkeypatch.setattr(upload_desktop_release, "_verify_aws_profile", lambda _profile: None)
    monkeypatch.setattr(subprocess, "run", fake_run)

    upload_desktop_release._upload_to_r2(artifact_path, manifest)

    assert captured["command"][0:3] == ["aws", "--profile", "aeroguard-r2"]
    assert captured["env"].get("AWS_PROFILE") == "aeroguard-r2"
    assert captured["env"].get("AWS_DEFAULT_REGION") == "auto"


def test_upload_runner_requires_authenticode_publisher_pin(monkeypatch):
    monkeypatch.delenv("AEROGUARD_RELEASE_AUTHENTICODE_THUMBPRINT", raising=False)
    with pytest.raises(RuntimeError, match="required before publication"):
        upload_desktop_release._verify_authenticode(Path("installer.exe"))


def test_release_key_provisioner_keeps_private_key_out_of_output_and_never_overwrites(
    tmp_path,
):
    directory = tmp_path / "release-signing"
    public = provision_desktop_release_key.provision_key(directory)

    assert set(public) == {
        "keyId",
        "centralPublicKeyBase64",
        "desktopPublicKeyBase64",
    }
    assert len(list(directory.iterdir())) == 1
    with pytest.raises(ValueError, match="not empty"):
        provision_desktop_release_key.provision_key(directory)


def test_desktop_installations_discover_the_same_release_and_owner_can_pause_or_retract(
    release_environment,
):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    CentralBase.metadata.create_all(engine)
    app = create_central_app(database_engine=engine)
    owner_id = uuid4()
    app.dependency_overrides[require_owner] = lambda: {
        "_user": SimpleNamespace(user_id=owner_id),
        "role": "Owner",
    }
    db = app.state.session_factory()
    try:
        release = desktop_releases.ingest_release(
            db,
            signed_manifest(release_environment),
            verify=lambda _manifest: None,
        )
        release_id = release.release_id
    finally:
        db.close()
    try:
        with TestClient(app) as client:
            query = {
                "platform": "win32",
                "architecture": "x64",
                "channel": "stable",
            }
            installations = [
                client.get("/api/v1/updates/latest", params=query),
                client.get("/api/v1/updates/latest", params=query),
            ]
            assert [response.status_code for response in installations] == [200, 200]
            assert installations[0].json()["release"]["version"] == "1.0.0"
            assert installations[1].json()["release"] == installations[0].json()["release"]

            db = app.state.session_factory()
            try:
                mandatory_release = desktop_releases.ingest_release(
                    db,
                    signed_manifest(
                        release_environment,
                        "1.0.1",
                        mandatory=True,
                    ),
                    verify=lambda _manifest: None,
                )
                mandatory_release_id = mandatory_release.release_id
            finally:
                db.close()
            client.put(
                "/api/v1/owner/updates/policy",
                json={
                    "distribution_enabled": True,
                    "mandatory": False,
                    "auto_download": False,
                    "minimum_supported_version": None,
                    "check_interval_seconds": 3600,
                },
            )
            latest = client.get("/api/v1/updates/latest", params=query).json()
            assert latest["release"]["version"] == "1.0.1"
            assert latest["policy"]["autoDownload"] is True

            invalid_mandatory_policy = client.put(
                "/api/v1/owner/updates/policy",
                json={
                    "distribution_enabled": True,
                    "mandatory": True,
                    "auto_download": False,
                    "minimum_supported_version": None,
                    "check_interval_seconds": 3600,
                },
            )
            assert invalid_mandatory_policy.status_code == 422

            paused = client.put(
                "/api/v1/owner/updates/policy",
                json={
                    "distribution_enabled": False,
                    "mandatory": False,
                    "auto_download": True,
                    "minimum_supported_version": None,
                    "check_interval_seconds": 3600,
                },
            )
            assert paused.status_code == 200
            assert client.get("/api/v1/updates/latest", params=query).json()["release"] is None

            retracted = client.post(
                f"/api/v1/owner/updates/releases/{mandatory_release_id}/retract",
                json={"reason": "Staging verification"},
            )
            assert retracted.status_code == 200
            assert retracted.json()["status"] == "withdrawn"
            client.put(
                "/api/v1/owner/updates/policy",
                json={
                    "distribution_enabled": True,
                    "mandatory": False,
                    "auto_download": True,
                    "minimum_supported_version": None,
                    "check_interval_seconds": 3600,
                },
            )
            client.post(
                f"/api/v1/owner/updates/releases/{release_id}/retract",
                json={"reason": "Staging verification"},
            )
            assert client.get("/api/v1/updates/latest", params=query).json()["release"] is None
    finally:
        engine.dispose()
