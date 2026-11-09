from app.services.go2rtc import (
    Go2RTCService,
    Go2RTCError,
    build_go2rtc_live_url,
    build_go2rtc_source_url,
    build_go2rtc_webrtc_url,
)
import pytest


def test_go2rtc_urls_use_documented_paths_and_stable_stream_name(monkeypatch):
    monkeypatch.setenv("GO2RTC_BASE_URL", "https://video.example/rtc")
    monkeypatch.setenv("GO2RTC_RTSP_URL", "rtsp://127.0.0.1:8556")

    assert (
        build_go2rtc_webrtc_url("cam/one")
        == "wss://video.example/rtc/api/ws?src=cam%2Fone"
    )
    assert (
        build_go2rtc_live_url("cam/one")
        == "https://video.example/rtc/api/stream.m3u8?src=cam%2Fone"
    )
    assert (
        build_go2rtc_source_url("cam/one")
        == "rtsp://127.0.0.1:8556/cam%2Fone"
    )


def test_register_stream_uses_put_for_new_and_patch_for_existing(monkeypatch):
    service = Go2RTCService()
    requests = []
    responses = iter(({}, {"camera-1": {"producers": []}}))

    monkeypatch.setattr(service, "start", lambda: None)

    def request(method, path, query=None):
        requests.append((method, path, query))
        if method == "GET":
            return next(responses)
        return None

    monkeypatch.setattr(service, "_request", request)

    service.register_stream("camera-1", "rtsp://camera.example/live")
    service.register_stream("camera-1", "rtsp://camera.example/updated")

    assert requests == [
        ("GET", "/api/streams", None),
        (
            "PUT",
            "/api/streams",
            {"src": "rtsp://camera.example/live", "name": "camera-1"},
        ),
        ("GET", "/api/streams", None),
        (
            "PATCH",
            "/api/streams",
            {"src": "rtsp://camera.example/updated", "name": "camera-1"},
        ),
    ]


def test_stream_reconciliation_revalidates_production_destinations(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("AEROGUARD_RTSP_ALLOW_UNPINNED_HOSTNAMES", "true")
    service = Go2RTCService()
    service._desired_streams["camera-1"] = "rtsp://camera.local/live"
    monkeypatch.setattr(
        service,
        "_request",
        lambda method, path, query=None: {"camera-1": {}} if method == "GET" else None,
    )

    with pytest.raises(Go2RTCError, match="source URL is not allowed"):
        service._reconcile_streams_locked()

    assert service._desired_streams == {}


def test_go2rtc_config_binds_webrtc_listener_to_loopback():
    from pathlib import Path
    import yaml

    config_path = Path(__file__).parents[1] / "config" / "go2rtc.yaml"
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))

    assert config["webrtc"]["listen"] == "127.0.0.1:8555"


def test_start_refuses_an_unmanaged_go2rtc_process(monkeypatch):
    service = Go2RTCService()
    monkeypatch.setattr(service, "is_available", lambda: True)

    with pytest.raises(Go2RTCError, match="unmanaged process"):
        service.start()

    assert service._process is None


def test_start_reuses_only_an_available_managed_process(monkeypatch):
    class RunningProcess:
        def poll(self):
            return None

    service = Go2RTCService()
    service._process = RunningProcess()
    reconciled = []
    watcher_started = []
    monkeypatch.setattr(service, "is_available", lambda: True)
    monkeypatch.setattr(
        service,
        "_reconcile_streams_locked",
        lambda: reconciled.append(True),
    )
    monkeypatch.setattr(service, "_start_watcher_locked", lambda: watcher_started.append(True))

    service.start()

    assert reconciled == [True]
    assert watcher_started == [True]
