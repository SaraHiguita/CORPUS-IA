"""Authenticated field encryption (AES-256-GCM) with key identifiers for rotation.

Stored format: ``v1:<kid>:<base64(nonce||ciphertext||tag)>``.
The associated data (AAD) binds a ciphertext to its owner and purpose, so a value
copied to another row or column fails to decrypt.
"""

from __future__ import annotations

import base64
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import get_settings


class DecryptionError(Exception):
    pass


def encrypt_field(plaintext: str, aad: str) -> str:
    s = get_settings()
    kid = s.active_key_id()
    key = s.keyring()[kid]
    nonce = os.urandom(12)
    ct = AESGCM(key).encrypt(nonce, plaintext.encode("utf-8"), aad.encode("utf-8"))
    return f"v1:{kid}:{base64.b64encode(nonce + ct).decode('ascii')}"


def decrypt_field(stored: str, aad: str) -> str:
    try:
        version, kid, b64 = stored.split(":", 2)
        if version != "v1":
            raise DecryptionError("unknown format")
        key = get_settings().keyring()[kid]
        raw = base64.b64decode(b64)
        return AESGCM(key).decrypt(raw[:12], raw[12:], aad.encode("utf-8")).decode("utf-8")
    except DecryptionError:
        raise
    except Exception as exc:  # wrong key, tampering, bad AAD, malformed value
        raise DecryptionError("cannot decrypt field") from exc


FILE_MAGIC = b"CORPUS1\x00"


def encrypt_bytes(data: bytes, aad: str) -> bytes:
    """File format: MAGIC || kid-length(1) || kid || nonce(12) || ciphertext+tag."""
    s = get_settings()
    kid = s.active_key_id()
    nonce = os.urandom(12)
    ct = AESGCM(s.keyring()[kid]).encrypt(nonce, data, aad.encode("utf-8"))
    kid_b = kid.encode("ascii")
    return FILE_MAGIC + bytes([len(kid_b)]) + kid_b + nonce + ct


def decrypt_bytes(blob: bytes, aad: str) -> bytes:
    try:
        if not blob.startswith(FILE_MAGIC):
            raise DecryptionError("unknown format")
        pos = len(FILE_MAGIC)
        n = blob[pos]
        kid = blob[pos + 1:pos + 1 + n].decode("ascii")
        rest = blob[pos + 1 + n:]
        return AESGCM(get_settings().keyring()[kid]).decrypt(rest[:12], rest[12:], aad.encode("utf-8"))
    except DecryptionError:
        raise
    except Exception as exc:
        raise DecryptionError("cannot decrypt file") from exc


def needs_reencryption(stored: str) -> bool:
    parts = stored.split(":", 2)
    return len(parts) != 3 or parts[1] != get_settings().active_key_id()
