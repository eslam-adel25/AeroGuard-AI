from __future__ import annotations

import ipaddress
import os
import re
import socket
from urllib.parse import urlsplit


MAX_RTSP_URL_LENGTH = 2048
DEFAULT_RTSP_PORTS = {554, 8554}
_PERCENT_ESCAPE = re.compile(r"%(?![0-9A-Fa-f]{2})")


class RTSPValidationError(ValueError):
    pass


def _configured_ports() -> set[int]:
    raw = os.getenv("AEROGUARD_RTSP_ALLOWED_PORTS", "554,8554")
    ports: set[int] = set()
    for value in raw.split(","):
        value = value.strip()
        if value:
            port = int(value)
            if not 1 <= port <= 65535:
                raise RTSPValidationError("Configured RTSP ports are invalid")
            ports.add(port)
    return ports or DEFAULT_RTSP_PORTS


def _is_allowed_address(address: str) -> bool:
    parsed = ipaddress.ip_address(address)
    if (
        parsed.is_unspecified
        or parsed.is_loopback
        or parsed.is_link_local
        or parsed.is_multicast
        or parsed.is_reserved
    ):
        return False
    if parsed.version == 4 and str(parsed) == "255.255.255.255":
        return False
    return parsed.is_private or os.getenv("AEROGUARD_RTSP_ALLOW_PUBLIC", "").lower() in {
        "1",
        "true",
        "yes",
    }


def validate_rtsp_url(
    value: str,
    *,
    resolve: bool = True,
    allowed_ports: set[int] | None = None,
) -> str:
    if not isinstance(value, str):
        raise RTSPValidationError("RTSP URL must be text")
    value = value.strip()
    if not value or len(value) > MAX_RTSP_URL_LENGTH:
        raise RTSPValidationError("RTSP URL is empty or too long")
    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise RTSPValidationError("RTSP URL contains control characters")
    if _PERCENT_ESCAPE.search(value):
        raise RTSPValidationError("RTSP URL contains invalid percent encoding")

    parsed = urlsplit(value)
    if parsed.scheme.lower() not in {"rtsp", "rtsps"} or not parsed.hostname:
        raise RTSPValidationError("A valid RTSP or RTSPS URL is required")
    try:
        port = parsed.port or 554
    except ValueError as exc:
        raise RTSPValidationError("RTSP URL port is invalid") from exc
    if port not in (allowed_ports or _configured_ports()):
        raise RTSPValidationError("RTSP URL port is not allowed")
    if parsed.username is not None and not parsed.username:
        raise RTSPValidationError("RTSP URL username is invalid")
    if parsed.password is not None and not parsed.username:
        raise RTSPValidationError("RTSP URL user-info is invalid")

    host = parsed.hostname
    try:
        addresses = {host} if ipaddress.ip_address(host) else set()
    except ValueError:
        addresses = set()
    runtime_environment = (
        os.getenv("ENVIRONMENT") or os.getenv("APP_ENV") or ""
    ).lower()
    if not addresses and runtime_environment in {"production", "prod"}:
        raise RTSPValidationError(
            "Hostname RTSP destinations require an approved pinned connection policy"
        )
    if resolve and not addresses:
        try:
            addresses = {
                result[4][0]
                for result in socket.getaddrinfo(
                    host,
                    port,
                    type=socket.SOCK_STREAM,
                )
            }
        except socket.gaierror as exc:
            raise RTSPValidationError("RTSP hostname could not be resolved") from exc
    if addresses and not all(_is_allowed_address(address) for address in addresses):
        raise RTSPValidationError("RTSP destination is not an allowed camera address")
    return value
