import json
from base64 import b64encode
from datetime import timedelta
from io import BytesIO
from os import urandom
from urllib.parse import parse_qs, urlsplit

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from eth_abi import encode
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from lookout.agent_runtime import ProgressUpdate, RuntimeDecision, run_due_agent
from lookout.api import create_app
from lookout.auth import require_user
from lookout.config import Settings
from lookout.hedera_proposals import (DEPOSIT_EVENT, DEPOSIT_OPERATION, TRANSACTION_EVENT, ExecutionTarget,
                                      ProposalDecision, process_proposal, receipt_outcome, record_proposal)
from lookout.store import AgentAccount, AgentRuntimeState, HederaProposal, PersonalTelegramBot, TelegramConnection, now
from lookout.telegram import deliver_notice, enqueue_notice, migrate_personal_bot_tokens, send_message


def test_telegram_private_link_throttle_and_delivery(tmp_path):
    settings = Settings(database_url=f"sqlite:///{tmp_path / 'telegram.sqlite3'}",
                        lookout_telegram_bot_token="fixture-token",
                        lookout_telegram_bot_username="LookoutFixtureBot",
                        lookout_telegram_webhook_secret="fixture-secret")
    app = create_app(settings)
    owner = "first-owner"
    app.dependency_overrides[require_user] = lambda: owner
    path = "/v1/notifications/telegram"
    auth = {"X-Telegram-Bot-Api-Secret-Token": "fixture-secret"}
    with TestClient(app) as client:
        agent_id = client.post("/v1/agents", json={"name": "Test research"}).json()["id"]
        assert client.post(f"{path}/test").status_code == 409
        link = client.post(f"{path}/link").json()["url"]
        code = parse_qs(urlsplit(link).query)["start"][0]
        private = {"message": {"chat": {"id": 42, "type": "private"}, "text": f"/start {code}"}}
        group = {"message": {**private["message"], "chat": {"id": -1, "type": "group"}}}
        assert client.post(f"{path}/webhook", json=private).status_code == 403
        assert client.post(f"{path}/webhook", headers=auth, json=group).status_code == 200
        assert not client.get(path).json()["connected"]
        assert client.post(f"{path}/webhook", headers=auth, json=private).status_code == 200
        assert client.get(path).json()["connected"]
        with Session(app.state.engine) as db, db.begin():
            enqueue_notice(db, owner, agent_id, "market1", "Market update ready.", market=True)
            enqueue_notice(db, owner, agent_id, "market2", "Second market update.", market=True)
        deliveries = []

        def send(token, chat_id, text):
            assert token == "fixture-token" and chat_id == "42"
            assert text == ('<b>Test research</b>\n\nMarket update ready.\n\n'
                            f'<a href="http://127.0.0.1:5173/app?agent={agent_id}">Open in Lookout</a>')
            deliveries.append(text)
            return "sent"

        assert deliver_notice(app.state.engine, settings, send)
        assert not deliver_notice(app.state.engine, settings, send)
        assert len(deliveries) == 1
        assert client.post(f"{path}/test").status_code == 202
        assert client.post(f"{path}/test").status_code == 202
        test_deliveries = []

        def send_test(token, chat_id, text):
            assert (token, chat_id) == ("fixture-token", "42")
            test_deliveries.append(text)
            return "sent"

        assert deliver_notice(app.state.engine, settings, send_test)
        assert not deliver_notice(app.state.engine, settings, send_test)
        assert test_deliveries == [
            '<b>Telegram connection confirmed</b>\n\nLookout is connected. Your agent alerts will arrive in this chat.'
            f'\n\n<a href="http://127.0.0.1:5173/app?agent={agent_id}">Open in Lookout</a>'
        ]
        client.post(f"{path}/disconnect")
        client.post(f"{path}/webhook", headers=auth, json=private)
        assert not client.get(path).json()["connected"]


def test_telegram_send_message_uses_html_without_previews(monkeypatch):
    class Telegram:
        def open(self, request, timeout):
            assert timeout == 8
            assert json.loads(request.data) == {
                "chat_id": "42",
                "text": '<b>Research &amp; risk</b>',
                "parse_mode": "HTML",
                "link_preview_options": {"is_disabled": True},
            }
            return BytesIO(b'{"ok":true}')

    monkeypatch.setattr("lookout.telegram.build_opener", Telegram)
    assert send_message("fixture-token", "42", "<b>Research &amp; risk</b>") == "sent"


