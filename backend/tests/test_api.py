from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from lookout.api import activity_snapshot, create_app
from lookout.config import Settings
from lookout.store import AgentUpdate
from lookout.testnet_account import VerifiedDeployment, attach_account
from lookout.worker import run_one


def test_private_agent_and_idempotent_sandbox_run(tmp_path):
    key = ec.generate_private_key(ec.SECP256R1())
    app = create_app(Settings(privy_app_id="lookout-test", database_url=f"sqlite:///{tmp_path / 'test.sqlite3'}"))
    app.state.privy_keys = SimpleNamespace(
        get_signing_key_from_jwt=lambda _: SimpleNamespace(key=key.public_key())
    )

    def auth(owner, audience="lookout-test"):
        now = datetime.now(timezone.utc)
        return {"Authorization": "Bearer " + jwt.encode({
            "sub": f"did:privy:{owner}", "iss": "privy.io", "aud": audience,
            "iat": now, "exp": now + timedelta(minutes=5),
        }, key, algorithm="ES256")}

    user = auth("first")
    outsider = auth("second")
    with TestClient(app) as client:
        assert client.get("/healthz").json() == {"status": "ok"}
        assert client.get("/v1/me").status_code == 401
        assert client.get("/v1/me", headers=auth("first", "wrong-app")).status_code == 401
        assert client.get("/v1/me", headers=user).json() == {"id": "did:privy:first"}
        response = client.post("/v1/agents", headers=user, json={"name": "Watch", "threshold_bps": 400})
        assert response.status_code == 201
        agent_id = response.json()["id"]
        assert client.get("/v1/agents", headers=outsider).json() == []
        assert client.get(f"/v1/agents/{agent_id}/activity", headers=outsider).status_code == 404
        rename = f"/v1/agents/{agent_id}/name"
        assert client.post(rename, headers=outsider, json={"name": "Changed"}).status_code == 404
        assert client.post(rename, headers=user, json={"name": "Updated watch"}).json() == {
            "id": agent_id, "name": "Updated watch", "threshold_bps": 400, "appearance": None,
        }
        path = f"/v1/agents/{agent_id}/runs"
        observation = {"rate_bps": 450, "source": "https://example.com/market"}
        assert client.post(path, headers={**outsider, "Idempotency-Key": "event-1"}, json=observation).status_code == 404
        headers = {**user, "Idempotency-Key": "event-1"}
        queued = client.post(path, headers=headers, json=observation)
        assert queued.status_code == 202
        run_id = queued.json()["id"]
        duplicate = client.post(path, headers=headers, json=observation)
        assert duplicate.status_code == 200
        assert duplicate.json()["id"] == run_id
        assert client.post(path, headers=headers, json={**observation, "rate_bps": 500}).status_code == 409
        assert client.get(f"/v1/runs/{run_id}", headers=outsider).status_code == 404
        appearance = {"shape": "research", "color": "lavender"}
        new_bot = {"name": "Research", "threshold_bps": 500, "appearance": appearance}
        create_headers = {**user, "Idempotency-Key": "new-bot"}
        created = client.post("/v1/agents", headers=create_headers, json=new_bot)
        assert created.status_code == 201
        second_agent = created.json()
        assert second_agent["appearance"] == appearance
        assert client.post("/v1/agents", headers=create_headers, json=new_bot).json() == second_agent
        assert client.get("/v1/agents", headers=user).json()[-1]["appearance"] == appearance
        new_bot_updates = client.get(f"/v1/agents/{second_agent['id']}/updates", headers=user).json()
        assert len(new_bot_updates) == 1
        assert new_bot_updates[0]["kind"] == "welcome"
        assert new_bot_updates[0]["text"].startswith("I’m your Lookout agent.")
        assert "check back when it makes sense" in new_bot_updates[0]["text"]
        assert client.get(f"/v1/agents/{second_agent['id']}/conversation", headers=user).json() == []
        assert client.get(f"/v1/agents/{second_agent['id']}/memory", headers=user).json() == {"notes": None}
        terms = {
            "action": "supply_hbar", "approval": "delegated", "max_per_action_tinybar": 100,
            "budget_tinybar": 1000, "expires_at": (datetime.now(timezone.utc) + timedelta(days=1)).isoformat(),
        }
        draft_path = f"/v1/agents/{agent_id}/policy-drafts"
        assert client.post(draft_path, headers=outsider, json=terms).status_code == 404
        assert client.post(draft_path, headers=user, json={**terms, "budget_tinybar": 99}).status_code == 422
        assert client.post(draft_path, headers=user, json=terms).status_code == 201
        execution = client.get(f"/v1/agents/{agent_id}/execution", headers=user).json()
        assert execution["account"] is None
        assert execution["latest_draft"]["status"] == "draft"
        assert client.get(f"/v1/agents/{second_agent['id']}/execution", headers=user).json()["latest_draft"] is None
        deployment = VerifiedDeployment(account="0x" + "a" * 40, signer="0x" + "b" * 40)
        with Session(app.state.engine) as db, db.begin():
            with pytest.raises(ValueError, match="No agent"):
                attach_account(db, agent_id, "did:privy:second", deployment)
            assigned = attach_account(db, agent_id, "did:privy:first", deployment)
            assert attach_account(db, agent_id, "did:privy:first", deployment) is assigned
            with pytest.raises(ValueError, match="already assigned"):
                attach_account(db, second_agent["id"], "did:privy:first", deployment)
        assert client.get(f"/v1/agents/{agent_id}/execution", headers=user).json()["account"] == {
            "chain_id": 296, "address": deployment.account, "signer_address": deployment.signer,
        }
        assert client.get(f"/v1/agents/{second_agent['id']}/execution", headers=user).json()["account"] is None
        second_run = client.post(f"/v1/agents/{second_agent['id']}/runs", headers=headers, json=observation).json()
        control = f"/v1/agents/{agent_id}/controls"
        assert client.post(f"{control}/pause", headers=outsider).status_code == 404
        assert client.post(f"{control}/pause", headers=user).json()["paused"]
        assert client.post(path, headers={**user, "Idempotency-Key": "while-paused"}, json=observation).status_code == 409
        assert run_one(app.state.engine, lambda _lease, payload: {"kind": "no_match", **payload})
        assert not run_one(app.state.engine, lambda _lease, payload: payload)
        archived = client.post(f"{control}/archive", headers=user).json()
        assert archived["archived"] and archived["spending_suspended"]
        assert client.post(f"{control}/resume", headers=user).status_code == 409
        restored = client.post(f"{control}/restore", headers=user).json()
        assert restored["paused"] and not restored["archived"]
        assert not client.post(f"{control}/resume", headers=user).json()["paused"]
        assert not client.post(f"{control}/resume_spending", headers=user).json()["spending_suspended"]

        def run_watch(_lease, payload):
            assert not run_one(app.state.engine, lambda _lease, data: data)
            assert client.get(f"/v1/runs/{second_run['id']}", headers=user).json()["status"] == "succeeded"
            return {"kind": "opportunity", **payload}

        assert run_one(app.state.engine, run_watch)
        assert not run_one(app.state.engine, lambda _lease, payload: payload)
        finished = client.get(f"/v1/runs/{run_id}", headers=user).json()
        history = client.get(path, headers=user)
        assert history.json()[0]["observation"] == observation
        assert history.json()[0]["id"] == run_id
        assert client.get(path, headers=outsider).status_code == 404
        assert finished["status"] == "succeeded"
        assert finished["result"]["threshold_bps"] == 400
        with Session(app.state.engine) as db, db.begin():
            db.add(AgentUpdate(agent_id=agent_id, kind="result", text="Private result"))
        notices = client.get("/v1/notifications/browser", headers=user).json()
        assert [(notice["agentId"], notice["kind"]) for notice in notices] == [(agent_id, "result")]
        assert "text" not in notices[0]
        assert client.get("/v1/notifications/browser", headers=outsider).json() == []
        disposable = client.post("/v1/agents", headers=user, json={"name": "Disposable"}).json()["id"]
        disposable_path = f"/v1/agents/{disposable}"
        assert client.post(f"{disposable_path}/delete", headers=user).status_code == 409
        assert client.post(f"{disposable_path}/controls/archive", headers=user).status_code == 200
        assert client.post(f"{disposable_path}/delete", headers=outsider).status_code == 404
        assert client.post(f"{disposable_path}/delete", headers=user).json() == {"deleted": True}
        assert client.get(f"{disposable_path}/memory", headers=user).status_code == 404
        assert disposable not in {agent["id"] for agent in client.get("/v1/agents", headers=user).json()}
        assert client.post(f"{control}/archive", headers=user).status_code == 200
        assert client.post(f"/v1/agents/{agent_id}/delete", headers=user).status_code == 409


