from base64 import b64decode, b64encode
from datetime import timedelta
import json
from types import SimpleNamespace

from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest
from sqlalchemy.orm import Session

from lookout.agent_reputation import RatingDecision, rateable_calls, record_rating, reputation_by_listing
from lookout.agent_runtime import RuntimeDecision
from lookout.api import create_app
from lookout.auth import require_user
from lookout.config import Settings
from lookout.paid_question_buy import seller_endpoint
from lookout.paid_questions import encode_header, has_payment_approval, paid_question_id, price_question, quote_price, run_paid_question, workspace_executor
from lookout.store import AgentAccount, AgentActivity, AgentPaymentSetup, AgentUpdate, PaidAgentRequest, PaidQuestion, PaidQuestionOffer, PaidQuestionQuote, PaidQuestionTier, PolicyDraft, SignalListing, new_id, now


def test_owner_decides_and_revokes_specialist_approval(tmp_path):
    app = create_app(Settings(database_url=f"sqlite:///{tmp_path / 'approvals.sqlite3'}"))
    signed_in_user = "buyer"
    app.dependency_overrides[require_user] = lambda: signed_in_user
    with TestClient(app) as client:
        agent_id = client.post("/v1/agents", json={"name": "Buyer"}).json()["id"]
        signed_in_user = "seller"
        target = client.post("/v1/agents", json={"name": "Seller"}).json()["id"]
        listing_id = "9ac4c790-957b-49d7-a2da-5945171df6ed"
        seller = "research.test.lookout.eth"
        base = f"/v1/agents/{agent_id}"
        with Session(app.state.engine, expire_on_commit=False) as db, db.begin():
            listing = SignalListing(id=listing_id, agent_id=target, name=seller, wallet="0x" + "31" * 20, offer={})
            db.add(listing)
            terms = {"action": "ask_paid_question", "approval": "owner", "max_per_action_tinybar": 100,
                     "expires_at": (now() + timedelta(days=1)).isoformat()}
            policy = PolicyDraft(agent_id=agent_id, terms=terms)
            db.add(policy)
            db.flush()
            db.add(AgentPaymentSetup(agent_id=agent_id, draft_id=policy.id, deployment_config={}, executor_id="0.0.50"))
            requests = [PaidAgentRequest(buyer_id=agent_id, listing_id=listing_id, seller_name=seller,
                                         question=f"Question {i}", amount_tinybar=20, status="approval") for i in range(3)]
            db.add_all(requests)
            db.flush()
            for item in requests:
                db.add(AgentUpdate(agent_id=agent_id, kind="agent_call_offer", text=item.question, response=json.dumps({
                    "listing_id": listing_id, "name": seller, "price_wei": "1", "x402_id": item.id,
                })))
        path = f"{base}/paid-requests"
        assert client.post(f"{path}/{requests[0].id}/always").status_code == 404
        signed_in_user = "buyer"
        assert client.post(f"{path}/{requests[0].id}/always").json() == {"status": "queued"}
        assert client.post(f"{path}/{requests[1].id}/approve").json() == {"status": "queued"}
        assert client.post(f"{path}/{requests[2].id}/deny").json() == {"status": "denied"}
        assert client.post(f"{path}/{requests[2].id}/approve").status_code == 409
        updates = [item for item in client.get(f"{base}/updates").json() if item["kind"] == "agent_call_offer"]
        assert {item["call_offer"]["x402_status"] for item in updates} == {"queued", "denied"}
        assert client.get(f"{base}/payment-approvals").json() == [seller]
        with Session(app.state.engine) as db:
            assert has_payment_approval(db, agent_id, seller, policy)
            assert not has_payment_approval(db, agent_id, "other.test.lookout.eth", policy)
            assert not has_payment_approval(db, agent_id, seller, PolicyDraft(id="replacement", terms=policy.terms))
        assert client.post(f"{base}/payment-approvals/{seller}/revoke").json() == {"revoked": True}
        with Session(app.state.engine) as db:
            assert not has_payment_approval(db, agent_id, seller, policy)


