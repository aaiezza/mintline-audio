from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import socket
import uuid
from pathlib import Path


def default_directory() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", Path.home())) / ".mintline-audio"


def atomic_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    with temporary.open("w", encoding="utf-8") as output:
        json.dump(value, output, indent=2, allow_nan=False)
        output.flush()
        os.fsync(output.fileno())
    os.replace(temporary, path)
    if os.name != "nt":
        path.chmod(0o600)


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def authorized(config: dict, token: object) -> bool:
    return (
        isinstance(token, str)
        and len(token) <= 256
        and hmac.compare_digest(config["token_hash"], token_digest(token))
    )


def new_config(name: str, port: int, host_ip: str) -> tuple[dict, str]:
    token = secrets.token_urlsafe(32)
    return {
        "version": 1,
        "id": str(uuid.uuid4()),
        "name": name or socket.gethostname(),
        "port": port,
        "host_ip": host_ip,
        "token_hash": token_digest(token),
        "audio_access_approved": True,
    }, token