def test_name_only_creation_and_agent_memory_are_durable(tmp_path):
    key = ec.generate_private_key(ec.SECP256R1())
    settings = Settings(
        privy_app_id="lookout-test", database_url=f"sqlite:///{tmp_path / 'memory.sqlite3'}",
        opencode_runtime_url="https://runtime.invalid/jobs", opencode_runtime_token="local-fixture-token",
    )

    def app_for_test():
        app = create_app(settings)
        app.state.privy_keys = SimpleNamespace(
            get_signing_key_from_jwt=lambda _: SimpleNamespace(key=key.public_key())
        )
        return app

    def auth(owner):
        now = datetime.now(timezone.utc)
        token = jwt.encode({
            "sub": f"did:privy:{owner}", "iss": "privy.io", "aud": "lookout-test",
            "iat": now, "exp": now + timedelta(minutes=5),
        }, key, algorithm="ES256")
        return {"Authorization": f"Bearer {token}"}

    user = auth("owner")
    with TestClient(app_for_test()) as client:
        agent = client.post("/v1/agents", headers=user, json={"name": "Research"}).json()
        second = client.post("/v1/agents", headers=user, json={"name": "Treasury"}).json()
        assert agent["threshold_bps"] is None
        first_path, second_path = (f"/v1/agents/{item['id']}" for item in (agent, second))
        headers = {**user, "Idempotency-Key": "instruction-1"}
        path = f"{first_path}/conversation"
        instruction = {"instruction": "Watch Hedera protocol updates and summarize material changes."}
        saved = client.post(path, headers=headers, json=instruction)
        assert saved.status_code == 201
        turn_id = saved.json()["id"]
        assert client.get(f"{first_path}/watch-status", headers=user).json()["next_check_at"]
        assert client.get(f"{second_path}/watch-status", headers=user).json()["next_check_at"] is None
        assert client.post(path, headers=headers, json=instruction).json()["id"] == turn_id
        assert client.post(path, headers=headers, json={"instruction": "Different work"}).status_code == 409
        assert client.get(f"{second_path}/memory", headers=user).json() == {"notes": None}
        assert client.get(path, headers=auth("outsider")).status_code == 404
        assert client.post(f"{second_path}/memory/{turn_id}/forget", headers=user).status_code == 404

    with TestClient(app_for_test()) as client:
        assert client.get(path, headers=user).json()[0]["instruction"] == instruction["instruction"]
        assert client.get(f"{first_path}/memory", headers=user).json() == {"notes": None}
        assert client.post(f"{first_path}/memory/{turn_id}/forget", headers=user).status_code == 200
        assert client.get(f"{first_path}/memory", headers=user).json() == {"notes": None}
        assert client.get(path, headers=user).json()[0]["archived"] is True


