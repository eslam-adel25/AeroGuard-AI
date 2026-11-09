import pytest

from app.services.local_camera_credentials import (
    PREFIX,
    CameraCredentialError,
    protect_camera_url,
    reveal_camera_url,
)


@pytest.mark.skipif(__import__("os").name != "nt", reason="Windows DPAPI required")
def test_camera_url_round_trip_is_versioned_and_encrypted():
    value = "rtsp://viewer:secret@192.168.10.20:554/live"
    protected = protect_camera_url(value)
    assert protected.startswith(PREFIX)
    assert value not in protected
    assert reveal_camera_url(protected) == value


def test_legacy_camera_url_remains_readable_for_lazy_migration():
    value = "rtsp://viewer:secret@192.168.10.20:554/live"
    assert reveal_camera_url(value) == value
