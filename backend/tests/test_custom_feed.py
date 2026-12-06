import socket
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest
from sqlalchemy.orm import Session

from lookout.api import create_app
from lookout.agent_discovery import external_profile
from lookout.auth import require_user
from lookout.config import Settings
from lookout.custom_feed import public_ips, public_url, rss_preview
from lookout.store import AgentPublicFeed


def test_feed_target_is_public_and_owned(tmp_path, monkeypatch):
    app = create_app(Settings(database_url=f"sqlite:///{tmp_path / 'feeds.sqlite'}"))
    owner = "reader"
    app.dependency_overrides[require_user] = lambda: owner
    with TestClient(app) as client:
        agent = client.post("/v1/agents", json={"name": "Feed watch"}).json()["id"]
        path = f"/v1/agents/{agent}/conversation"
        def send(text, key):
            return client.post(path, headers={"Idempotency-Key": key}, json={"instruction": text})

        assert send("Watch public RSS feed http://feeds.example/story.xml", "invalid").status_code == 422
        assert send("Watch public JSON feed https://feeds.example/data?key=sensitive", "auth").status_code == 422
        assert send("Watch public RSS feed https://feeds.example/story.xml", "start").status_code == 201
        owner = "other"
        assert send("Stop watching feed", "unauthorized").status_code == 404
        with Session(app.state.engine) as db:
            assert db.get(AgentPublicFeed, agent).url == "https://feeds.example/story.xml"
        owner = "reader"
        assert send("Stop watching feed", "stop").status_code == 201
        with Session(app.state.engine) as db:
            assert db.get(AgentPublicFeed, agent) is None

    assert public_url("https://feeds.example:443/feed.xml") == "https://feeds.example/feed.xml"
    # Reject the entire DNS result if it includes an address that cannot be contacted safely.
    monkeypatch.setattr(socket, "getaddrinfo", lambda *_args, **_kwargs: [
        (socket.AF_INET, socket.SOCK_STREAM, 0, "", ("1.1.1.1", 443)),
        (socket.AF_INET, socket.SOCK_STREAM, 0, "", ("192.168.0.1", 443)),
    ])
    with pytest.raises(ValueError, match="exclusively"):
        public_ips("feeds.example")
    assert rss_preview(b"<rss><channel><item><title>Release</title></item></channel></rss>") == [
        {"title": "Release", "source": ""},
    ]


def test_external_agent_reads_only_exact_registered_names(monkeypatch):
    records = {
        "agent-context": "Public research",
        "agent-endpoint[a2a]": "https://agent.example/rpc",
        "agent-endpoint[mcp]": "https://agent.example/mcp",
    }
    chain = SimpleNamespace(owner=lambda name: "0x" + "aa" * 20,
                            text_record=lambda name, key: records[key])
    monkeypatch.setattr("lookout.agent_discovery.fetch_public_document",
                        lambda url, accept: b'{"name":"Researcher","skills":[]}')
    assert external_profile(chain, "find a research agent") is None
    assert external_profile(chain, "internal.account.lookout.eth") is None
    assert external_profile(chain, "research.example.eth") == {
        "id": "research.example.eth", "name": "research.example.eth", "title": "Researcher",
        "context": "Public research", "a2a": "https://agent.example/.well-known/agent-card.json",
        "mcp": "https://agent.example/mcp",
    }