def test_chat_greets_without_saving_a_responsibility(tmp_path):
    from lookout.agent_runtime import RuntimeDecision, run_due_agent
    from lookout.auth import require_user
    from lookout.store import AgentTurn

    app = create_app(Settings(
        database_url=f"sqlite:///{tmp_path / 'greetings.sqlite3'}",
        lookout_managed_models=True,
    ))
    app.dependency_overrides[require_user] = lambda: "test-owner"
    with TestClient(app) as client:
        agent = client.post("/v1/agents", json={"name": "Scout"}).json()
        base = f"/v1/agents/{agent['id']}"
        greeting = client.post(f"{base}/conversation", json={"instruction": "Hi!"},
                               headers={"Idempotency-Key": "greeting"})
        assert greeting.status_code == 201
        assert greeting.json()["acknowledgement"] == ""
        assert client.get(f"{base}/memory").json() == {"notes": None}
        assert client.get(f"{base}/watch-status").json()["next_check_at"]

        # An existing greeting saved by an older app release is translated on read.
        with Session(app.state.engine) as db, db.begin():
            db.get(AgentTurn, greeting.json()["id"]).acknowledgement = "Hi! What would you like me to look into?"
        assert client.get(f"{base}/conversation").json()[0]["acknowledgement"] == "Hi! What would you like me to take care of?"
        assert client.get(f"{base}/memory").json() == {"notes": None}

        request = "Watch HBAR liquidity and tell me when it moves."
        queued = client.post(f"{base}/conversation", json={"instruction": request},
                             headers={"Idempotency-Key": "watch"})
        assert queued.json()["acknowledgement"] == ""
        assert client.get(f"{base}/watch-status").json()["next_check_at"]

        def reply(job):
            assert job.instructions == []
            assert job.pending_messages == ["Hi!", request]
            job.report("tool_call", {"id": "tool-1", "tool": "lookout_store_memory", "status": "running", "text": "Save to memory"})
            job.report("draft", "What liquidity")
            active = json.loads(activity_snapshot(app.state.engine, agent["id"]))[-1]
            assert active["status"] == "running" and active["draft"] == "What liquidity"
            assert active["entries"][0]["status"] == "running"
            job.report("tool_call", {"id": "tool-1", "tool": "lookout_store_memory", "status": "completed", "text": "Save to memory"})
            return RuntimeDecision.model_validate({
                "session_id": "scout",
                "update": {"kind": "progress", "text": "What liquidity change matters to you?"},
            })

        assert run_due_agent(app.state.engine, reply)
        completed = json.loads(activity_snapshot(app.state.engine, agent["id"]))[-1]
        assert completed["status"] == "completed" and completed["draft"] == ""
        assert [(entry["kind"], entry["status"]) for entry in completed["entries"]] == [("tool_call", "completed")]
        assert client.get(f"{base}/updates").json()[-1]["text"] == "What liquidity change matters to you?"


