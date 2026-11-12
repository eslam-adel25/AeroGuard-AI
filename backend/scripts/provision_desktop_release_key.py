"""Provision a dedicated Ed25519 release key on trusted signing infrastructure."""
from __future__ import annotations

import base64
import json
import secrets
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.services.license_signing import ProtectedFileKeyProvider, SigningKeyError
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def provision_key(directory: Path) -> dict[str, str]:
    if not directory.is_absolute():
        raise ValueError("Key directory must be an absolute path outside the repository.")
    if directory.is_symlink():
        raise ValueError("Key directory cannot be a symbolic link.")
    directory = directory.resolve()
    if directory.exists() and any(directory.iterdir()):
        raise ValueError("Key directory is not empty; existing key material was left untouched.")

    key_id = secrets.token_hex(16)
    private_key = Ed25519PrivateKey.generate()
    provider = ProtectedFileKeyProvider(directory=directory)
    provider.store_private_key(key_id, private_key)
    public_key = private_key.public_key()
    return {
        "keyId": key_id,
        "centralPublicKeyBase64": base64.b64encode(
            public_key.public_bytes(
                serialization.Encoding.Raw,
                serialization.PublicFormat.Raw,
            )
        ).decode("ascii"),
        "desktopPublicKeyBase64": base64.b64encode(
            public_key.public_bytes(
                serialization.Encoding.DER,
                serialization.PublicFormat.SubjectPublicKeyInfo,
            )
        ).decode("ascii"),
    }


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if len(args) != 1:
        print(
            "Usage: python backend/scripts/provision_desktop_release_key.py "
            "<absolute-key-directory>",
            file=sys.stderr,
        )
        return 2
    try:
        result = provision_key(Path(args[0]).expanduser())
    except (OSError, ValueError, SigningKeyError) as exc:
        print(f"Release key provisioning failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
