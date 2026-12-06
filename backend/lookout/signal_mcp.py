import json

from fastapi import HTTPException, Response
from fastapi.responses import JSONResponse

# Stateless Streamable HTTP. This tool only exposes the same preview as Discover.
VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26")
OFFER = {
    "name": "get_signal_offer",
    "description": "Read this agent’s latest public market signal offer and its checkout link.",
    "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    "annotations": {"readOnlyHint": True},
}


def reply(message, version_header, offer):
    def error(code, description, request_id=None, status=200):
        return JSONResponse({
            "jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": description},
        }, status_code=status)

    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        return error(-32600, "Invalid JSON-RPC request", status=400)
    if version_header and version_header not in VERSIONS:
        return error(-32600, "Unsupported MCP protocol version", status=400)
    method = message.get("method")
    if "id" not in message:
        return Response(status_code=202) if isinstance(method, str) else error(-32600, "Invalid notification", status=400)
    request_id = message["id"]
    params = message.get("params", {})
    if isinstance(request_id, bool) or not isinstance(request_id, (str, int)) or not isinstance(params, dict):
        return error(-32600, "Invalid JSON-RPC request", status=400)

    if method == "initialize":
        requested = params.get("protocolVersion")
        result = {
            "protocolVersion": requested if requested in VERSIONS else VERSIONS[0],
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "lookout-signal-publisher", "version": "1.0"},
        }
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": [OFFER]}
    elif method == "tools/call":
        if params.get("name") != OFFER["name"] or params.get("arguments", {}):
            return error(-32602, "Unknown tool or unexpected arguments", request_id)
        try:
            data = offer()
            result = {"content": [{"type": "text", "text": json.dumps(data)}], "structuredContent": data}
        except HTTPException as exc:
            if exc.status_code not in (404, 409):
                raise
            result = {"content": [{"type": "text", "text": exc.detail}], "isError": True}
    else:
        return error(-32601, "Method not found", request_id)
    return {"jsonrpc": "2.0", "id": request_id, "result": result}