def test_runtime_chooses_next_wake_without_sharing_agent_memory(tmp_path):
    from sqlalchemy.orm import Session

    from lookout.agent_runtime import RuntimeDecision, run_due_agent, wake_agent
    from lookout.store import Agent, AgentRuntimeState, AgentTurn, Base, Sandbox, make_engine, now

    engine = make_engine(f"sqlite:///{tmp_path / 'runtime.sqlite3'}")
    Base.metadata.create_all(engine)
    with Session(engine) as db, db.begin():
        db.add(Sandbox(owner="owner"))
        first = Agent(owner="owner", name="Research", threshold_bps=0)
        second = Agent(owner="owner", name="Treasury", threshold_bps=0)
        db.add_all([first, second])
        db.flush()
        first_id, second_id = first.id, second.id
        db.add_all([
            AgentTurn(agent_id=first_id, request_key="one", instruction="Watch Hedera updates", acknowledgement="Saved"),
            AgentTurn(agent_id=second_id, request_key="two", instruction="Track reserves", acknowledgement="Saved"),
        ])
        wake_agent(db, first_id)

    def do_research(job):
        assert job.agent_id == first_id
        assert job.pending_messages == ["Watch Hedera updates"]
        assert job.instructions == []
        assert job.session_id is None
        assert not run_due_agent(engine, lambda _: RuntimeDecision(session_id="other"))
        return RuntimeDecision(session_id="ses_research", watch_summary="Hedera updates",
                               next_check_at=now() + timedelta(minutes=30))

    assert run_due_agent(engine, do_research)
    with Session(engine) as db, db.begin():
        state = db.get(AgentRuntimeState, first_id)
        assert state.watch_summary == "Hedera updates"
        assert state.session_id == "ses_research"
        assert state.next_check_at.replace(tzinfo=timezone.utc) > now() + timedelta(minutes=25)
        wake_agent(db, second_id)

    def do_treasury(job):
        assert job.pending_messages == ["Track reserves"]
        assert job.instructions == []
        assert job.session_id is None
        return RuntimeDecision(session_id="ses_research")

    assert run_due_agent(engine, do_treasury)
    assert not run_due_agent(engine, do_treasury)
    with Session(engine) as db:
        assert db.get(AgentRuntimeState, first_id).session_id == "ses_research"
        assert db.get(AgentRuntimeState, second_id).session_id is None
        assert db.get(AgentRuntimeState, second_id).last_error == "Runtime check failed"


