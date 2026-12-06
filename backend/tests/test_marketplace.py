from eth_abi import decode, encode
from eth_keys import keys
from eth_utils import keccak
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from lookout.agent_calls import run_due_invocation
from lookout.agent_runtime import RuntimeDecision, run_due_agent
from lookout.api import create_app
from lookout.auth import require_user
from lookout.config import Settings
from lookout.ens import CHAIN_ID, REPUTATION_KEY, SEPOLIA_ETH, ZERO, calldata, dns_name, evm_preference, evm_preferences, payment_entries, prefers_sepolia_eth
from lookout import ens_accounts, registry
from lookout.store import AccountNamespace, Agent, AgentInvocation, AgentUpdate, SignalListing, SignalPurchase


def test_payment_preferences_require_complete_record():
    assert prefers_sepolia_eth(SEPOLIA_ETH)
    assert prefers_sepolia_eth(bytes.fromhex("00010000010100") + SEPOLIA_ETH)
    assert not prefers_sepolia_eth(SEPOLIA_ETH + SEPOLIA_ETH[:6])
    assert not prefers_sepolia_eth(bytes.fromhex("00010000010100"))
    assert evm_preference(CHAIN_ID, None) == SEPOLIA_ETH
    token = "0x" + "12" * 20
    ordered = evm_preference(296, token) + SEPOLIA_ETH
    assert evm_preferences(payment_entries(ordered)) == [
        {"chain_id": 296, "token": token}, {"chain_id": CHAIN_ID, "token": None},
    ]
    assert payment_entries(ordered + b"\x00") is None


