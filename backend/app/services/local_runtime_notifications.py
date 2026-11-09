from __future__ import annotations

from dataclasses import dataclass
from threading import RLock
from typing import Callable


@dataclass(frozen=True)
class LocalRuntimeNotification:
    event_type: str
    policy_version: int | None = None
    policy_status: str | None = None
    feature_key: str | None = None
    camera_id: str | None = None
    camera_ids: tuple[str, ...] = ()
    reason_code: str | None = None


_lock = RLock()
_subscribers: set[Callable[[LocalRuntimeNotification], None]] = set()
_last_versions: dict[str, int] = {}
_last_payloads: dict[str, LocalRuntimeNotification] = {}


def subscribe(callback: Callable[[LocalRuntimeNotification], None]) -> None:
    with _lock:
        _subscribers.add(callback)


def unsubscribe(callback: Callable[[LocalRuntimeNotification], None]) -> None:
    with _lock:
        _subscribers.discard(callback)


def publish(notification: LocalRuntimeNotification) -> None:
    key = notification.event_type
    version = notification.policy_version
    with _lock:
        if version is not None and version < _last_versions.get(key, -1):
            return
        if version is not None and _last_payloads.get(key) == notification:
            return
        if version is not None:
            _last_versions[key] = version
            _last_payloads[key] = notification
        subscribers = tuple(_subscribers)
    for callback in subscribers:
        try:
            callback(notification)
        except Exception:
            import logging

            logging.getLogger(__name__).exception(
                "Local runtime entitlement notification failed"
            )