def test_runtime_pauses_for_a_question_then_resumes_with_step_scoped_access(tmp_path, monkeypatch):
    from sqlalchemy.orm import Session

    from lookout.agent_runtime import AccessRequest, InformationRequest, ProgressUpdate, RuntimeDecision, run_due_agent
    from lookout.store import AgentRuntimeState, now
    from lookout.worker import attach_market_observations

    settings = Settings()
    monkeypatch.setattr(
        "lookout.worker.market_observation",
        lambda _url, chain_id=296: {"status": "available", "quote": {"chain_id": chain_id}},
    )

    key = ec.generate_private_key(ec.SECP256R1())
    app = create_app(Settings(
        privy_app_id="lookout-test", database_url=f"sqlite:///{tmp_path / 'handoff.sqlite3'}",
        opencode_runtime_url="https://runtime.invalid/jobs", opencode_runtime_token="local-fixture-token",
    ))
    app.state.privy_keys = SimpleNamespace(get_signing_key_from_jwt=lambda _: SimpleNamespace(key=key.public_key()))
    token = jwt.encode({
        "sub": "did:privy:owner", "iss": "privy.io", "aud": "lookout-test",
        "iat": now(), "exp": now() + timedelta(minutes=5),
    }, key, algorithm="ES256")
    user = {"Authorization": f"Bearer {token}"}

    with TestClient(app) as client:
        agent_id = client.post("/v1/agents", headers=user, json={"name": "Research"}).json()["id"]
        other_id = client.post("/v1/agents", headers=user, json={"name": "Other bot"}).json()["id"]
        base = f"/v1/agents/{agent_id}"
        client.post(f"{base}/conversation", headers={**user, "Idempotency-Key": "start"},
                    json={"instruction": "Track Hedera lending."}).raise_for_status()

        assert run_due_agent(app.state.engine, lambda _job: RuntimeDecision(
            session_id="ses_research",
            update=ProgressUpdate(kind="progress", text="I found two lending markets."),
            request=InformationRequest(kind="information", text="Which market matters most?"),
            next_check_at=now() + timedelta(minutes=10),
        ))
        assert not run_due_agent(app.state.engine, lambda _: RuntimeDecision(session_id="unused"))
        feed = client.get(f"{base}/updates", headers=user).json()
        question = next(item for item in feed if item["kind"] == "information")
        assert any(item["kind"] == "progress" for item in feed)
        assert client.post(f"/v1/agents/{other_id}/updates/{question['id']}/respond",
                           headers=user, json={"answer": "HBAR"}).status_code == 404
        response_url = f"{base}/updates/{question['id']}/respond"
        assert client.post(response_url, headers=user, json={"decision": "allow"}).status_code == 422
        assert client.post(response_url, headers=user, json={"answer": "HBAR"}).json()["response"] == "HBAR"
        assert client.post(response_url, headers=user, json={"answer": "HBAR"}).status_code == 200
        assert client.post(response_url, headers=user, json={"answer": "USDC"}).status_code == 409

        def next_step(job):
            assert job.agent_id == agent_id
            assert job.session_id == "ses_research"
            assert job.pending_request is None
            assert [item["response"] for item in job.responses] == ["HBAR"]
            assert attach_market_observations(job, settings).hedera_observation is None
            return RuntimeDecision(session_id="ses_research", request=AccessRequest(
                kind="access", connector="market_data", text="I need to read the market rate.",
            ))

        assert run_due_agent(app.state.engine, next_step)
        access = next(item for item in client.get(f"{base}/updates", headers=user).json() if item["kind"] == "access")
        assert client.post(f"{base}/updates/{access['id']}/respond", headers=user,
                           json={"decision": "allow"}).json()["response"] == "allow"

        def make_result(job):
            assert [item["connector"] for item in job.responses] == ["market_data"]
            assert job.responses[0]["response"] == "allow"
            observed = attach_market_observations(job, settings)
            assert observed.hedera_observation["quote"]["chain_id"] == 296
            assert observed.hedera_mainnet_observation["quote"]["chain_id"] == 295
            return RuntimeDecision(
                session_id="ses_research", next_check_at=now() + timedelta(minutes=5),
                update=ProgressUpdate(kind="result", text="HBAR lending watch is ready."),
            )

        assert run_due_agent(app.state.engine, make_result)
        assert any(item["kind"] == "result" for item in client.get(f"{base}/updates", headers=user).json())
        with Session(app.state.engine) as db, db.begin():
            db.get(AgentRuntimeState, agent_id).next_check_at = now()

        def no_access(job):
            assert not job.responses
            assert attach_market_observations(job, settings).hedera_observation is None

        def later_check(job):
            no_access(job)
            return RuntimeDecision(session_id="ses_research", request=AccessRequest(
                kind="access", connector="market_data", text="May I keep checking the market?",
            ))

        def without_grant(job):
            no_access(job)
            return RuntimeDecision(session_id="ses_research")

        assert run_due_agent(app.state.engine, without_grant)
        watch_instruction = {"instruction": "Watch Hedera testnet wallet 0.0.11717735"}
        assert client.post(f"{base}/conversation", headers={**user, "Idempotency-Key": "wallet-watch"},
                           json=watch_instruction).status_code == 201

        def wallet_check(job):
            assert job.hedera_wallet_watch == ("testnet", "0.0.11717735")
            return RuntimeDecision(session_id="ses_research")

        assert run_due_agent(app.state.engine, wallet_check)
        assert client.get(f"{base}/watch-status", headers=user).json()["next_check_at"]
        assert client.post(f"{base}/conversation", headers={**user, "Idempotency-Key": "stop-wallet-watch"},
                           json={"instruction": "Stop watching wallet"}).status_code == 201

        def wallet_stopped(job):
            assert job.hedera_wallet_watch is None
            return RuntimeDecision(session_id="ses_research")

        assert run_due_agent(app.state.engine, wallet_stopped)
        with Session(app.state.engine) as db, db.begin():
            db.get(AgentRuntimeState, agent_id).next_check_at = now()
        assert run_due_agent(app.state.engine, later_check)
        access = next(item for item in client.get(f"{base}/updates", headers=user).json()
                      if item["kind"] == "access" and item["response"] is None)
        assert client.post(f"{base}/updates/{access['id']}/respond", headers=user,
                           json={"decision": "allow_always"}).json()["response"] == "allow_always"
        assert client.get(f"{base}/connectors", headers=user).json() == ["market_data"]
        assert client.get(f"/v1/agents/{other_id}/connectors", headers=user).json() == []
        assert run_due_agent(app.state.engine, lambda _: RuntimeDecision(session_id="ses_research"))
        with Session(app.state.engine) as db, db.begin():
            db.get(AgentRuntimeState, agent_id).next_check_at = now()

        def ongoing_check(job):
            assert not job.responses
            assert attach_market_observations(job, settings).hedera_observation["quote"]["chain_id"] == 296
            return RuntimeDecision(session_id="ses_research")

        assert run_due_agent(app.state.engine, ongoing_check)
        assert client.post(f"{base}/connectors/market_data/revoke", headers=user).json() == {"revoked": True}
        assert client.get(f"{base}/connectors", headers=user).json() == []
        with Session(app.state.engine) as db, db.begin():
            db.get(AgentRuntimeState, agent_id).next_check_at = now()
        assert run_due_agent(app.state.engine, without_grant)