def test_personal_telegram_bots_isolate_chat_links_and_delivery(tmp_path, monkeypatch):
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    transport_key = tmp_path / "transport.pem"
    transport_key.write_bytes(private_key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                        serialization.NoEncryption()))
    settings = Settings(database_url=f"sqlite:///{tmp_path / 'personal-bots.sqlite3'}",
                        public_api_origin="https://api.example.com", lookout_secrets_key=Fernet.generate_key().decode(),
                        lookout_telegram_encryption_key=Fernet.generate_key().decode(),
                        lookout_secrets_transport_key_file=str(transport_key),
                        lookout_telegram_bot_username="SharedFixtureBot", lookout_telegram_webhook_secret="shared-secret")
    app = create_app(settings)
    owner = "first-owner"
    app.dependency_overrides[require_user] = lambda: owner
    path = "/v1/notifications/telegram"
    tokens = ["123:" + "a" * 35, "456:" + "b" * 35]
    hooks = {}

    def telegram(token, method, details=None):
        bot_id = token.partition(":")[0]
        if method == "getMe":
            return {"is_bot": True, "id": int(bot_id), "username": f"Test{bot_id}Bot"}
        if method == "getWebhookInfo":
            return {"url": ""}
        assert method == "setWebhook"
        hooks[token] = (urlsplit(details["url"]).path, {"X-Telegram-Bot-Api-Secret-Token": details["secret_token"]})
        return True

    monkeypatch.setattr("lookout.telegram.bot_request", telegram)

    def seal(token):
        name = "TelegramPersonalBotToken"
        key, nonce = AESGCM.generate_key(bit_length=256), urandom(12)
        wrapped = private_key.public_key().encrypt(key, padding.OAEP(mgf=padding.MGF1(hashes.SHA256()),
                                                                    algorithm=hashes.SHA256(), label=None))
        fields = {"wrapped_key": wrapped, "nonce": nonce, "ciphertext": AESGCM(key).encrypt(nonce, token.encode(), name.encode())}
        return {"name": name, **{field: b64encode(value).decode() for field, value in fields.items()}}

    agents, links = [], []
    with TestClient(app) as client:
        for index, token in enumerate(tokens):
            owner = f"user-{index}"
            agent = client.post("/v1/agents", json={"name": f"Market scout {index}"}).json()["id"]
            assert client.post(f"{path}/configure", json={"token": token}).status_code == 422
            if index == 1:
                assert client.post(f"{path}/configure", json=seal(tokens[0])).status_code == 409
            assert client.post(f"{path}/configure", json=seal(token)).status_code == 201
            status = client.get(path).json()
            assert status["personal"] and status["can_configure"] and not status["connected"]
            with Session(app.state.engine) as db:
                bot = db.get(PersonalTelegramBot, owner)
                assert token not in bot.encrypted_token
            link = client.post(f"{path}/link").json()["url"]
            assert urlsplit(link).path == f"/{status['username']}"
            code = parse_qs(urlsplit(link).query)["start"][0]
            links.append({"message": {"chat": {"id": 42 + index, "type": "private"}, "text": f"/start {code}"}})
            agents.append(agent)
        wrong_path, wrong_headers = hooks[tokens[0]]
        assert client.post(wrong_path, headers=wrong_headers, json=links[1]).status_code == 200
        assert client.post(f"{path}/webhook", headers={"X-Telegram-Bot-Api-Secret-Token": "shared-secret"}, json=links[1]).status_code == 200
        assert not client.get(path).json()["connected"]
        for index, (token, link) in enumerate(zip(tokens, links, strict=True)):
            owner = f"user-{index}"
            hook_path, headers = hooks[token]
            assert client.post(hook_path, json=link).status_code == 403
            assert client.post(hook_path, headers=headers, json=link).status_code == 200
            assert client.get(path).json()["connected"]
            with Session(app.state.engine) as db, db.begin():
                enqueue_notice(db, owner, agents[index], f"notice-{index}", f"Update {index}")

        received = []

        def send(token, chat_id, text):
            received.append((token, chat_id, text))
            return "sent"

        with Session(app.state.engine) as db, db.begin():
            bot = db.get(PersonalTelegramBot, "user-0")
            legacy = Fernet(settings.lookout_secrets_key.get_secret_value().encode())
            bot.encrypted_token = legacy.encrypt(tokens[0].encode()).decode()
        migrate_personal_bot_tokens(app.state.engine, settings)
        migrate_personal_bot_tokens(app.state.engine, settings)
        worker_settings = settings.model_copy(update={"lookout_secrets_key": type(settings.lookout_secrets_key)("")})
        assert deliver_notice(app.state.engine, worker_settings, send)
        assert deliver_notice(app.state.engine, worker_settings, send)
        assert not deliver_notice(app.state.engine, worker_settings, send)
        assert received == [
            (token, str(42 + i), f'<b>Market scout {i}</b>\n\nUpdate {i}\n\n'
             f'<a href="{settings.frontend_origin}/app?agent={agents[i]}">Open in Lookout</a>')
            for i, token in enumerate(tokens)
        ]


