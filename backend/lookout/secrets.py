import json
import re
from base64 import b64decode
from pathlib import Path
from datetime import timezone

from cryptography.exceptions import InvalidTag
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import FastAPI, HTTPException, Request, Response
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from .store import WorkspaceSecret, now


NAME = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,63}")
PRIVATE = {"Cache-Control": "no-store"}
MAX_ENVELOPE = 90_000


async def read_object(request: Request, limit: int):
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > limit:
            raise HTTPException(413, "Secret submission is too large.", headers=PRIVATE)
        body.extend(chunk)
    return json.loads(body)


def install_secrets(app: FastAPI, DB, User, key: str, transport_key_path: str, *, require_envelope: bool):
    cipher = Fernet(key.encode("ascii")) if key else None
    transport_key = None
    if transport_key_path:
        transport_key = serialization.load_pem_private_key(Path(transport_key_path).read_bytes(), password=None)
        if not isinstance(transport_key, rsa.RSAPrivateKey):
            raise ValueError("Settings transport key must be an RSA private key")
    available = cipher is not None and (transport_key is not None or not require_envelope)

    def value_from(data):
        fields = {"name", "wrapped_key", "nonce", "ciphertext"} if transport_key else {"name", "value"}
        if not isinstance(data, dict) or data.keys() != fields:
            raise ValueError
        if transport_key is None:
            return data["value"]
        def decode(field, max_encoded_length):
            value = data[field]
            if not isinstance(value, str) or len(value) > max_encoded_length:
                raise ValueError
            return b64decode(value, validate=True)

        wrapped = decode("wrapped_key", 4 * ((transport_key.key_size // 8 + 2) // 3))
        nonce = decode("nonce", 16)
        ciphertext = decode("ciphertext", 87_404)
        if len(nonce) != 12 or len(ciphertext) > 65_552 or len(wrapped) != transport_key.key_size // 8:
            raise ValueError
        content_key = transport_key.decrypt(wrapped, padding.OAEP(
            mgf=padding.MGF1(algorithm=hashes.SHA256()), algorithm=hashes.SHA256(), label=None,
        ))
        return AESGCM(content_key).decrypt(nonce, ciphertext, data["name"].encode()).decode()

    app.state.open_sealed_secret = value_from if transport_key else None

    def metadata(name, updated_at):
        return {"name": name, "updated_at": updated_at.replace(tzinfo=timezone.utc)}

    async def write_entry(request, user, db):
        if not available:
            raise HTTPException(503, "Secret storage is unavailable.", headers=PRIVATE)
        updated = now()
        try:
            data = await read_object(request, MAX_ENVELOPE)
            name = data["name"]
            if not isinstance(name, str) or not NAME.fullmatch(name):
                raise ValueError
            value = value_from(data)
            if not isinstance(value, str) or not value.strip() or len(value) > 16_384:
                raise ValueError
            payload = json.dumps({"v": 1, "owner": user, "name": name, "value": value}, ensure_ascii=False)
            encrypted = cipher.encrypt(payload.encode()).decode()
        except (AttributeError, KeyError, TypeError, ValueError, InvalidTag):
            raise HTTPException(422, "Send a valid secret name and value.", headers=PRIVATE) from None
        insert = sqlite_insert if db.get_bind().dialect.name == "sqlite" else postgres_insert
        statement = insert(WorkspaceSecret).values(owner=user, name=name, updated_at=updated, encrypted_value=encrypted)
        db.execute(statement.on_conflict_do_update(
            index_elements=[WorkspaceSecret.owner, WorkspaceSecret.name],
            set_={"encrypted_value": statement.excluded.encrypted_value, "updated_at": statement.excluded.updated_at},
        ))
        db.commit()
        return metadata(name, updated)

    @app.get("/v1/secrets")
    def list_secrets(user: User, db: DB, response: Response):
        response.headers.update(PRIVATE)
        rows = db.execute(
            select(WorkspaceSecret.name, WorkspaceSecret.updated_at)
            .where(WorkspaceSecret.owner == user)
            .order_by(WorkspaceSecret.name)
        )
        return {
            "available": available,
            "encrypted_transport": transport_key is not None,
            "secrets": [metadata(name, updated_at) for name, updated_at in rows],
        }

    @app.post("/v1/secrets")
    async def save_secret(request: Request, user: User, db: DB, response: Response):
        response.headers.update(PRIVATE)
        return await write_entry(request, user, db)

    @app.post("/v1/secrets/{name}/remove")
    def remove_secret(name: str, user: User, db: DB, response: Response):
        response.headers.update(PRIVATE)
        db.execute(delete(WorkspaceSecret).where(WorkspaceSecret.owner == user, WorkspaceSecret.name == name))
        db.commit()
        return {"removed": True}