def test_agent_calls_use_verified_parent_or_confirmed_payment(tmp_path):
    app = create_app(Settings(database_url=f"sqlite:///{tmp_path / 'calls.sqlite3'}", lookout_managed_models=True))
    owner = "alice"
    app.dependency_overrides[require_user] = lambda: owner
    wallet = "0x" + "11" * 20
    seller = "0x" + "22" * 20
    hash_ = "0x" + "33" * 32
    buyer = "0x" + "44" * 20
    listing_id = "11111111-1111-1111-1111-111111111111"
    seller_name = "research.bob.lookout.eth"
    teammate_name = "research.alice.lookout.eth"

    class Chain:
        root_owner = wallet
        tx = None

        def owner(self, name):
            return self.root_owner if name == "alice.lookout.eth" else wallet if name == teammate_name else seller

        def profile(self, name):
            assert name == seller_name
            return {"url": f"http://127.0.0.1:5173/discover?publisher={listing_id}", "recipient": seller}

        def rpc(self, method, *_):
            return {"eth_getCode": "0x", "eth_getTransactionByHash": self.tx,
                    "eth_getTransactionReceipt": {"status": "0x1", "blockHash": "block"} if self.tx else None}[method]

    chain = app.state.sepolia = Chain()
    engine = app.state.engine
    with TestClient(app) as client:
        caller = client.post("/v1/agents", json={"name": "Scout"}).json()["id"]
        teammate = client.post("/v1/agents", json={"name": "Research"}).json()["id"]
        owner = "bob"
        outside = client.post("/v1/agents", json={"name": "External researcher"}).json()["id"]
        base = f"/v1/agents/{caller}"
        assert client.get(f"{base}/updates").status_code == 404
        owner = "alice"
        with Session(engine) as db, db.begin():
            db.add(AccountNamespace(owner=owner, name="alice", wallet=wallet))
            db.add(SignalListing(
                id=listing_id, agent_id=outside, name=seller_name, wallet=seller, published=True,
                offer={"title": "HBAR quotes", "preview": "Market notes", "context": "Research", "price_wei": "123",
                       "signal": "Published observations", "source": "https://example.com/quotes"},
            ))
            db.add(SignalListing(id="22222222-2222-2222-2222-222222222222", agent_id=teammate,
                                 name=teammate_name, wallet=wallet, published=True, offer={}))

        def ask(target, key):
            assert client.post(f"{base}/conversation", headers={"Idempotency-Key": key},
                               json={"instruction": f"Ask {target} for evidence."}).status_code == 201

            def decide(job):
                assert job.team_agents == [{"id": teammate, "name": "Research", "account_ens": "alice.lookout.eth"}]
                return RuntimeDecision.model_validate({
                    "session_id": "scout", "agent_call": {"target": target, "question": "What evidence supports this?"},
                })

            assert run_due_agent(engine, decide, ens_chain=chain)

        chain.root_owner = seller
        ask(teammate_name, "unverified")
        assert "must still belong" in client.get(f"{base}/updates").json()[-1]["text"]
        assert not run_due_invocation(engine, lambda _: None)

        ask(teammate, "internal")
        assert "Free within your workspace" in client.get(f"{base}/updates").json()[-1]["text"]
        chain.root_owner = wallet

        def answer(job, target, paid):
            assert job.agent_id == target and job.invocation
            assert job.pending_messages == ["What evidence supports this?"]
            assert bool(job.purchased_signals) == paid
            assert job.session_id is None
            if paid:
                assert job.instructions == [] and job.memory_summary is None
                assert job.purchased_signals[0]["signal"] == "Published observations"
            return RuntimeDecision.model_validate({"session_id": "one-off", "update": {
                "kind": "result", "text": "Here is the requested evidence.",
            }})

        assert run_due_invocation(engine, lambda job: answer(job, teammate, False))
        assert client.get(f"{base}/updates").json()[-1]["kind"] == "agent_reply"
        assert client.get(f"{base}/signal-purchases").json() == []
        assert not run_due_invocation(engine, lambda _: None)
        with Session(engine) as db:
            internal_call = db.scalar(select(AgentInvocation))

        def attempt_team_rating(job):
            assert job.rateable_calls == []
            return RuntimeDecision.model_validate({
                "session_id": "scout", "agent_call": {"target": teammate, "question": "Call again"},
                "agent_rating": {"invocation_id": internal_call.id, "stars": 5},
            })

        # A response-only wake delivers the evidence without honoring a nested or self-workspace rating.
        assert run_due_agent(engine, attempt_team_rating, ens_chain=chain)
        assert not run_due_invocation(engine, lambda _: None)

        ask(seller_name, "outside")
        assert "has not enabled governed paid questions" in client.get(f"{base}/updates").json()[-1]["text"]
        assert not run_due_invocation(engine, lambda _: None)
        checkout = f"/v1/discover/{listing_id}/checkout"
        question = "What evidence supports this?"
        with Session(engine) as db, db.begin():
            offer = AgentUpdate(agent_id=caller, kind="agent_call_offer", text=question,
                                response=json.dumps({"listing_id": listing_id, "name": seller_name, "price_wei": "123"}))
            db.add(offer)
            db.flush()
            legacy_offer_id = offer.id
        payload = {"agent_id": caller, "buyer": buyer, "invocation_question": question, "invocation_offer_id": legacy_offer_id}
        assert client.post(checkout, json={**payload, "expected_price_wei": "122"}).status_code == 409
        assert client.post(checkout, json=payload).json()["detail"] == "New paid agent questions use governed x402 on Hedera Testnet."
        # In-flight purchases created before governed x402 remain settleable.
        with Session(engine) as db, db.begin():
            owner = db.get(Agent, caller).owner
            listing = db.get(SignalListing, listing_id)
            order_id = str(uuid5(NAMESPACE_URL, f"lookout:agent-call:{legacy_offer_id}"))
            db.add(SignalPurchase(id=order_id, owner=owner, agent_id=caller,
                                  snapshot={**listing.offer, "publisher": seller_name, "buyer": buyer, "recipient": seller,
                                            "invocation": {"question": question, "target_id": outside}}))
        quote = client.post(checkout, json={**payload, "expected_price_wei": "123"}).json()
        assert client.post(checkout, json=payload).json()["id"] == quote["id"]
        settle = f"/v1/signal-purchases/{quote['id']}/settle"
        assert client.post(settle, json={"tx_hash": hash_}).status_code == 409
        chain.tx = {"blockHash": "block", "from": buyer, "to": seller, "value": hex(123), "input": quote["data"]}
        for _ in range(2):
            assert client.post(settle, json={"tx_hash": hash_}).json()["tx_hash"] == hash_
        assert run_due_invocation(engine, lambda job: answer(job, outside, True))
        assert not run_due_invocation(engine, lambda _: None)
        reputation_path = f"/v1/discover/{listing_id}/reputation"
        assert client.get(reputation_path).json()["reputation"] is None

        def rate(job):
            assert job.rateable_calls == [{"invocation_id": quote["id"], "agent": seller_name, "question": question}]
            assert any("Here is the requested evidence." in item["text"] for item in job.responses)
            return RuntimeDecision.model_validate({
                "session_id": "scout", "agent_rating": {"invocation_id": quote["id"], "stars": 4},
                "agent_search": "HBAR quotes",
            })

        assert run_due_agent(engine, rate, ens_chain=chain)
        summary = {"average": 4.0, "count": 1}
        assert client.get(reputation_path).json() == {"name": seller_name, "scale": 5, "reputation": summary}
        assert client.get(f"/v1/discover/{listing_id}").json()["reputation"] == summary
        assert client.get("/v1/discover?q=HBAR").json()[0]["reputation"] == summary
        result = client.get(f"{base}/updates").json()
        match = next(item["discovery"]["matches"][0] for item in result if item["kind"] == "agent_discovery")
        assert match["reputation"] == summary
        assert result[-1]["text"] == f"I rated {seller_name} 4/5 based on our completed call."

        assert client.post(f"{base}/conversation", headers={"Idempotency-Key": "rerate"},
                           json={"instruction": "Rate the last agent again."}).status_code == 201

        def rerate(job):
            assert job.rateable_calls == []
            assert job.agent_matches["matches"][0]["reputation"] == summary
            return RuntimeDecision.model_validate({
                "session_id": "scout", "agent_rating": {"invocation_id": quote["id"], "stars": 1},
            })

        assert run_due_agent(engine, rerate, ens_chain=chain)
        assert client.get(reputation_path).json()["reputation"] == summary
        with Session(engine) as db:
            calls = db.scalars(select(AgentInvocation)).all()
            assert len(calls) == 2
            assert {call.purchase_id for call in calls} == {None, quote["id"]}
            assert {call.status for call in calls} == {"completed"}


