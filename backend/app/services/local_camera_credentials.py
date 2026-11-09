from __future__ import annotations

import base64
import ctypes
import os
from ctypes import wintypes

from sqlalchemy.types import Text, TypeDecorator
from sqlalchemy import text


PREFIX = "dpapi:v1:"


class CameraCredentialError(RuntimeError):
    pass


if os.name == "nt":
    class _DataBlob(ctypes.Structure):
        _fields_ = [
            ("cbData", wintypes.DWORD),
            ("pbData", ctypes.POINTER(ctypes.c_ubyte)),
        ]

    _crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_DataBlob),
        wintypes.LPCWSTR,
        ctypes.POINTER(_DataBlob),
        wintypes.LPVOID,
        wintypes.LPVOID,
        wintypes.DWORD,
        ctypes.POINTER(_DataBlob),
    ]
    _crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DataBlob),
        ctypes.POINTER(wintypes.LPWSTR),
        ctypes.POINTER(_DataBlob),
        wintypes.LPVOID,
        wintypes.LPVOID,
        wintypes.DWORD,
        ctypes.POINTER(_DataBlob),
    ]
    _kernel32.LocalFree.argtypes = [wintypes.HLOCAL]


def _protect(value: str) -> str:
    if os.name != "nt":
        raise CameraCredentialError("Camera credential protection requires Windows DPAPI")
    raw = value.encode("utf-8")
    source = (ctypes.c_ubyte * len(raw)).from_buffer_copy(raw)
    input_blob = _DataBlob(len(raw), source)
    output_blob = _DataBlob()
    if not _crypt32.CryptProtectData(
        ctypes.byref(input_blob), "AeroGuard camera URL", None, None, None, 0,
        ctypes.byref(output_blob)
    ):
        raise CameraCredentialError("Windows DPAPI could not protect camera credentials")
    try:
        protected = ctypes.string_at(output_blob.pbData, output_blob.cbData)
    finally:
        _kernel32.LocalFree(output_blob.pbData)
    return PREFIX + base64.urlsafe_b64encode(protected).decode("ascii")


def _unprotect(value: str) -> str:
    if not value.startswith(PREFIX):
        return value
    if os.name != "nt":
        raise CameraCredentialError("Camera credential protection requires Windows DPAPI")
    try:
        protected = base64.urlsafe_b64decode(value[len(PREFIX):].encode("ascii"))
    except (ValueError, UnicodeEncodeError) as exc:
        raise CameraCredentialError("Protected camera credentials are malformed") from exc
    source = (ctypes.c_ubyte * len(protected)).from_buffer_copy(protected)
    input_blob = _DataBlob(len(protected), source)
    output_blob = _DataBlob()
    description = wintypes.LPWSTR()
    if not _crypt32.CryptUnprotectData(
        ctypes.byref(input_blob), ctypes.byref(description), None, None, None, 0,
        ctypes.byref(output_blob)
    ):
        raise CameraCredentialError("Protected camera credentials could not be decrypted")
    try:
        return ctypes.string_at(output_blob.pbData, output_blob.cbData).decode("utf-8")
    except UnicodeDecodeError as exc:
        raise CameraCredentialError("Protected camera credentials are invalid") from exc
    finally:
        _kernel32.LocalFree(output_blob.pbData)
        if description:
            _kernel32.LocalFree(description)


def protect_camera_url(value: str) -> str:
    return value if value.startswith(PREFIX) else _protect(value)


def reveal_camera_url(value: str) -> str:
    return _unprotect(value)


class ProtectedCameraURL(TypeDecorator):
    impl = Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return protect_camera_url(value) if value is not None else None

    def process_result_value(self, value, dialect):
        return reveal_camera_url(value) if value is not None else None


def migrate_legacy_camera_urls(db) -> int:
    rows = db.execute(
        text("SELECT camera_id, stream_url FROM cameras")
    ).fetchall()
    migrated = 0
    for camera_id, value in rows:
        if value is None or value.startswith(PREFIX):
            continue
        db.execute(
            text(
                "UPDATE cameras SET stream_url = :stream_url "
                "WHERE camera_id = :camera_id"
            ),
            {
                "camera_id": camera_id,
                "stream_url": _protect(value),
            },
        )
        migrated += 1
    if migrated:
        db.commit()
    return migrated