def test_question_specific_quote_locks_amount_and_expires(tmp_path):
    app = create_app(Settings(database_url=f"sqlite:///{tmp_path / 'quotes.sqlite3'}"))
    app.dependency_overrides[require_user] = lambda: "seller"
    with TestClient(app) as client, Session(app.state.engine) as db, db.begin():
        agent = client.post("/v1/agents", json={"name": "Seller"}).json()["id"]
        listing_id = "095eb05f-29f5-4eb4-9f11-1014fd16ec42"
        name = "research.test.lookout.eth"
        db.add(SignalListing(id=listing_id, agent_id=agent, name=name, wallet="0x" + "31" * 20, offer={}))
        db.flush()
        offer = PaidQuestionOffer(listing_id=listing_id, seller_name=name, category="research", pay_to="0.0.21", amount_tinybar=20)
        tier = PaidQuestionTier(listing_id=listing_id, detailed_tinybar=80)
        db.add_all([offer, tier])
        db.flush()
        question = "What changed? What is the cause?"
        url = "https://lookout.example/x402"
        price = price_question(db, offer, question)
        assert price.amount_tinybar == 80
        assert price_question(db, offer, "What changed?").amount_tinybar == 20
        with pytest.raises(HTTPException, match="Request a price"):
            quote_price(db, "1" * 64, price, question, url, tiered=True, paying=True)
        assert quote_price(db, "2" * 64, price, question, url, tiered=True, paying=False).amount_tinybar == 80
        tier.detailed_tinybar = 100
        updated = price_question(db, offer, question)
        assert quote_price(db, "2" * 64, updated, question, url, tiered=True, paying=True).amount_tinybar == 80
        with pytest.raises(HTTPException, match="question or offer changed"):
            quote_price(db, "2" * 64, updated, "different question", url, tiered=True, paying=True)
        db.get(PaidQuestionQuote, "2" * 64).expires_at = now() - timedelta(seconds=1)
        with pytest.raises(HTTPException, match="quote expired"):
            quote_price(db, "2" * 64, updated, question, url, tiered=True, paying=True)