def test_publish_search_checkout_and_receipt(tmp_path):
    app = create_app(Settings(
        database_url=f"sqlite:///{tmp_path / 'market.sqlite3'}",
        public_api_origin="https://api.example.com",
        opencode_runtime_url="https://runtime.example.com",
        opencode_runtime_token="test-runtime-token",
    ))
    app.dependency_overrides[require_user] = lambda: "test-owner"
    seller_key = keys.PrivateKey(bytes.fromhex("12" * 32))
    seller = seller_key.public_key.to_address()
    buyer = "0x" + "34" * 20
    name = "research.owner.lookout.eth"

    class Chain:
        registered = False
        profile_data = {"context": "HBAR markets", "url": "", "recipient": seller}
        receipt = None
        tx = None

        def owner(self, label):
            return seller if label == "owner.lookout.eth" or self.registered else ZERO

        def resolver(self, _label):
            return "0x" + "56" * 20

        def registry(self, _label):
            return "0x" + "78" * 20

        def call(self, address, *_):
            return (self.resolver(""),) if address != self.registry("") else (2000000000,)

        def profile(self, _name):
            return self.profile_data

        def chain_address(self, *_):
            return bytes.fromhex(seller[2:])

        def data_records(self, _name, keys):
            return [SEPOLIA_ETH if key == "payment-preference" else b"" for key in keys]

        def resolve(self, *_):
            return encode(["bytes"], [bytes.fromhex(seller[2:])])

        def rpc(self, method, *_):
            return {
                "eth_call": "0x",
                "eth_getCode": "0x",
                "eth_getTransactionReceipt": self.receipt,
                "eth_getTransactionByHash": self.tx,
            }[method]

    chain = app.state.sepolia = Chain()
    with TestClient(app) as client:
        publisher = client.post("/v1/agents", json={"name": "Research"}).json()
        path = f"/v1/agents/{publisher['id']}/identity"
        account_name = {"name": "owner.lookout.eth", "wallet": seller}
        assert client.get("/v1/identity").json() is None
        challenge = client.post("/v1/identity/challenge", json=account_name).json()["message"].encode()
        digest = keccak(b"\x19Ethereum Signed Message:\n" + str(len(challenge)).encode() + challenge)
        proof = {**account_name, "signature": seller_key.sign_msg_hash(digest).to_hex()}
        assert client.post("/v1/identity", json={**proof, "signature": "0x" + "ff" * 65}).status_code == 403
        assert client.post("/v1/identity", json=proof).json() == account_name
        prepared = client.post(f"{path}/prepare", json={
            "name": name, "wallet": seller, "context": "HBAR markets", "title": "Hedera lending rates",
            "preview": "Coverage for lending", "price_wei": "1000000",
            "source": "https://example.com/lending", "signal": "HBAR supply rate reached 4.5%.",
        })
        assert prepared.status_code == 200
        assert len(prepared.json()["transactions"]) == 2
        listing = client.get(path).json()
        reputation_url = f"https://api.example.com/v1/discover/{listing['id']}/reputation"
        record = calldata("setText(bytes,string,string)", ["bytes", "string", "string"],
                          dns_name(name), REPUTATION_KEY, reputation_url)
        assert record.hex() in prepared.json()["transactions"][0]["data"]
        assert client.get("/v1/discover").json() == []
        assert client.post(f"{path}/confirm").status_code == 409
        chain.registered = True
        chain.profile_data["url"] = f"http://127.0.0.1:5173/discover?publisher={listing['id']}"
        assert client.post(f"{path}/confirm").status_code == 200
        indexed = client.get("/v1/discover?q=hedera+lending").json()
        assert [item["name"] for item in indexed] == [name]
        assert "signal" not in indexed[0]
        assert client.get("/v1/discover?q=unrelated").json() == []
        listing_path = f"/v1/discover/{listing['id']}"
        profile = client.get(listing_path).json()
        assert profile["context"] == "HBAR markets"
        assert profile["chain_id"] == 11155111
        assert profile["reputation_url"] == ""
        rating_setup = f"{path}/reputation"
        assert client.post(rating_setup).json()["transaction"]["data"] == "0x" + record.hex()
        chain.profile_data["reputation_url"] = reputation_url
        assert client.post(rating_setup).json() == {"transaction": None}
        assert client.get(listing_path).json()["reputation_url"] == reputation_url
        mcp_path = f"{listing_path}/mcp"
        mcp_request = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "get_signal_offer"}}
        assert client.post(mcp_path, headers={"Origin": "https://untrusted.example"}, json=mcp_request).status_code == 403
        assert client.post(mcp_path, json=mcp_request).json()["result"]["isError"]
        chain.profile_data["mcp"] = f"https://api.example.com{mcp_path}"
        preview = client.post(mcp_path, json=mcp_request).json()["result"]["structuredContent"]
        assert preview["checkout"] == profile["url"]
        assert "signal" not in preview
        a2a_path = f"{listing_path}/a2a"
        card_path = f"{a2a_path}/.well-known/agent-card.json"
        assert client.get(card_path).status_code == 409
        chain.profile_data["a2a"] = f"https://api.example.com{card_path}"
        card = client.get(card_path).json()
        assert card["supportedInterfaces"][0]["url"] == f"https://api.example.com{a2a_path}"
        response = client.post(a2a_path, headers={"A2A-Version": "1.0"}, json={
            "jsonrpc": "2.0", "id": "offer", "method": "SendMessage",
            "params": {"message": {"role": "ROLE_USER", "messageId": "one", "parts": [{"text": "Latest offer"}]}},
        }).json()["result"]["message"]
        assert response["contextId"] and response["role"] == "ROLE_AGENT"
        assert response["parts"][1]["data"] == preview

        payment_prefs_path = f"{path}/payment-preferences"
        hbar = {"chain_id": 296, "token": None}
        eth = {"chain_id": CHAIN_ID, "token": None}
        assert client.post(payment_prefs_path, json={"preferences": [hbar]}).status_code == 422
        assert client.post(payment_prefs_path, json={"preferences": [eth, eth]}).status_code == 422
        prepared_preferences = client.post(payment_prefs_path, json={"preferences": [hbar, eth]})
        assert prepared_preferences.status_code == 200
        calls, = decode(["bytes[]"], bytes.fromhex(prepared_preferences.json()["data"][10:]))
        _, key, record = decode(["bytes", "string", "bytes"], calls[0][4:])
        assert key == "payment-preference"
        assert record == evm_preference(296, None) + SEPOLIA_ETH

        app.dependency_overrides[require_user] = lambda: "test-buyer"
        target = client.post("/v1/agents", json={"name": "Buyer"}).json()
        assert client.post(f"{path}/confirm").status_code == 404
        assert client.post(rating_setup).status_code == 404
        target_path = f"/v1/agents/{target['id']}"
        discovery_path = f"{target_path}/find-agents"
        headers = {"Idempotency-Key": "discover-1"}
        query = {"query": "HBAR markets"}
        assert client.post(f"/v1/agents/{publisher['id']}/find-agents", json=query, headers=headers).status_code == 404
        match = {"id": listing["id"], "name": name, "context": "HBAR markets", "title": "Hedera lending rates",
                 "reputation": None}
        requested = client.post(discovery_path, json=query, headers=headers)
        assert requested.status_code == 200
        assert requested.json()["discovery"] == {"requested": True, "matches": [match]}
        assert client.post(discovery_path, json=query, headers=headers).json() == requested.json()
        assert client.post(discovery_path, json={"query": "unrelated"}, headers=headers).status_code == 409
        assert client.get(f"{target_path}/updates").json()[-1:] == [requested.json()]
        assert client.get(f"{target_path}/memory").json() == {"notes": None}
        app.dependency_overrides[require_user] = lambda: "test-owner"
        assert client.post(f"/v1/agents/{publisher['id']}/find-agents", json=query, headers=headers).json()["discovery"]["matches"] == []
        app.dependency_overrides[require_user] = lambda: "test-buyer"
        quote = client.post(f"{listing_path}/checkout", json={"agent_id": target["id"], "buyer": buyer}).json()
        assert "signal" not in quote
        assert quote["recipient"] == seller
        delivery = f"/v1/agents/{target['id']}/signal-purchases"
        payment = f"/v1/signal-purchases/{quote['id']}/settle"
        payload = {"tx_hash": "0x" + "ab" * 32}
        assert client.post(payment, json=payload).status_code == 409
        assert client.get(delivery).json() == []
        chain.receipt = {"status": "0x1", "blockHash": "0x42"}
        chain.tx = {"from": buyer, "to": seller, "value": hex(10 ** 6), "blockHash": "0x42", "input": "0x"}
        assert client.post(payment, json=payload).status_code == 422
        chain.tx["input"] = quote["data"]
        delivered = client.post(payment, json=payload).json()
        assert delivered["signal"] == "HBAR supply rate reached 4.5%."
        assert client.post(payment, json=payload).json() == delivered
        assert client.get(delivery).json() == [delivered]


        def use_purchase(job):
            assert job.agent_id == target["id"]
            assert job.system_prompt.startswith("You are a proactive agent in Lookout.")
            assert job.purchased_signals[0]["signal"] == delivered["signal"]
            return RuntimeDecision.model_validate({"session_id": "buyer-session", "signal_search": "hedera lending"})

        assert run_due_agent(app.state.engine, use_purchase)
        suggestions = client.get(f"/v1/agents/{target['id']}/updates").json()
        assert [item["kind"] for item in suggestions] == ["welcome", "agent_discovery", "agent_discovery"]
        assert suggestions[-1]["discovery"] == {"requested": False, "matches": [match]}


