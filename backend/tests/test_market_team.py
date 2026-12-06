from fastapi.testclient import TestClient

from lookout.agent_calls import run_due_invocation
from lookout.agent_runtime import RuntimeDecision, run_due_agent
from lookout.api import create_app
from lookout.auth import require_user
from lookout.config import Settings
from lookout.market_team import team_ids


def test_market_team_is_idempotent_and_lead_can_call_its_specialists(tmp_path):
    app = create_app(Settings(database_url=f"sqlite:///{tmp_path / 'market.sqlite3'}"))
    owner = "team-owner"
    app.dependency_overrides[require_user] = lambda: owner
    ids = team_ids(owner)

    with TestClient(app) as client:
        for _ in range(2):
            assert client.post("/v1/market-team").json() == {"lead_id": ids["lead"], "agent_ids": list(ids.values())}
        assert {item["id"] for item in client.get("/v1/agents").json()} == set(ids.values())
        assert len(client.get(f"/v1/agents/{ids['lead']}/memory").json()) == 1

        def decide(job):
            if job.market_role == "lead":
                assert len(job.specialist_reports) == 3
                assert {item["id"] for item in job.team_agents} == set(ids.values()) - {ids["lead"]}
                return RuntimeDecision(session_id=job.agent_id, agent_call={
                    "target": ids["quotes"], "question": "What was the latest quote?",
                })
            return RuntimeDecision(session_id=job.agent_id, update={"kind": "result", "text": "Research ready."})

        for _ in ids:
            assert run_due_agent(app.state.engine, decide)
        assert run_due_invocation(app.state.engine, decide)
        result = client.get(f"/v1/agents/{ids['lead']}/updates").json()
        assert any("Free within your workspace" in item["text"] for item in result)
        assert result[-1]["kind"] == "agent_reply"
        owner = "different-owner"
        assert client.get(f"/v1/agents/{ids['lead']}/updates").status_code == 404