@pytest.mark.parametrize("private_facilitator", ["", "http://lookout-x402:9402"])
def test_paid_question_checks_real_receipt_boundary_and_keeps_private_context_out(tmp_path, monkeypatch, private_facilitator):
    origin = "https://api.example.test"
    app = create_app(Settings(database_url=f"sqlite:///{tmp_path / 'paid.sqlite3'}", public_api_origin=origin,
                              lookout_managed_models=True, lookout_x402_facilitator_url=private_facilitator))
    app.dependency_overrides[require_user] = lambda: "publisher"
    listing_id = "84ff9080-b206-4d6c-8587-77aaebb55ee8"
    pay_to, payer = "0.0.1234", "0.0.2345"
    wallet = "0x" + "23" * 20
    name = "research.publisher.lookout.eth"
    listing_path = f"/v1/discover/{listing_id}"
    subject, a2a_path, mcp_path = (f"{listing_path}/{suffix}" for suffix in ("x402", "a2a", "mcp"))
    resource = origin + subject
    question = {"question": "What does your source say about liquidity?"}
    transaction = "0.0.3456@1234567890.000000001"
    committed = False
    settlements = []

    class Resolver:
        preferences = [{"chain_id": 11155111, "token": None}]
        hedera_address = "0x" + "42" * 20

        def owner(self, value):
            assert value == name
            return wallet

        def profile(self, value):
            return {"url": f"http://127.0.0.1:5173/discover?publisher={listing_id}", "recipient": wallet,
                    "context": "Published liquidity research",
                    "payment_preferences": self.preferences,
                    "a2a": f"{origin}{a2a_path}/.well-known/agent-card.json", "mcp": f"{origin}{mcp_path}"}

        def chain_address(self, value, chain):
            assert value == name and chain == 296
            return bytes.fromhex(self.hedera_address[2:])

    app.state.sepolia = Resolver()
    monkeypatch.setattr("lookout.paid_questions.verify_seller", lambda *_: wallet)
    executor = "0.0.5678"
    facilitator = private_facilitator or "https://api.testnet.blocky402.com"

    def supported(_minute, base_url):
        assert base_url == private_facilitator
        return "0.0.3456", (executor,) if private_facilitator else ()

    monkeypatch.setattr("lookout.paid_questions.facilitator_support", supported)

    def payment_service(url, *_, **kwargs):
        if url.endswith("/verify"):
            assert url == f"{facilitator}/verify"
            return {"isValid": True, "payer": payer}
        if url.endswith("/settle"):
            assert url == f"{facilitator}/settle"
            assert kwargs == ({"timeout": 25} if private_facilitator else {})
            settlements.append(transaction)
            return {"success": True, "payer": payer, "transaction": transaction, "network": "hedera:testnet"}
        if url.endswith(f"/accounts/{payer}"):
            return {"account": payer, "evm_address": "0x" + "67" * 20}
        assert "/transactions/0.0.3456-1234567890-000000001" in url
        return {"transactions": [{"result": "SUCCESS", "transaction_id": "0.0.3456-1234567890-000000001",
                                  "transfers": [{"account": pay_to, "amount": 100 if committed else 1},
                                                {"account": payer, "amount": -100}]}]}

    monkeypatch.setattr("lookout.paid_questions.remote_json", payment_service)
    monkeypatch.setattr("lookout.marketplace.remote_json", payment_service)
    with TestClient(app) as client:
        seller = client.post("/v1/agents", json={"name": "Publisher"}).json()["id"]
        with Session(app.state.engine) as db, db.begin():
            db.add(SignalListing(id=listing_id, agent_id=seller, name=name, wallet=wallet, published=True,
                                 offer={"title": "Liquidity", "preview": "Fresh data", "price_wei": "123",
                                        "signal": "Published walk-forward findings.", "source": "https://example.test/data"}))
            db.add(AgentActivity(id=new_id(), agent_id=seller, revision=1, status="running", draft="Private seller draft",
                                 entries=[{"kind": "tool_call", "text": "Private seller tool log"}]))
        config_path = f"/v1/agents/{seller}/identity/paid-questions"
        offer = {"category": "experience", "pay_to": pay_to, "amount_tinybar": 100}
        assert client.post(config_path, json=offer).status_code == 409
        app.state.sepolia.preferences.append({"chain_id": 296, "token": None})
        assert client.post(config_path, json=offer).status_code == 409
        app.state.sepolia.hedera_address = wallet
        if private_facilitator:
            assert client.post(config_path, json=offer).status_code == 409
            app.state.sepolia.preferences = [{"chain_id": 296, "token": None}]
        assert client.post(config_path, json=offer).status_code == 200
        agent_card = client.get(f"/v1/discover/{listing_id}/a2a/.well-known/agent-card.json").json()
        assert any(skill["id"] == "answer-paid-question" for skill in agent_card["skills"])
        assert agent_card["capabilities"]["streaming"] is False
        monkeypatch.setattr("lookout.paid_question_buy.remote_json", lambda _: agent_card)
        buyer_item = SimpleNamespace(listing_id=listing_id, seller_name=name)
        assert seller_endpoint(origin, buyer_item) == resource
        agent_card["capabilities"]["extensions"][0]["params"]["url"] = "https://wrong.example/x402"
        with pytest.raises(ValueError, match="did not advertise"):
            seller_endpoint(origin, buyer_item)
        a2a_request = {
            "jsonrpc": "2.0", "id": 1, "method": "SendMessage",
            "params": {"metadata": {"skill": "answer-paid-question"},
                       "message": {"role": "ROLE_USER", "messageId": "test",
                                   "parts": [{"text": question["question"]}]}},
        }
        a2a_quote = client.post(a2a_path, json=a2a_request)
        assert a2a_quote.status_code == 402
        assert a2a_quote.json()["resource"]["url"].endswith("/a2a")
        challenge = client.post(subject, json=question)
        assert challenge.status_code == 402
        terms = json.loads(b64decode(challenge.headers["payment-required"]))
        assert "bazaar" in terms["extensions"]
        assert question["question"] not in json.dumps(terms)
        assert len(terms["accepts"]) == 1
        accepted = terms["accepts"][0]
        if private_facilitator:
            assert accepted["extra"] == {"assetTransferMethod": "transferExecutor", "executors": [executor]}
            proof = {"payer": payer, "executor": executor, "authorization": "0x1234"}
        else:
            proof = {"transaction": b64encode(b"signed-test-transaction").decode()}
        payment = {"x402Version": 2, "resource": {"url": resource}, "accepted": accepted, "payload": proof}
        headers = {"Idempotency-Key": "unguessable_test_order_key", "Payment-Signature": encode_header(payment)}
        app.state.sepolia.hedera_address = "0x" + "42" * 20
        assert client.post(subject, headers=headers, json=question).status_code == 409
        assert settlements == []
        app.state.sepolia.hedera_address = wallet
        pending = client.post(subject, headers=headers, json=question)
        assert pending.status_code == 202 and pending.json()["transaction"] == transaction
        rating_path = f"/v1/discover/{listing_id}/reputation"
        checkout_key = {"Idempotency-Key": headers["Idempotency-Key"]}
        rating = {"transaction": transaction, "stars": 4}
        assert client.post(rating_path, headers=checkout_key, json=rating).status_code == 404
        assert pending.json() == {"status": "queued", "transaction": transaction, "network": "hedera:testnet",
                                  "category": "experience", "payment_preference": {"name": name, "chain_id": 296,
                                                                                   "token": None, "address": wallet}}
        a2a_pending = client.post(a2a_path, headers=checkout_key, json=a2a_request)
        assert a2a_pending.status_code == 202
        assert a2a_pending.json()["result"]["message"]["parts"] == [{"text": "queued"}, {"data": pending.json()}]
        assert client.post(subject, headers=headers, json={"question": "A different question"}).status_code == 409
        assert client.post(subject, headers={**headers, "Idempotency-Key": "different_payment_claim_key"}, json=question).status_code == 409
        assert settlements == [transaction]
        assert run_paid_question(app.state.engine, lambda _: (_ for _ in ()).throw(AssertionError("Released without receipt")))
        wallet_path = f"/v1/agents/{seller}/wallet"
        assert client.get(wallet_path).json()["x402_earnings_tinybar"] == "0"
        with Session(app.state.engine) as db, db.begin():
            order = db.query(PaidQuestion).one()
            order.lease_until = now()
            order.payment = {**order.payment, "tool_log": "Private facilitator diagnostic"}
            order.evidence = {**order.evidence, "payment_preference": {**order.evidence["payment_preference"],
                                                                     "private_job": "Private seller job"}}
        committed = True

        def reply(job):
            assert job.invocation and job.third_party and job.memory_summary is None and not job.instructions
            assert "third party" in job.system_prompt
            assert job.name == name
            assert not job.notification_channels
            assert job.purchased_signals[0]["signal"] == "Published walk-forward findings."
            return RuntimeDecision(session_id="isolated-publisher", update={"kind": "result", "text": "Verified answer."},
                                   memory_summary=None)

        assert run_paid_question(app.state.engine, reply)
        app.dependency_overrides[require_user] = lambda: "unrelated-user"
        answer = client.post(subject, headers=checkout_key, json=question)
        metadata = {**pending.json(), "status": "completed", "source": "https://example.test/data"}
        assert answer.status_code == 200 and answer.json() == {**metadata, "answer": "Verified answer."}
        assert answer.headers["cache-control"] == "no-store"
        assert json.loads(b64decode(answer.headers["payment-response"])) == {
            "success": True, "network": "hedera:testnet", "transaction": transaction, "payer": payer,
        }
        a2a_answer = client.post(a2a_path, headers=checkout_key, json=a2a_request)
        assert a2a_answer.status_code == 200
        assert a2a_answer.headers["payment-response"] == answer.headers["payment-response"]
        assert a2a_answer.json()["result"]["message"]["parts"] == [{"text": "Verified answer."}, {"data": metadata}]
        no_key = client.post(a2a_path, json=a2a_request)
        assert no_key.status_code == 402 and "Verified answer." not in no_key.text
        no_stream = client.post(a2a_path, headers=checkout_key, json={**a2a_request, "method": "SendStreamingMessage"})
        assert no_stream.json()["error"]["code"] == -32601
        assert client.get(f"/v1/agents/{seller}/activity").status_code == 404
        assert client.get(mcp_path, headers={"Accept": "text/event-stream"}).status_code == 405
        mcp = client.post(mcp_path, headers=checkout_key, json={
            "jsonrpc": "2.0", "id": "public", "method": "tools/call", "params": {"name": "get_signal_offer"},
        })
        assert mcp.status_code == 200 and mcp.json()["result"]["structuredContent"]["preview"] == "Fresh data"
        for response in (mcp, no_key, no_stream, a2a_answer, answer):
            assert "Private seller" not in response.text
        assert "Verified answer." not in mcp.text
        app.dependency_overrides[require_user] = lambda: "publisher"
        assert client.post(rating_path, headers=checkout_key, json={**rating, "stars": "4"}).status_code == 422
        assert client.post(rating_path, headers=checkout_key, json={**rating, "stars": 6}).status_code == 422
        assert client.post(rating_path, headers={"Idempotency-Key": "another_private_order_key"}, json=rating).status_code == 404
        assert client.post(rating_path, headers=checkout_key, json={**rating, "transaction": transaction[:-1] + "2"}).status_code == 404
        with Session(app.state.engine) as db, db.begin():
            db.add(AgentAccount(agent_id=seller, chain_id=296, address="0x" + "67" * 20, signer_address=wallet))
        assert client.post(rating_path, headers=checkout_key, json=rating).status_code == 403
        with Session(app.state.engine) as db, db.begin():
            db.delete(db.get(AgentAccount, seller))
        rating_result = client.post(rating_path, headers=checkout_key, json=rating)
        reputation = {"average": 4.0, "count": 1}
        assert rating_result.status_code == 201 and rating_result.json() == {"reputation": reputation}
        assert rating_result.headers["Cache-Control"] == "no-store"
        assert client.post(rating_path, headers=checkout_key, json={**rating, "stars": 5}).status_code == 409
        assert client.get(rating_path).json()["reputation"] == reputation
        assert client.get("/v1/discover?q=liquidity").json()[0]["reputation"] == reputation
        with Session(app.state.engine) as db, db.begin():
            prior = db.get(PaidQuestion, paid_question_id(listing_id, None, checkout_key["Idempotency-Key"]))
            next_key = "different_paid_question_key"
            next_receipt = transaction[:-1] + "2"
            db.add(PaidQuestion(id=paid_question_id(listing_id, None, next_key), listing_id=listing_id, target_id=seller,
                                question="What is different?", evidence=prior.evidence, payment_fingerprint="1" * 64,
                                payment={**prior.payment, "transaction": next_receipt}, transaction=next_receipt,
                                answer="A second answer.", status="completed"))
        assert client.post(rating_path, headers={"Idempotency-Key": next_key},
                           json={**rating, "transaction": next_receipt}).status_code == 409
        wallet_view = client.get(wallet_path)
        assert wallet_view.headers["Cache-Control"] == "no-store"
        assert wallet_view.json() == {"address": None, "balance_evm_units": None, "x402_earnings_tinybar": "100"}
        assert settlements == [transaction]
        assert client.post(f"/v1/agents/{seller}/identity/paid-questions").json() == {"enabled": False}
        assert client.post(subject, json=question).status_code == 404
        app.dependency_overrides[require_user] = lambda: "unrelated-user"
        assert client.get(wallet_path).status_code == 404


