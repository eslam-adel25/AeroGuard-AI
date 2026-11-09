from __future__ import annotations

import json
import os
import ssl
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from . import license_signing


class LocalDesktopExchangeError(ValueError):
    pass


class _RejectRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


def _central_origin() -> str:
    value = (os.getenv("AEROGUARD_CENTRAL_ORIGIN") or "").strip()
    parsed = urlsplit(value)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
    ):
        raise LocalDesktopExchangeError("Trusted Central HTTPS origin is unavailable")
    return f"https://{parsed.netloc}"


def _request(url: str, *, method: str, proof: str | None = None, body: dict | None = None):
    data = None if body is None else json.dumps(body, separators=(",", ":")).encode("utf-8")
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    if proof:
        headers["DPoP"] = proof
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        opener = urllib.request.build_opener(
            urllib.request.HTTPSHandler(context=ssl.create_default_context()),
            _RejectRedirects(),
        )
        with opener.open(request, timeout=8) as response:
            if response.status != 200:
                raise LocalDesktopExchangeError("Central identity exchange failed")
            return json.loads(response.read(32_768).decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise LocalDesktopExchangeError(
            f"Central identity exchange rejected the ticket (HTTP {exc.code})"
        ) from exc
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        raise LocalDesktopExchangeError("Central identity service is unavailable") from exc


def exchange_ticket(ticket: str, proof: str) -> dict:
    origin = _central_origin()
    exchange = _request(
        f"{origin}/api/v1/oauth/local-exchange",
        method="POST",
        proof=proof,
        body={"ticket": ticket},
    )
    assertion = exchange.get("assertion")
    if not isinstance(assertion, str):
        raise LocalDesktopExchangeError("Central returned an invalid identity assertion")
    jwks = _request(f"{origin}/api/v1/.well-known/jwks.json", method="GET")
    try:
        return license_signing.verify_local_identity_assertion(assertion, jwks)
    except license_signing.SigningKeyError as exc:
        raise LocalDesktopExchangeError("Central identity assertion could not be verified") from exc
