import socket

import pytest

from app.services.rtsp_security import (
    RTSPValidationError,
    validate_rtsp_url,
)


def test_private_camera_url_and_custom_port_are_allowed():
    assert (
        validate_rtsp_url(
            "rtsp://user:password@192.168.10.20:10554/live",
            resolve=False,
            allowed_ports={10554},
        )
        == "rtsp://user:password@192.168.10.20:10554/live"
    )


@pytest.mark.parametrize(
    "url",
    [
        "http://192.168.1.10/live",
        "rtsp://127.0.0.1:554/admin",
        "rtsp://169.254.1.10:554/live",
        "rtsp://192.168.1.10:70000/live",
        "rtsp://192.168.1.10:554/live%ZZ",
        "rtsp://192.168.1.10:554/live\nX-Header: value",
    ],
)
def test_dangerous_or_malformed_rtsp_urls_are_rejected(url):
    with pytest.raises(RTSPValidationError):
        validate_rtsp_url(url, resolve=False)


def test_hostname_must_resolve_to_allowed_camera_addresses(monkeypatch):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 554))
        ],
    )
    with pytest.raises(RTSPValidationError, match="allowed camera address"):
        validate_rtsp_url("rtsp://camera.local/live")


def test_production_rejects_unpinned_hostname_destinations(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("AEROGUARD_RTSP_ALLOW_UNPINNED_HOSTNAMES", "true")
    with pytest.raises(RTSPValidationError, match="pinned connection policy"):
        validate_rtsp_url("rtsp://camera.local/live", resolve=False)