def test_user_created_agent_notifies_after_a_scheduled_result(tmp_path):
    settings = Settings(database_url=f"sqlite:///{tmp_path / 'proactive.sqlite3'}", lookout_managed_models=True,
                        lookout_telegram_bot_token="fixture-token")
    app = create_app(settings)
    owner = "test-owner"
    app.dependency_overrides[require_user] = lambda: owner
    engine = app.state.engine
    with TestClient(app) as client:
        agent_id = client.post("/v1/agents", json={"name": "Market <Lookout> & Risk"}).json()["id"]
        with Session(engine) as db, db.begin():
            db.add(TelegramConnection(owner=owner, chat_id="42"))
        client.post(f"/v1/agents/{agent_id}/conversation", headers={"Idempotency-Key": "start-watch"},
                    json={"instruction": "Watch HBAR."}).raise_for_status()

        def check(job):
            assert job.market_role is None
            assert job.notification_channels == ("telegram",)
            manual = job.pending_messages == ["Could you send me the finding on Telegram?"]
            finding = 'Hold until the spread is <2% & check <a href="https://example.test">liquidity</a>.' if manual else (
                None if job.pending_messages else "HBAR liquidity fell 12%. I’m holding until the spread narrows."
            )
            return RuntimeDecision(
                session_id="fresh-market-session",
                update=ProgressUpdate(kind="result", text="I checked the market."),
                telegram_summary=finding,
                memory_summary="Consider HBAR only when the spread narrows." if manual else None,
                next_check_at=now() + timedelta(minutes=5),
            )

        sent = []

        def send(_token, chat_id, text):
            sent.append((chat_id, text))
            return "sent"

        assert run_due_agent(engine, check, settings=settings)
        assert not deliver_notice(engine, settings, send)
        with Session(engine) as db, db.begin():
            db.get(AgentRuntimeState, agent_id).next_check_at = now() - timedelta(seconds=1)
        assert run_due_agent(engine, check, settings=settings)
        assert deliver_notice(engine, settings, send)
        link = f"{settings.frontend_origin}/app?agent={agent_id}"
        assert sent == [("42", '<b>Market &lt;Lookout&gt; &amp; Risk</b>\n\nHBAR liquidity fell 12%. I’m holding until the spread narrows.'
                         f'\n\n<a href="{link}">Open in Lookout</a>')]
        client.post("/v1/agents/" + agent_id + "/conversation", headers={"Idempotency-Key": "telegram-once"},
                    json={"instruction": "Could you send me the finding on Telegram?"}).raise_for_status()
        assert run_due_agent(engine, check, settings=settings)
        assert deliver_notice(engine, settings, send)
        assert sent[-1] == ("42", '<b>Market &lt;Lookout&gt; &amp; Risk</b>\n\nHold until the spread is &lt;2% &amp; check '
                            '&lt;a href="https://example.test"&gt;liquidity&lt;/a&gt;.'
                            f'\n\n<a href="{link}">Open in Lookout</a>')
        assert not deliver_notice(engine, settings, send)
        with Session(engine) as db:
            assert db.get(AgentRuntimeState, agent_id).memory_summary == "Consider HBAR only when the spread narrows."


