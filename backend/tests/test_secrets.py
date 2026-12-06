import json

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from lookout.agent_runtime import RuntimeDecision, run_due_agent
from lookout.api import create_app
from lookout.auth import require_user
from lookout.config import Settings
from lookout.demo_runtime import job_input
from lookout.store import WorkspaceSecret


def test_secret_values_are_encrypted_read_protected_and_owner_scoped(tmp_path):
    key = Fernet.generate_key()
    app = create_app(Settings(
        database_url=f"sqlite:///{tmp_path / 'test.db'}", lookout_secrets_key=key.decode(), lookout_managed_models=True,
    ))
    owner = "first"
    app.dependency_overrides[require_user] = lambda: owner
    with TestClient(app) as client:
        mounted = "/v1/secrets"
        data = {"name": "OPENAI_API_KEY", "value": "testing-credential"}
        assert client.get(mounted).json() == {"available": True, "encrypted_transport": False, "secrets": []}
        created = client.post(mounted, json=data)
        assert created.status_code == 200
        assert set(created.json()) == {"name", "updated_at"}
        assert created.headers["cache-control"] == "no-store"
        assert client.get(mounted).headers["cache-control"] == "no-store"
        assert client.get(f"{mounted}/{data['name']}").status_code == 404
        assert client.get(mounted).json()["secrets"] == [created.json()]
        invalid = client.post(mounted, json={**data, "name": "invalid name"})
        assert invalid.status_code == 422
        assert data["value"] not in invalid.text
        assert client.post(mounted, content=b"{" + b" " * 91_000).status_code == 413
        owner = "other"
        assert client.get(mounted).json()["secrets"] == []
        assert client.post(f"{mounted}/{data['name']}/remove").status_code == 200
        owner = "first"
        assert len(client.get(mounted).json()["secrets"]) == 1
        assert client.post(mounted, json={**data, "value": "replacement"}).status_code == 200
        with Session(app.state.engine) as db:
            row = db.get(WorkspaceSecret, (owner, data["name"]))
            assert json.loads(Fernet(key).decrypt(row.encrypted_value.encode())) == {
                "v": 1, "owner": owner, "name": data["name"], "value": "replacement",
            }
        agent = client.post("/v1/agents", json={"name": "Scout"}).json()
        assert client.post(f"/v1/agents/{agent['id']}/conversation", headers={"Idempotency-Key": "vault-isolation"},
                           json={"instruction": "What is stored in my credentials vault?"}).status_code == 201

        def inspect_job(job):
            prompt = job_input(job)
            assert data["name"] not in prompt and "replacement" not in prompt and row.encrypted_value not in prompt
            return RuntimeDecision.model_validate({"session_id": "scout", "update": {
                "kind": "progress", "text": "You can manage secrets in Settings.",
            }})

        assert run_due_agent(app.state.engine, inspect_job)
        assert client.post(f"{mounted}/{data['name']}/remove").status_code == 200
        assert client.get(mounted).json()["secrets"] == []


def test_secret_store_refuses_writes_without_an_encryption_key(tmp_path):
    app = create_app(Settings(database_url=f"sqlite:///{tmp_path / 'test.db'}", lookout_secrets_key=""))
    app.dependency_overrides[require_user] = lambda: "owner"
    with TestClient(app) as client:
        assert client.get("/v1/secrets").json() == {"available": False, "encrypted_transport": False, "secrets": []}
        assert client.post("/v1/secrets", json={"name": "API_KEY", "value": "test"}).status_code == 503


def test_public_api_requires_an_encrypted_secret_envelope(tmp_path):
    from base64 import b64encode

    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding, rsa
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    key_file = tmp_path / "transport.pem"
    key_file.write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption(),
    ))
    app = create_app(Settings(
        database_url=f"sqlite:///{tmp_path / 'test.db'}", public_api_origin="https://api.example.com",
        lookout_secrets_key=Fernet.generate_key().decode(), lookout_secrets_transport_key_file=str(key_file),
    ))
    app.dependency_overrides[require_user] = lambda: "owner"

    name = "API_KEY"
    content_key = AESGCM.generate_key(bit_length=256)
    nonce = b"test-nonce!!"
    wrapped = key.public_key().encrypt(content_key, padding.OAEP(
        mgf=padding.MGF1(algorithm=hashes.SHA256()), algorithm=hashes.SHA256(), label=None,
    ))
    ciphertext = AESGCM(content_key).encrypt(nonce, b"test-only-value", name.encode())
    envelope = {
        "name": name, "wrapped_key": b64encode(wrapped).decode(), "nonce": b64encode(nonce).decode(),
        "ciphertext": b64encode(ciphertext).decode(),
    }
    with TestClient(app) as client:
        assert client.get("/v1/secrets").json()["encrypted_transport"] is True
        assert client.post("/v1/secrets", json={"name": name, "value": "cleartext"}).status_code == 422
        mixed = client.post("/v1/secrets", json={**envelope, "value": "cleartext"})
        assert mixed.status_code == 422 and "cleartext" not in mixed.text
        assert client.post("/v1/secrets", json={**envelope, "name": "OTHER_KEY"}).status_code == 422
        assert client.post("/v1/secrets", json=envelope).status_code == 200
