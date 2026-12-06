from datetime import timedelta

from eth_keys import keys
from eth_utils import keccak
from fastapi.testclient import TestClient
import pytest
from sqlalchemy.orm import Session

from lookout import agent_payment_setup
from lookout.agent_wallet_setup import agent_signer, deployment_data, proxy_artifact
from lookout.api import create_app
from lookout.auth import require_user
from lookout.config import Settings
from lookout.ens import calldata
from lookout.store import AgentAccount, AgentPaymentSetup, AgentWalletSetup, PendingExecutorIndex, now


@pytest.mark.parametrize("legacy_broadcaster", [False, True])
def test_agent_owner_provisions_and_resumes_a_verified_wallet(tmp_path, legacy_broadcaster):
    app = create_app(Settings(database_url=f"sqlite:///{tmp_path}/wallet.sqlite", lookout_agent_signer_seed="19" * 32))
    user = "wallet-owner"
    app.dependency_overrides[require_user] = lambda: user
    wallet = keys.PrivateKey(bytes.fromhex("12" * 32))
    owner = wallet.public_key.to_address()
    broadcaster = proxy_artifact()[2] if legacy_broadcaster else owner
    address, tx = "0x" + "42" * 20, "0x" + "23" * 32
    fields = {"owner": owner, "recovery": owner}

    class Relay:
        stage = 0
        mined = False
        encoded = "0x"

        def rpc(self, method, *_):
            if method == "eth_chainId":
                return "0x128"
            if not self.mined:
                return None
            if method == "eth_getTransactionByHash":
                return {"input": self.encoded, "from": owner, "to": None}
            assert method == "eth_getTransactionReceipt"
            return {"status": "0x1", "contractAddress": address}

        def call(self, _address, selector, _output):
            return {calldata("setupStage()", []): (self.stage,), calldata("owner()", []): (owner,),
                    calldata("getRecovery()", []): (owner,), calldata("implementation()", []): (proxy_artifact()[1],),
                    calldata("getBroadcasters()", []): ((broadcaster,),)}[selector]

    relay = app.state.ens_account_networks[296] = Relay()
    with TestClient(app) as client:
        def new_agent(name):
            agent = client.post("/v1/agents", json={"name": name}).json()["id"]
            return f"/v1/agents/{agent}/wallet/setup"

        def sign(path):
            message = client.post(path + "/challenge", json=fields).json()["message"].encode()
            digest = keccak(b"\x19Ethereum Signed Message:\n" + str(len(message)).encode() + message)
            return {**fields, "signature": wallet.sign_msg_hash(digest).to_hex()}

        base, other = new_agent("Quote scout"), new_agent("Independent specialist")
        agent_id, other_id = (path.split("/")[3] for path in (base, other))
        inventory = "/v1/agent-wallets"
        assert client.get(inventory).json() == [
            {"agent_id": agent_id, "address": None, "setup_owner": None},
            {"agent_id": other_id, "address": None, "setup_owner": None},
        ]
        assert client.get(base).json() == {}
        assert client.get(base.replace("/wallet/setup", "/identity")).json() is None
        proof = sign(base)
        assert client.post(other + "/prepare", json=proof).status_code == 403
        prepared = client.post(base + "/prepare", json=proof).json()
        assert prepared["data"] == deployment_data(owner, owner)
        assert client.get(inventory).json()[0]["setup_owner"] == owner
        assert client.post(base + "/prepare", json=proof).json()["signer"] == prepared["signer"]
        assert client.post(other + "/prepare", json=sign(other)).json()["signer"] != prepared["signer"]
        payload = {"transaction": tx}
        assert client.post(base + "/confirm", json=payload).json() == {"pending": True}
        relay.mined = True
        assert client.post(base + "/confirm", json=payload).status_code == 409
        relay.encoded = deployment_data(owner, broadcaster)
        assert client.post(base + "/confirm", json=payload).json() == {"address": address, "stage": 0}
        assert client.get(base).json() == {**fields, "deployment_hash": tx}
        assert client.post(base + "/prepare", json=proof).json()["deployment_hash"] == tx
        assert client.post(other + "/confirm", json=payload).status_code == 409
        relay.stage = 3
        assert client.post(base + "/confirm", json=payload).json() == {"address": address, "stage": 3}
        assert client.post(base + "/prepare", json=proof).json() == {"address": address}
        assert client.get(base).json() == {"address": address}
        assert client.get(inventory).json()[0] == {"agent_id": agent_id, "address": address, "setup_owner": None}
        assert client.get(base.replace("/wallet/setup", "/identity")).json() is None
        user = "another-workspace"
        assert client.post(base + "/confirm", json=payload).status_code == 404
        assert client.get(base).status_code == 404
        assert client.get(inventory).json() == []