def test_only_owner_can_approve_bound_deposit_and_it_runs_once(tmp_path):
    manifest = tmp_path / "vault.json"
    account, signer = "0x" + "12" * 20, "0x" + "23" * 20
    vault = "0x" + "34" * 20
    details = {"verified": True, "chainId": 296, "account": account, "signer": signer, "vault": vault}
    manifest.write_text(json.dumps(details))
    settings = Settings(database_url=f"sqlite:///{tmp_path / 'execution.sqlite3'}",
                        lookout_hedera_vault_manifest=str(manifest),
                        lookout_hedera_broadcaster_key="fixture-broadcaster",
                        lookout_hedera_delegated_key="fixture-agent",
                        lookout_telegram_bot_token="fixture-token")
    app = create_app(settings)
    owner = "first-owner"
    app.dependency_overrides[require_user] = lambda: owner
    with TestClient(app) as client:
        agent = client.post("/v1/agents", json={"name": "Strategy Lead"}).json()["id"]
        with Session(app.state.engine) as db, db.begin():
            db.add(AgentAccount(agent_id=agent, chain_id=296, address=account, signer_address=signer))
            db.add(TelegramConnection(owner=owner, chat_id="42"))
            db.flush()
            record_proposal(db, settings, owner, agent, "tracked-trade", ProposalDecision(
                action="swap", amount_tinybar=1_000_000, title="Consider a swap", rationale="Research only.",
            ))
            record_proposal(db, settings, owner, agent, "tracked-deposit", ProposalDecision(
                action="bloxchain_deposit", amount_tinybar=1_000_000, title="Test deposit", rationale="Verify the governed vault.",
            ))
        base = f"/v1/agents/{agent}"
        path = f"{base}/hedera-proposals"
        assert client.post(f"{path}/tracked-trade/approve").status_code == 409
        owner = "other-owner"
        assert client.post(f"{path}/tracked-deposit/approve").status_code == 404
        owner = "first-owner"
        assert not process_proposal(app.state.engine, settings)
        manifest.write_text(json.dumps({**details, "vault": "0x" + "99" * 20}))
        assert client.post(f"{path}/tracked-deposit/approve").status_code == 409
        manifest.write_text(json.dumps(details))
        for _ in range(2):
            assert client.post(f"{path}/tracked-deposit/approve").json()["status"] == "queued"
        tx = "0x" + "45" * 32
        broadcasts = []

        def execute(_settings, proposal, binding, journal):
            assert proposal.id == "tracked-deposit" and binding.address == account
            assert journal.is_dir()
            broadcasts.append(tx)
            return tx

        assert process_proposal(app.state.engine, settings, execute, evidence_root=tmp_path / "journal")
        assert not process_proposal(app.state.engine, settings, execute, evidence_root=tmp_path / "journal")
        assert broadcasts == [tx]
        proposal = client.post(f"{path}/tracked-deposit/approve").json()
        assert (proposal["status"], proposal["tx_hash"]) == ("confirmed", tx)
        assert any(tx in item["text"] for item in client.get(f"{base}/updates").json())
        notices = []

        def send(token, chat_id, text):
            assert (token, chat_id) == ("fixture-token", "42")
            notices.append(text)
            return "sent"

        assert deliver_notice(app.state.engine, settings, send)
        assert deliver_notice(app.state.engine, settings, send)
        assert not deliver_notice(app.state.engine, settings, send)
        assert notices[0].startswith("<b>Approval requested</b>")
        assert "ready for your approval" in notices[0]
        assert notices[0].endswith(f'/app?agent={agent}">Review in Lookout</a>')
        assert notices[1].startswith("<b>Transaction update</b>")
        assert f"https://hashscan.io/testnet/transaction/{tx}" in notices[1]
        assert notices[1].endswith(f'/app?agent={agent}">Open in Lookout</a>')

        with Session(app.state.engine) as db, db.begin():
            item = db.get(HederaProposal, "tracked-deposit")
            item.status, item.started_at = "review", now() - timedelta(minutes=2)
        disabled = Settings(database_url=settings.database_url)

        def reconcile(_settings, recovered_hash, binding):
            assert recovered_hash == tx and binding == ExecutionTarget(account, signer, vault)
            return "confirmed"

        assert process_proposal(app.state.engine, disabled, execute, reconcile=reconcile)
        assert broadcasts == [tx]
        assert client.post(f"{path}/tracked-deposit/approve").json()["status"] == "confirmed"

        with Session(app.state.engine) as db, db.begin():
            item = db.get(HederaProposal, "tracked-deposit")
            item.status, item.tx_hash, item.started_at = "queued", None, None
            item.expires_at = now() - timedelta(seconds=1)
        assert process_proposal(app.state.engine, disabled, execute)
        assert broadcasts == [tx]
        updates = client.get(f"{base}/updates").json()
        assert any(item["hedera_proposal"]["status"] == "unavailable"
                   for item in updates if item.get("hedera_proposal"))


def test_receipt_recovery_checks_delegated_signer_vault_and_amount():
    account, signer, vault = ("0x" + pair * 20 for pair in ("12", "23", "34"))
    target = ExecutionTarget(account, signer, vault)
    hash_ = "0x" + "45" * 32
    receipt = {"transactionHash": hash_, "to": account, "blockHash": "0x123", "status": "0x1", "logs": [
        {"address": account, "topics": [TRANSACTION_EVENT, "0x0", "0x0", "0x" + "00" * 12 + signer[2:]],
         "data": "0x" + encode(["uint8", "address", "bytes32", "bytes32"],
                               [5, vault, DEPOSIT_OPERATION, bytes(32)]).hex()},
        {"address": vault, "topics": [DEPOSIT_EVENT, "0x" + "00" * 12 + account[2:]],
         "data": "0x" + encode(["uint256", "uint256"], [1_000_000, 1_000_000]).hex()},
    ]}
    assert receipt_outcome(receipt, hash_, target) == "confirmed"
    assert receipt_outcome({**receipt, "logs": receipt["logs"][:1]}, hash_, target) == "review"
    assert receipt_outcome(receipt, hash_, ExecutionTarget(account, vault, vault)) == "review"
    assert receipt_outcome({**receipt, "status": "0x0"}, hash_, target) == "reverted"
