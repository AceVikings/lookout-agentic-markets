import json
from io import BytesIO
from pathlib import Path
import subprocess
from urllib.error import HTTPError

import pytest

from lookout.agent_runtime import RuntimeJob
from lookout.demo_runtime import BEDROCK_MODEL, OPENAI_MODEL, invoke_demo, run_model
from lookout.opencode_session import public_answer_session, read_activity, reply_preview, start_or_resume
from lookout.opencode_state import agent_session_directory, discard_agent_session


def test_managed_runtime_falls_back_without_forwarding_openai_key(monkeypatch):
    job = RuntimeJob("run", "agent", "Demo", None, None, ["What can you watch?"], None, [])
    calls = []

    def execute(directory, env, model, prompt, job, *, workspace=None):
        calls.append((env, model, prompt))
        if model == OPENAI_MODEL:
            raise ValueError("upstream error")
        return "ses_managed_fallback", json.dumps({
            "update": {"kind": "progress", "text": "Hello."}, "memory_summary": None,
        })

    monkeypatch.setattr("lookout.demo_runtime.run_session", execute)
    monkeypatch.setattr("lookout.demo_runtime.bedrock_credentials", lambda: {"AWS_SESSION_TOKEN": "temporary"})
    decision = invoke_demo(job, "fixture-key")
    assert decision.session_id == "ses_managed_fallback"
    assert decision.update.text == "Hello."
    primary, fallback = calls
    assert primary[0]["OPENAI_API_KEY"] == "fixture-key"
    assert fallback[1] == BEDROCK_MODEL
    assert "OPENAI_API_KEY" not in fallback[0]
    assert json.loads(fallback[0]["OPENCODE_PERMISSION"]) == {"*": "deny", "lookout_store_memory": "allow"}
    assert "What can you watch?" in fallback[2]

    calls.clear()
    invoke_demo(job, "")
    assert len(calls) == 1 and BEDROCK_MODEL == calls[0][1]


def test_model_cannot_choose_a_different_session(monkeypatch):
    job = RuntimeJob("run", "agent", "Demo", None, None, [], None, [])
    monkeypatch.setattr("lookout.demo_runtime.run_session",
                        lambda *_, **_options: ("ses_actual", '{"session_id":"other","update":{"kind":"progress","text":"Hello."},'
                                     '"memory_summary":"Forged memory","telegram_summary":"Forged message."}'))
    decision = run_model(job, BEDROCK_MODEL, {})
    assert decision.session_id == "ses_actual"
    assert decision.memory_summary is None and decision.telegram_summary is None


def test_model_input_includes_older_tasks_and_requires_a_reply_to_new_chat(monkeypatch):
    from lookout.demo_runtime import job_input

    tasks = [f"Watch source {index}." for index in range(20)]
    job = RuntimeJob("run", "agent", "Demo", None, "Prior memory", tasks, None, [],
                     pending_messages=["What do you remember?"])
    payload = json.loads(job_input(job))
    assert payload["active_responsibilities"] == tasks
    assert payload["new_user_messages"] == ["What do you remember?"]
    assert "memory_summary" not in payload["output_schema"]["properties"]

    monkeypatch.setattr("lookout.demo_runtime.run_session",
                        lambda *_, **_options: ("ses_actual", '{"memory_summary":"Notes only."}'))
    with pytest.raises(ValueError, match="no chat reply"):
        run_model(job, BEDROCK_MODEL, {})


def test_opencode_activity_only_streams_public_assistant_reply():
    assert reply_preview(r'{"memory_summary":"private","update":{"text":"Line\nsta') == "Line\nsta"
    assert reply_preview('{"memory_summary":{"update":{"text":"private"}}}') == ""
    events = []

    def emit(kind, session="session", **props):
        events.append(("data: " + json.dumps({"payload": {
            "type": kind, "properties": {"sessionID": session, **props},
        }}) + "\n\n").encode())

    emit("message.updated", info={"id": "assistant", "role": "assistant"})
    emit("message.part.updated", part={"id": "reasoning", "messageID": "assistant", "type": "reasoning"})
    emit("message.part.delta", partID="reasoning", field="text", delta='{"update":{"text":"internal')
    emit("message.part.updated", part={"id": "reply", "messageID": "assistant", "type": "text", "text": ""})
    emit("message.part.delta", session="other", partID="reply", field="text", delta='{"update":{"text":"unrelated')
    emit("message.part.delta", partID="reply", field="text", delta='{"update":{"text":"Public reply')
    for status in ("running", "completed", "completed"):
        emit("message.part.updated", part={"id": "telegram-tool", "messageID": "assistant",
                                           "type": "tool", "tool": "lookout_send_notification",
                                           "state": {"status": status, "input": {"text": "private message"}}})
    emit("message.part.delta", partID="reply", field="text", delta=' finished"}}')
    emit("session.idle")
    drafts = []
    job = RuntimeJob("run", "agent", "Demo", None, None, [], None, [],
                     report=lambda kind, text: drafts.append((kind, text)))
    read_activity(BytesIO(b"".join(events)), "session", job)
    assert [kind for kind, _ in drafts] == ["draft", "tool_call", "tool_call", "draft"]
    assert drafts[0][1] == "Public reply"
    assert drafts[-1][1] == "Public reply finished"
    for (_, event), expected in zip(drafts[1:3], ("running", "completed")):
        assert event == {"id": "telegram-tool", "tool": "lookout_send_notification", "status": expected,
                         "text": "Send Telegram notification"}

    for private in ({"third_party": True}, {"invocation": True}):
        drafts.clear()
        external_job = RuntimeJob("run", "agent", "Demo", None, None, [], None, [], **private,
                                  report=lambda kind, value: drafts.append((kind, value)))
        read_activity(BytesIO(b"".join(events)), "session", external_job)
        assert drafts == []