def test_erc8004_receipt_and_ens_attestation_key():
    owner = "0x" + "12" * 20
    receipt = {"status": "0x1", "logs": [{
        "address": registry.ADDRESS,
        "topics": [registry.REGISTERED, hex(42), "0x" + "00" * 12 + owner[2:]],
    }]}
    assert registry.registered_id(receipt, owner) == 42
    assert registry.registered_id(receipt, "0x" + "78" * 20) is None
    assert registry.registration_key(42) == (
        "agent-registration[0x0001000003aa36a7148004a818bfb912233c491871b3d84c89a494bd9e][42]"
    )


def test_ensip28_signed_consent_is_bound_to_name_account_and_chain():
    signer = keys.PrivateKey(bytes.fromhex("34" * 32))
    address = signer.public_key.to_address()
    name = "research.owner.lookout.eth"
    current, expiry = 1000, 2000
    digest = ens_accounts.digest(name, 11155111, address, expiry)
    signature = signer.sign_msg_hash(digest).to_bytes()

    class Network:
        def __init__(self, contract=False):
            self.contract = contract

        def rpc(self, *_):
            return "0x6000" if self.contract else "0x"

        def call(self, *_):
            return (bytes.fromhex("1626ba7e"),)

    assert ens_accounts.proves_consent(Network(), name, 11155111, address, expiry, signature, current)
    assert not ens_accounts.proves_consent(Network(), "other.owner.lookout.eth", 11155111, address, expiry, signature, current)
    assert not ens_accounts.proves_consent(Network(), name, 296, address, expiry, signature, current)
    assert not ens_accounts.proves_consent(Network(), name, 11155111, address, expiry, signature, expiry)
    assert ens_accounts.proves_consent(Network(contract=True), name, 296, address, expiry, b"contract-proof", current)
import json
from uuid import NAMESPACE_URL, uuid5
