"""Read public assistant text from the isolated OpenCode server's event stream."""

from base64 import b64encode
import json
from pathlib import Path
import re
from secrets import token_urlsafe
import select
import subprocess
from threading import Thread, Timer
from time import monotonic
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from .agent_runtime import RuntimeJob


def field_value(source: str, wanted: str) -> str:
    """Find the start of a top-level JSON value in a possibly incomplete object."""
    source = source.lstrip()
    if not source.startswith("{"):
        return ""
    decoder = json.JSONDecoder()
    source = source[1:].lstrip()
    while source.startswith('"'):
        try:
            key, end = decoder.raw_decode(source)
            source = source[end:].lstrip()
            if not source.startswith(":"):
                return ""
            source = source[1:].lstrip()
            if key == wanted:
                return source
            _, end = decoder.raw_decode(source)
            source = source[end:].lstrip()
        except ValueError:
            return ""
        if not source.startswith(","):
            return ""
        source = source[1:].lstrip()
    return ""


def reply_preview(raw: str) -> str:
    raw = re.sub(r"^\s*```(?:json)?\s*", "", raw)
    for key in ("update", "request"):
        value = field_value(field_value(raw, key), "text")
        match = re.match(r'"((?:[^"\\\x00-\x1f]|\\(?:["\\/bfnrt]|u[0-9a-fA-F]{4}))*)', value)
        if match:
            return json.loads(f'"{match[1]}"').encode("utf-8", "ignore").decode()[:4000]
    return ""


SESSION_ID = re.compile(r"ses_[0-9a-zA-Z_-]{1,120}")


def start_or_resume(request, saved_session: str | None, marker: Path | None) -> tuple[str, bool]:
    candidate = marker.read_text(encoding="utf-8").strip() if marker and marker.is_file() else saved_session
    if marker and candidate and SESSION_ID.fullmatch(candidate):
        try:
            with request(f"/session/{candidate}") as response:
                session = json.load(response)
            if session.get("id") != candidate:
                raise ValueError("OpenCode returned a different session")
            return candidate, True
        except HTTPError as error:
            if error.code != 404:
                raise
            error.close()
    with request("/session", {}) as response:
        created = json.load(response)["id"]
    if not isinstance(created, str) or not SESSION_ID.fullmatch(created):
        raise ValueError("OpenCode returned an invalid session ID")
    if marker:
        temp = marker.with_suffix(".tmp")
        temp.write_text(created, encoding="utf-8")
        temp.replace(marker)
    return created, False


def public_answer_session(request, workspace: Path | None) -> tuple[str, bool]:
    if workspace is None:
        return start_or_resume(request, None, None)

    parent = json.loads((workspace / "paid-parent.json").read_text(encoding="utf-8"))
    source_id, first_message = parent["session"], parent["first_message"]
    if not SESSION_ID.fullmatch(source_id):
        raise ValueError("Invalid OpenCode fork parent")
    boundary = {"messageID": first_message} if first_message else {}
    with request(f"/session/{source_id}/fork", boundary) as response:
        fork_id = json.load(response)["id"]
    if not isinstance(fork_id, str) or not SESSION_ID.fullmatch(fork_id) or fork_id == source_id:
        raise ValueError("OpenCode did not create a separate paid-answer fork")
    with request(f"/session/{fork_id}/message?limit=1") as response:
        if json.load(response) != []:
            raise ValueError("OpenCode fork still includes private history")
    return fork_id, False


