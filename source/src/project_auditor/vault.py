"""Authenticated local project snapshots. No default path or stored keys."""

import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from .workspace import Workspace

LEGACY = bytes.fromhex("5652504101")
PREVIOUS = bytes.fromhex("5652504102")
MAGIC = b"PAUD\x03"
LIMIT = 16_000_000


def _cipher(password, salt, version=MAGIC):
    if len(password) < 12:
        raise ValueError("Password too short")
    key = Scrypt(
        salt=salt, length=32, n=2**15 if version == LEGACY else 2**17, r=8, p=1
    ).derive(password.encode())
    return AESGCM(key)


def seal(workspace, password):
    # Match the desktop's policy on new writes. Never normalize a password or
    # change the read policy for existing projects.
    if not password or password.isspace():
        raise ValueError("Blank password")
    salt = os.urandom(16)
    nonce = os.urandom(12)
    payload = workspace.model_dump_json().encode()
    if len(payload) + 49 > LIMIT:
        raise ValueError("Snapshot too large")
    return MAGIC + salt + nonce + _cipher(password, salt).encrypt(nonce, payload, MAGIC)


def check_header(blob):
    if not blob.startswith((MAGIC, PREVIOUS, LEGACY)) or not 49 < len(blob) <= LIMIT:
        raise ValueError("Invalid snapshot")


def unseal(blob, password):
    check_header(blob)
    data = _cipher(password, blob[5:21], blob[:5]).decrypt(
        blob[21:33], blob[33:], blob[:5]
    )
    try:
        return Workspace.model_validate_json(
            data, context={"authenticated_snapshot": True}
        )
    except ValueError:
        # A schema error can contain decrypted fields. Do not retain it in
        # the exception chain or conflate it with an authentication failure.
        del data
    raise ValueError("Invalid snapshot")


def backup(path, workspace, password):
    """Verify ciphertext before publishing a new file, without overwriting."""
    target = Path(path)
    blob = seal(workspace, password)
    with NamedTemporaryFile(
        mode="w+b",
        dir=target.parent,
        prefix=".auditor-",
        suffix=".partial",
        delete=False,
    ) as file:
        staging = Path(file.name)
        try:
            if file.write(blob) != len(blob):
                raise OSError("Backup incomplete")
            file.flush()
            os.fsync(file.fileno())
            file.seek(0)
            # One extra byte detects trailing data without allocating the size limit.
            if file.read(len(blob) + 1) != blob:
                raise OSError("Backup verification failed")
            file.close()
            # Windows rename and POSIX hard-link publication both fail if the
            # destination exists. A check followed by replace would not.
            if os.name == "nt":
                os.rename(staging, target)
            else:
                os.link(staging, target)
        finally:
            file.close()
            staging.unlink(missing_ok=True)
