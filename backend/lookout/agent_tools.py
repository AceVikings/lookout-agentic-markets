"""Expose run-scoped OpenCode tools without giving the model credentials or direct side effects."""

import json
from pathlib import Path
import sys

TOOLS = {
    "store_memory": (
        "memory_summary", 12_000,
        "Prepare the complete private memory for future wakes. Preserve existing durable facts, goals and "
        "preferences that still apply. Save only substantive changes grounded in the owner's messages or verified findings.",
    ),
    "send_notification": (
        "telegram_summary", 1000,
        "Prepare a Telegram message for this owner's connected private chat. Use it for meaningful watch findings "
        "or when the owner asks. Say what happened and why it matters or what you will check next. Include useful "
        "numbers or a source when available. Use only owner-facing evidence and leave out credentials and private notes. "
        "Aim for 250 characters. Lookout adds the app link and checks delivery after the run.",
    ),
}


def tool_names(channels):
    return ("store_memory", "send_notification") if "telegram" in channels else ("store_memory",)


def read_actions(directory, channels):
    actions = Path(directory, "lookout-actions.json")
    if not actions.exists():
        return {}
    data = json.loads(actions.read_text(encoding="utf-8"))
    return {key: data[key] for name in tool_names(channels) if (key := TOOLS[name][0]) in data}


def serve(directory, channels):
    available = {name: TOOLS[name] for name in tool_names(channels)}
    path = Path(directory, "lookout-actions.json")
    staged = {}
    for line in iter(lambda: sys.stdin.buffer.readline(65_537), b""):
        if len(line) > 65_536:
            return
        try:
            request = json.loads(line)
            if "id" not in request:
                continue
            response = {"jsonrpc": "2.0", "id": request["id"]}
            method = request.get("method")
            params = request.get("params", {})
            if method == "initialize":
                response["result"] = {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}},
                                      "serverInfo": {"name": "lookout", "version": "1"}}
            elif method == "tools/list":
                response["result"] = {"tools": [{
                    "name": name, "description": description,
                    "inputSchema": {"type": "object", "additionalProperties": False, "required": ["text"],
                                    "properties": {"text": {"type": "string", "minLength": 1, "maxLength": size}}},
                } for name, (_, size, description) in available.items()]}
            elif method == "tools/call":
                name, arguments = params.get("name"), params.get("arguments")
                text = arguments.get("text") if isinstance(arguments, dict) and set(arguments) == {"text"} else None
                accepted = name in available and isinstance(text, str) and 0 < len(text.strip()) <= available[name][1]
                if accepted:
                    staged[available[name][0]] = text.strip()
                    temporary = path.with_suffix(".tmp")
                    temporary.write_text(json.dumps(staged), encoding="utf-8")
                    temporary.replace(path)
                response["result"] = {
                    "isError": not accepted,
                    "content": [{"type": "text", "text": (
                        "Prepared for Lookout to apply after this run." if accepted
                        else f"Provide only a non-empty text field of up to {available[name][1]} characters."
                        if name in available else "This tool is unavailable for the current agent run."
                    )}],
                }
            elif method == "ping":
                response["result"] = {}
            else:
                response["error"] = {"code": -32601, "message": "Method not found"}
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
        print(json.dumps(response), flush=True)


if __name__ == "__main__":
    serve(sys.argv[1], sys.argv[2:])