def test_workspace_x402_rating_matches_the_completed_order(tmp_path):
    app = create_app(Settings(database_url=f"sqlite:///{tmp_path / 'rating.sqlite3'}"))
    owner = "buyer"
    app.dependency_overrides[require_user] = lambda: owner
    with TestClient(app) as client:
        buyer = client.post("/v1/agents", json={"name": "Buyer"}).json()["id"]
        other_buyer = client.post("/v1/agents", json={"name": "Other buyer in same workspace"}).json()["id"]
        owner = "seller"
        seller = client.post("/v1/agents", json={"name": "Seller"}).json()["id"]
        listing_id, request_id = new_id(), new_id()
        name, question = "research.seller.lookout.eth", "Why does this market diverge?"
        receipt = "0.0.3456@1234567890.000000001"
        with Session(app.state.engine) as db, db.begin():
            db.add(SignalListing(id=listing_id, agent_id=seller, name=name, wallet="0x" + "51" * 20,
                                 published=True, offer={}))
            call = PaidAgentRequest(id=request_id, buyer_id=buyer, listing_id=listing_id, question=question,
                                    seller_name=name, amount_tinybar=100, transaction=receipt, status="completed")
            answer = PaidQuestion(id=paid_question_id(listing_id, None, request_id), listing_id=listing_id, target_id=seller,
                                  question=question, evidence={"publisher": name, "pay_to": "0.0.12", "amount_tinybar": 100},
                                  payment_fingerprint="2" * 64, transaction=receipt, answer="Verified answer", status="queued",
                                  payment={"success": True, "network": "hedera:testnet", "transaction": receipt, "payer": "0.0.11"})
            db.add_all((call, answer))
            db.flush()
            decision = RatingDecision(invocation_id=request_id, stars=5)
            assert rateable_calls(db, buyer, "buyer") == []
            answer.status = "completed"
            assert rateable_calls(db, buyer, "seller") == []
            assert record_rating(db, buyer, "seller", decision) is None
            exact_order = answer.id
            answer.id = "9" * 64
            assert rateable_calls(db, buyer, "buyer") == []
            assert record_rating(db, buyer, "buyer", decision) is None
            answer.id = exact_order
            call.amount_tinybar = 99
            assert rateable_calls(db, buyer, "buyer") == []
            call.amount_tinybar = 100
            assert rateable_calls(db, buyer, "buyer") == [{"invocation_id": request_id, "agent": name, "question": question}]
            assert record_rating(db, buyer, "buyer", decision) == name
            assert record_rating(db, buyer, "buyer", decision) is None
            assert rateable_calls(db, other_buyer, "buyer") == []
            assert reputation_by_listing(db, [listing_id]) == {listing_id: {"average": 5.0, "count": 1}}