def test_paid_policy_can_prepare_and_return_owner_calldata_without_hosted_key(tmp_path, monkeypatch):
    settings = Settings(database_url=f"sqlite:///{tmp_path}/payments.sqlite", lookout_agent_signer_seed="19" * 32)
    app = create_app(settings)
    app.dependency_overrides[require_user] = lambda: "owner"
    owner, account, executor = ("0x" + part * 20 for part in ("11", "22", "33"))
    tx_hash = "0x" + "55" * 32
    contract_creation = None

    class Relay:
        def rpc(self, method, *_):
            return {"eth_chainId": "0x128",
                    "eth_getTransactionByHash": {"input": contract_creation, "from": owner, "to": None},
                    "eth_getTransactionReceipt": {"status": "0x1", "contractAddress": executor}}[method]

    def configure(runtime_settings, payload):
        assert not runtime_settings.lookout_hedera_broadcaster_key.get_secret_value()
        assert payload["owner"] == owner and payload["account"] == account and payload["executor"] == executor
        if "signature" in payload:
            assert payload["intent"]["ownerBroadcasts"] is True
            return {"walletTransaction": {"to": account, "data": "0x1234"}}
        return {"kind": "Guard", "typed": {"domain": {}}, "ownerBroadcasts": True}

    app.state.ens_account_networks[296] = Relay()
    monkeypatch.setattr(agent_payment_setup, "facilitator_support", lambda _minute, _base_url: ("0.0.55", ()))
    monkeypatch.setattr(agent_payment_setup, "remote_json", lambda _: {"evm_address": "0x" + "77" * 20})
    monkeypatch.setattr(agent_payment_setup, "runtime_configure", configure)
    with TestClient(app) as client:
        agent = client.post("/v1/agents", json={"name": "Buyer"}).json()["id"]
        with Session(app.state.engine) as db, db.begin():
            db.add(AgentAccount(agent_id=agent, chain_id=296, address=account,
                                signer_address=agent_signer(settings, agent).public_key.to_address()))
            db.add(AgentWalletSetup(agent_id=agent, wallet_owner=owner, recovery=owner, deployment_hash="0x" + "44" * 32))
        root = f"/v1/agents/{agent}"
        assert client.post(root + "/policy-drafts", json={"action": "ask_paid_question", "approval": "delegated",
                           "recipient_scope": "any_external", "max_per_action_tinybar": 100, "budget_tinybar": 500,
                           "expires_at": "2090-01-01T00:00:00Z"}).status_code == 201
        base = root + "/wallet/x402"
        prepared = client.post(base + "/prepare")
        assert prepared.status_code == 200
        contract_creation = prepared.json()["data"]
        assert client.post(base + "/confirm", json={"transaction": tx_hash}).json() == {"executor": executor}
        operation = client.post(base + "/next").json()["operation"]
        approved = client.post(base + "/approve", json={"operation": operation, "signature": "0x" + "11" * 65})
        assert approved.json() == {"walletTransaction": {"to": account, "data": "0x1234"}}

        stamp = now()
        monkeypatch.setattr(agent_payment_setup, "now", lambda: stamp)
        with Session(app.state.engine) as db, db.begin():
            agent_payment_setup.watch_executor_index(db, db.get(AgentPaymentSetup, agent))

        class Chain:
            broadcasters = []

            def call(self, address, selector, output):
                assert (address, selector, output) == (account, calldata("getBroadcasters()", []), ["address[]"])
                return (self.broadcasters,)

        chain = Chain()
        monkeypatch.setattr(agent_payment_setup.ens, "Sepolia", lambda _: chain)
        monkeypatch.setattr(agent_payment_setup, "executor_contract_id", lambda _: "0.0.100")
        assert not agent_payment_setup.index_pending_executor(app.state.engine, settings)
        chain.broadcasters = [executor]
        assert not agent_payment_setup.index_pending_executor(app.state.engine, settings)
        stamp += timedelta(seconds=30)
        assert agent_payment_setup.index_pending_executor(app.state.engine, settings)
        with Session(app.state.engine) as db:
            assert db.get(PendingExecutorIndex, agent) is None
            assert db.get(AgentPaymentSetup, agent).executor_id == "0.0.100"