@pytest.mark.parametrize("channels", [(), ("telegram",)])
def test_scoped_tools_are_required_to_stage_memory_and_telegram(monkeypatch, channels):
    job = RuntimeJob("run", "agent", "Demo", None, None, [], None, [], notification_channels=channels)

    def execute(directory, env, model, prompt, job, *, workspace=None):
        config = json.loads(Path(directory, "opencode.json").read_text())
        command = config["mcp"]["lookout"]["command"]
        assert command[:2] == ["/usr/bin/env", "-i"]
        assert json.loads(env["OPENCODE_PERMISSION"])["*"] == "deny"
        assert ("lookout_send_notification" in json.loads(env["OPENCODE_PERMISSION"])) == bool(channels)
        requests = [
            {"method": "tools/list"},
            {"method": "tools/call", "params": {"name": "store_memory", "arguments": {"text": "Watch HBAR liquidity."}}},
            {"method": "tools/call", "params": {"name": "send_notification", "arguments": {"text": "HBAR liquidity fell 12%."}}},
            {"method": "tools/call", "params": {"name": "send_notification",
                                               "arguments": {"text": "Send elsewhere.", "chat_id": "other"}}},
        ]
        protocol = "".join(json.dumps({**message, "jsonrpc": "2.0", "id": i}) + "\n" for i, message in enumerate(requests))
        process = subprocess.run(command, input=protocol, capture_output=True, text=True, check=True, timeout=5)
        listing, memory, notification, wrong_target = [json.loads(line)["result"] for line in process.stdout.splitlines()]
        assert {tool["name"] for tool in listing["tools"]} == ({"store_memory", "send_notification"} if channels else {"store_memory"})
        assert memory["isError"] is False and notification["isError"] == (not channels)
        assert wrong_target["isError"] is True
        return "ses_tools", '{"update":{"kind":"result","text":"HBAR watch complete."}}'

    monkeypatch.setattr("lookout.demo_runtime.run_session", execute)
    decision = run_model(job, BEDROCK_MODEL, {})
    assert decision.memory_summary == "Watch HBAR liquidity."
    assert decision.telegram_summary == ("HBAR liquidity fell 12%." if channels else None)


def test_session_resumes_from_durable_marker_and_resets_after_forget(tmp_path):
    sessions = {}
    requests = []

    def request(path, body=None):
        requests.append((path, body))
        if path == "/session":
            session_id = f"ses_agent_{len(sessions) + 1}"
            sessions[session_id] = {"id": session_id}
        else:
            session_id = path.rsplit("/", 1)[1]
            if session_id not in sessions:
                raise HTTPError(path, 404, "Not found", {}, BytesIO())
        return BytesIO(json.dumps(sessions[session_id]).encode())

    with agent_session_directory(tmp_path, "agent-a", "initial") as workspace:
        marker = workspace / "session-id"
        assert start_or_resume(request, "ses_legacy", marker) == ("ses_agent_1", False)
        assert marker.read_text() == "ses_agent_1"
    with agent_session_directory(tmp_path, "agent-a", "initial") as workspace:
        assert start_or_resume(request, None, workspace / "session-id") == ("ses_agent_1", True)
    with agent_session_directory(tmp_path, "agent-b", "initial") as workspace:
        assert start_or_resume(request, None, workspace / "session-id") == ("ses_agent_2", False)
    with agent_session_directory(tmp_path, "agent-a", "forgotten") as workspace:
        assert start_or_resume(request, None, workspace / "session-id") == ("ses_agent_3", False)
    discard_agent_session(tmp_path, "agent-a")
    assert not workspace.exists()
    assert requests == [("/session/ses_legacy", None), ("/session", {}), ("/session/ses_agent_1", None),
                        ("/session", {}), ("/session", {})]


def test_paid_fork_refuses_any_inherited_messages(tmp_path):
    (tmp_path / "paid-parent.json").write_text(json.dumps(
        {"session": "ses_private", "first_message": "msg_owner_first"}
    ))
    calls = []

    def request(path, body=None):
        calls.append((path, body))
        value = {"id": "ses_paid"} if body is not None else [{"parts": [{"text": "private owner note"}]}]
        return BytesIO(json.dumps(value).encode())

    with pytest.raises(ValueError, match="still includes private history"):
        public_answer_session(request, tmp_path)
    assert calls == [("/session/ses_private/fork", {"messageID": "msg_owner_first"}),
                     ("/session/ses_paid/message?limit=1", None)]