def run_session(directory: str, env: dict[str, str], model: str, prompt: str, job: RuntimeJob,
                *, workspace: Path | None = None) -> tuple[str, str]:
    password = token_urlsafe(32)
    authorization = b64encode(f"opencode:{password}".encode()).decode()
    opener = build_opener(ProxyHandler({}))
    timeout = 42
    with subprocess.Popen(
        ["opencode", "serve", "--pure", "--hostname", "127.0.0.1", "--port", "0"],
        cwd=workspace or directory, env={**env, "OPENCODE_SERVER_PASSWORD": password, "OPENCODE_SERVER_USERNAME": "opencode"},
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0,
    ) as process:
        timer = Timer(timeout, process.kill)
        timer.start()
        reader = None
        try:
            if not select.select([process.stdout], [], [], 12)[0]:
                raise ValueError("OpenCode did not start")
            ready = process.stdout.readline(512)
            port = re.fullmatch(rb"opencode server listening on http://127\.0\.0\.1:(\d+)\s*", ready)
            if port is None:
                raise ValueError("OpenCode did not open a local session")
            base = f"http://127.0.0.1:{port[1].decode()}"

            def request(path: str, body: dict | None = None):
                return opener.open(Request(base + path, headers={
                    "Authorization": f"Basic {authorization}", "Content-Type": "application/json",
                }, data=json.dumps(body).encode() if body is not None else None), timeout=timeout)

            marker = workspace / "session-id" if workspace is not None else None
            if job.third_party:
                session, _ = public_answer_session(request, workspace)
            else:
                session, _ = start_or_resume(request, job.session_id, marker)
            provider, model_id = model.split("/", 1)
            def follow_events(events):
                with events:
                    try:
                        read_activity(events, session, job)
                    except (OSError, ValueError, KeyError, TypeError):
                        # The authoritative final reply comes from the prompt response.
                        return

            if not job.invocation and not job.third_party:
                events = request("/global/event")
                reader = Thread(target=follow_events, args=(events,), daemon=True)
                reader.start()
            with request(f"/session/{session}/message", {
                "agent": "lookout", "model": {"providerID": provider, "modelID": model_id},
                "parts": [{"type": "text", "text": prompt}],
            }) as response:
                data = response.read(262_145)
            if len(data) > 262_144:
                raise ValueError("OpenCode response is oversized")
            assistant = json.loads(data)
            if assistant["info"].get("error"):
                raise ValueError("OpenCode returned no assistant message")
            reply = "".join(part["text"] for part in assistant["parts"] if part["type"] == "text").strip()
            return session, reply
        finally:
            timer.cancel()
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
            if reader is not None:
                reader.join(2)


def read_activity(events, session: str, job: RuntimeJob):
    if job.invocation or job.third_party:
        return
    parts = {}
    assistants = set()
    tool_states = {}
    tool_labels = {
        "lookout_store_memory": "Save to memory",
        "lookout_send_notification": "Send Telegram notification",
    }
    last_report = 0.0
    last_preview = ""
    pending_preview = ""
    for line in iter(lambda: events.readline(262_145), b""):
        if len(line) > 262_144:
            raise ValueError("OpenCode event is oversized")
        if not line.startswith(b"data:"):
            continue
        event = json.loads(line[5:]).get("payload", {})
        kind, props = event.get("type"), event.get("properties", {})
        part = props.get("part", {})
        if props.get("sessionID", part.get("sessionID")) != session:
            continue
        if kind == "session.error":
            raise ValueError("OpenCode returned a session error")
        if kind == "session.idle" or (kind == "session.status" and props["status"]["type"] == "idle"):
            if pending_preview and pending_preview != last_preview:
                job.report("draft", pending_preview)
            return
        if kind == "message.updated" and props["info"]["role"] == "assistant":
            assistants.add(props["info"]["id"])
        if kind == "message.part.updated" and part.get("type") == "tool":
            tool = part.get("tool")
            status = part.get("state", {}).get("status")
            part_id = part.get("id")
            if (part.get("messageID") in assistants and tool in tool_labels and part_id
                    and status in ("running", "completed", "error") and tool_states.get(part_id) != status):
                tool_states[part_id] = status
                job.report("tool_call", {
                    "id": part_id, "tool": tool, "status": status, "text": tool_labels[tool],
                })
            continue
        if kind == "message.part.updated" and part.get("type") == "text" and part.get("messageID") in assistants:
            key = part["id"]
            parts[key] = part["text"]
        elif kind == "message.part.delta" and props.get("field") == "text" and props.get("partID") in parts:
            key = props["partID"]
            parts[key] += props["delta"]
        else:
            continue
        # Stream only text intended for the owner, never model reasoning, JSON or tool arguments.
        pending_preview = reply_preview(parts[key]) or pending_preview
        if pending_preview and pending_preview != last_preview and monotonic() - last_report >= 0.20:
            job.report("draft", pending_preview)
            last_report = monotonic()
            last_preview = pending_preview
    raise ValueError("OpenCode disconnected before finishing")