def test_agent_carries_tasks_conversation_and_learned_answers_across_wakes(tmp_path):
    from lookout.agent_runtime import RuntimeDecision, run_due_agent
    from lookout.auth import require_user

    app = create_app(Settings(database_url=f"sqlite:///{tmp_path / 'context.sqlite3'}", lookout_managed_models=True))
    app.dependency_overrides[require_user] = lambda: "context-owner"
    with TestClient(app) as client:
        agent = client.post("/v1/agents", json={"name": "Scout"}).json()
        base = f"/v1/agents/{agent['id']}"
        task = "Watch HBAR liquidity changes."
        answer = "Use a drop of 20 percent as the threshold."
        memory_question = "What do you remember?"
        responsibility = client.post(f"{base}/conversation", json={"instruction": task},
                                     headers={"Idempotency-Key": "task"}).json()

        def ask_threshold(job):
            assert job.instructions == [] and job.pending_messages == [task]
            return RuntimeDecision.model_validate({
                "session_id": "scout",
                "request": {"kind": "information", "text": "What drop should I flag?"},
                "memory_summary": task,
            })

        assert run_due_agent(app.state.engine, ask_threshold)
        question = client.get(f"{base}/updates").json()[-1]
        response = client.post(f"{base}/updates/{question['id']}/respond", json={"answer": answer})
        assert response.status_code == 200

        def remember_answer(job):
            assert job.memory_summary == task
            assert job.pending_messages == []
            assert job.responses[0]["response"] == answer
            return RuntimeDecision.model_validate({
                "session_id": "scout",
                "update": {"kind": "progress", "text": "I’ll flag a 20 percent drop."},
                "memory_summary": f"{task} {answer}",
            })

        assert run_due_agent(app.state.engine, remember_answer)
        asked = client.post(f"{base}/conversation", json={"instruction": memory_question},
                            headers={"Idempotency-Key": "recall"})
        assert asked.status_code == 201
        assert client.get(f"{base}/memory").json() == {"notes": f"{task} {answer}"}

        def recall(job):
            assert job.instructions == []
            assert job.pending_messages == [memory_question]
            assert job.responses == []
            assert job.remembered_answers == [{"question": question["text"], "answer": answer}]
            assert {"role": "assistant", "text": "I’ll flag a 20 percent drop."} in job.recent_conversation
            assert answer in job.memory_summary
            return RuntimeDecision.model_validate({
                "session_id": "scout",
                "update": {"kind": "progress", "text": f"{task} {answer}"},
                "memory_summary": job.memory_summary,
            })

        assert run_due_agent(app.state.engine, recall)
        assert not run_due_agent(app.state.engine, recall)
        assert answer in client.get(f"{base}/watch-status").json()["memory_summary"]

        forgotten = client.delete(f"{base}/memory")
        assert forgotten.status_code == 200
        assert forgotten.json() == {"notes": None}
        assert client.get(f"{base}/conversation").json()[0]["id"] == responsibility["id"]

        def after_forget(job):
            assert job.instructions == job.pending_messages == []
            assert job.remembered_answers == job.recent_conversation == []
            assert job.memory_summary is None
            return RuntimeDecision.model_validate({
                "session_id": "scout",
                "update": {"kind": "progress", "text": "What should I watch next?"},
            })

        from lookout.agent_runtime import wake_agent
        with Session(app.state.engine) as db, db.begin():
            wake_agent(db, agent["id"])
        assert run_due_agent(app.state.engine, after_forget)
