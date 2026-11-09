from threading import RLock

from app.ai.processor import AIProcessor
from app.services.local_runtime_notifications import (
    LocalRuntimeNotification,
    publish,
    subscribe,
    unsubscribe,
)


def test_notification_deduplicates_older_policy_versions():
    received = []

    def callback(notification):
        received.append(notification)

    subscribe(callback)
    try:
        publish(
            LocalRuntimeNotification(
                event_type="TEST_POLICY_CHANGED",
                policy_version=4,
            )
        )
        publish(
            LocalRuntimeNotification(
                event_type="TEST_POLICY_CHANGED",
                policy_version=3,
            )
        )
    finally:
        unsubscribe(callback)

    assert [notification.policy_version for notification in received] == [4]


def test_processor_stops_only_quota_blocked_cameras():
    processor = AIProcessor.__new__(AIProcessor)
    processor._active_camera_lock = RLock()
    processor._active_cameras = {"camera-1", "camera-2"}
    processor._starting_cameras = set()
    processor._stop_flags = {}

    processor.handle_local_runtime_notification(
        LocalRuntimeNotification(
            event_type="ENTITLEMENT_CHANGED",
            camera_ids=("camera-2",),
        )
    )

    assert processor._stop_flags == {"camera-2": True}