def test_paid_question_policy_requires_scope(tmp_path):
    app = create_app(Settings(database_url=f"sqlite:///{tmp_path / 'policy.sqlite3'}"))
    app.dependency_overrides[require_user] = lambda: "buyer"
    with TestClient(app) as client:
        agent = client.post("/v1/agents", json={"name": "Buyer"}).json()["id"]
        path = f"/v1/agents/{agent}/policy-drafts"
        policy = {"action": "ask_paid_question", "approval": "delegated", "max_per_action_tinybar": 100,
                  "budget_tinybar": 500, "expires_at": "2090-01-01T00:00:00Z"}
        assert client.post(path, json=policy).status_code == 422
        assert client.post(path, json={**policy, "recipient_scope": "specific_external",
                                       "seller_name": "agent.unknown.lookout.eth"}).status_code == 422
        assert client.post(path, json={**policy, "recipient_scope": "any_external"}).status_code == 201
        offer = SimpleNamespace(seller_name="agent.other.lookout.eth", amount_tinybar=100)
        with Session(app.state.engine) as db, pytest.raises(HTTPException, match="no admitted") as error:
            workspace_executor(app.state.settings, None, db, agent, offer, "unused", ())
        assert error.value.status_code == 409
        with Session(app.state.engine) as db, db.begin():
            from lookout.paid_question_buy import draft_for

            draft = draft_for(db, agent)
            draft.terms = {**draft.terms, "recipient_scope": "specific_external", "seller_name": "agent.approved.lookout.eth"}
        with Session(app.state.engine) as db, pytest.raises(HTTPException, match="outside the agent's") as error:
            workspace_executor(app.state.settings, None, db, agent, offer, "unused", ())
        assert error.value.status_code == 403
