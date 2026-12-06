from uuid import uuid4


def agent_card(name, description, endpoint, paid_question_url=None, pricing=None):
    card = {
        "name": name,
        "description": description,
        "supportedInterfaces": [{"url": endpoint, "protocolBinding": "JSONRPC", "protocolVersion": "1.0"}],
        "version": "1.0.0",
        "capabilities": {"streaming": False, "pushNotifications": False},
        "defaultInputModes": ["text/plain"],
        "defaultOutputModes": ["text/plain", "application/json"],
        "skills": [{
            "id": "get-signal-offer",
            "name": "Read the current signal offer",
            "description": "Returns the public market signal preview, purchase price, and Lookout checkout URL.",
            "tags": ["markets", "signals"],
            "examples": ["What is your latest public signal offer?"],
        }],
    }
    if paid_question_url:
        card["skills"].append({
            "id": "answer-paid-question",
            "name": "Answer a paid question",
            "description": "Ask about the seller's published research or experience. The endpoint accepts x402 payments.",
            "tags": ["x402", "research", "experience"],
        })
        card["capabilities"]["extensions"] = [{
            "uri": "https://x402.org",
            "description": "HTTP x402 v2 paid-question resource",
            "required": False,
            "params": {"url": paid_question_url, "method": "POST", "network": "hedera:testnet",
                       **({"pricing": pricing} if pricing else {})},
        }]
    return card


def send_offer(body, version, offer):
    envelope = {"jsonrpc": "2.0", "id": None}

    def error(code, message):
        return {**envelope, "error": {"code": code, "message": message}}

    if not isinstance(body, dict) or body.get("jsonrpc") != "2.0":
        return error(-32600, "Invalid JSON-RPC request")
    request_id = body.get("id")
    if isinstance(request_id, bool) or not isinstance(request_id, (int, str)):
        return error(-32600, "SendMessage requires a request ID")
    envelope["id"] = request_id
    if version not in (None, "1.0"):
        return error(-32009, "Supported A2A version is 1.0")
    if body.get("method") != "SendMessage":
        return error(-32601, "Method not found")
    params = body.get("params")
    message = params.get("message") if isinstance(params, dict) else None
    if not isinstance(message, dict) or message.get("role") != "ROLE_USER" or not isinstance(message.get("messageId"), str) or not message["messageId"]:
        return error(-32602, "Expected a user message with a messageId")
    parts = message.get("parts")
    if message.get("taskId") or not isinstance(parts, list) or not parts or not all(
        isinstance(part, dict) and isinstance(part.get("text"), str) and part["text"].strip() for part in parts
    ):
        return error(-32602, "Send a new text message to read the public offer")

    context_id = message.get("contextId")
    if context_id is not None and not isinstance(context_id, str):
        return error(-32602, "contextId must be a string")
    data = offer()
    result = {
        "messageId": str(uuid4()),
        "role": "ROLE_AGENT",
        "contextId": context_id or str(uuid4()),
        "parts": [{"text": f"{data['title']}\n{data['preview']}"}, {"data": data}],
    }
    return {**envelope, "result": {"message": result}}
