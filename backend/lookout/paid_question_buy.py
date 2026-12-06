"""Policy-bound purchasing for Lookout agents. Raw keys remain in the worker."""

from datetime import timedelta, timezone
import json
import re
import subprocess
from time import monotonic
from urllib.error import HTTPError
from urllib.request import Request as URLRequest

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from . import ens
from .agent_controls import require_can_spend
from .agent_wallet_setup import agent_signer, signer_generation
from .paid_questions import ASSET, MIRROR, NETWORK, TX_ID, encode_header, facilitator_support, has_payment_approval, opener, paid_offer, price_question, remote_json, workspace_executor
from .store import Agent, AgentUpdate, AgentWalletSetup, PaidAgentRequest, PolicyDraft, SignalListing, now


def draft_for(db, agent_id):
    return db.scalar(select(PolicyDraft).where(PolicyDraft.agent_id == agent_id,
                                               PolicyDraft.terms["action"].as_string() == "ask_paid_question")
                     .order_by(PolicyDraft.created_at.desc(), PolicyDraft.id.desc()).limit(1))


def request_paid_question(db, buyer, listing, call):
    offer = paid_offer(db, listing)
    if not offer:
        return False
    offer = price_question(db, offer, call.question)
    try:
        require_can_spend(db, buyer.id)
    except HTTPException as error:
        db.add(AgentUpdate(agent_id=buyer.id, kind="progress", text=error.detail))
        return True
    recent = db.scalar(select(PaidAgentRequest.id).where(
        PaidAgentRequest.buyer_id == buyer.id, PaidAgentRequest.listing_id == listing.id,
        PaidAgentRequest.question == call.question, PaidAgentRequest.created_at > now() - timedelta(days=1),
    ).limit(1))
    if recent:
        return True
    draft = draft_for(db, buyer.id)
    approved_by_policy = has_payment_approval(db, buyer.id, listing.name, draft)
    item = PaidAgentRequest(buyer_id=buyer.id, listing_id=listing.id, question=call.question,
                            seller_name=listing.name,
                            amount_tinybar=offer.amount_tinybar, status="queued" if approved_by_policy else "approval")
    db.add(item)
    db.flush()
    db.add(AgentUpdate(agent_id=buyer.id, kind="agent_call_offer", text=call.question,
                       response=json.dumps({"listing_id": listing.id, "name": listing.name,
                                            "price_wei": listing.offer["price_wei"], "x402_id": item.id})))
    return True


def seller_request(url, item, signature=None):
    headers = {"Content-Type": "application/json", "Idempotency-Key": item.id}
    if signature:
        headers["PAYMENT-SIGNATURE"] = signature
    request = URLRequest(url, headers=headers, data=json.dumps({"question": item.question}).encode())
    try:
        response = opener.open(request, timeout=20)
    except HTTPError as error:
        if error.code != 402:
            raise
        response = error
    with response:
        result = json.loads(response.read(65537))
        return response.status, result


def seller_endpoint(origin, item):
    base = f"{origin}/v1/discover/{item.listing_id}"
    # The card endpoint revalidates the seller's current owner and A2A record in ENS.
    card = remote_json(f"{base}/a2a/.well-known/agent-card.json")
    url = f"{base}/x402"
    required = {"url": url, "method": "POST", "network": NETWORK}
    if (card.get("name") != item.seller_name
            or not any(skill.get("id") == "answer-paid-question" for skill in card.get("skills", ()))
            or not any(extension.get("uri") == "https://x402.org"
                       and isinstance(extension.get("params"), dict)
                       and all(extension["params"].get(key) == value for key, value in required.items())
                       for extension in card.get("capabilities", {}).get("extensions", ()))):
        raise ValueError("The seller's ENS-linked A2A card did not advertise this Hedera paid-question endpoint.")
    return url


def authorization(settings, item, target, recipient, generation):
    _, payer_id, executor, account, signer = target
    key = agent_signer(settings, item.buyer_id, generation).to_hex() if generation else settings.lookout_hedera_delegated_key.get_secret_value()
    if not key:
        raise ValueError("The delegated payment signer is not provisioned.")
    signed = subprocess.run(
        ["/usr/local/bin/node", "/opt/lookout-bloxchain/sign-paid-question.mjs"],
        env={"HEDERA_RPC_URL": settings.hedera_testnet_rpc_url, "LOOKOUT_HEDERA_QUESTION_KEY": key},
        input=json.dumps({"account": account, "signer": signer, "executor": executor, "recipient": recipient,
                          "amount": str(item.amount_tinybar), "questionId": item.id}),
        timeout=30, text=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True,
    ).stdout.strip()
    if not re.fullmatch(r"0x(?:[0-9a-fA-F]{2}){1,8000}", signed):
        raise ValueError("The delegated signer did not produce an authorization.")
    return {"payer": payer_id, "executor": target[0], "authorization": signed}


def run_buyer_question(engine, settings):
    from .agent_runtime import wake_agent

    current = now()
    with Session(engine, expire_on_commit=False) as db, db.begin():
        item = db.scalar(select(PaidAgentRequest).where(
            PaidAgentRequest.status.in_(("queued", "submitting", "pending")), PaidAgentRequest.due_at <= current,
        ).order_by(PaidAgentRequest.due_at, PaidAgentRequest.id).limit(1))
        if not item:
            return False
        fresh = item.status == "queued"
        if not db.execute(update(PaidAgentRequest).where(
            PaidAgentRequest.id == item.id, PaidAgentRequest.status == item.status, PaidAgentRequest.due_at <= current,
        ).values(status="submitting" if fresh else "pending", due_at=current + timedelta(minutes=2))
           .execution_options(synchronize_session=False)).rowcount:
            return False

    submitted = not fresh
    result = {}
    details = "I couldn't complete the x402 request."
    try:
        if fresh:
            with Session(engine) as db:
                require_can_spend(db, item.buyer_id)
        origin = settings.public_api_origin.rstrip("/")
        if not origin.startswith("https://"):
            raise ValueError("The public payment endpoint is unavailable.")
        url = seller_endpoint(origin, item) if fresh else f"{origin}/v1/discover/{item.listing_id}/x402"
        status, result = seller_request(url, item)
        if status == 402 and fresh:
            with Session(engine) as db:
                listing = db.get(SignalListing, item.listing_id)
                buyer = db.get(Agent, item.buyer_id)
                seller = db.get(Agent, listing.agent_id) if listing else None
                offer = paid_offer(db, listing) if listing and listing.published else None
                if offer:
                    offer = price_question(db, offer, item.question)
                if (not buyer or not seller or buyer.owner == seller.owner or not offer
                        or offer.seller_name != item.seller_name or offer.amount_tinybar != item.amount_tinybar):
                    raise ValueError("The seller or price changed. Ask again to review the new offer.")
                recipient = remote_json(f"{MIRROR}/accounts/{offer.pay_to}")["evm_address"].lower()
                _, admitted = facilitator_support(int(monotonic()) // 60, settings.lookout_x402_facilitator_url)
                target = workspace_executor(settings, ens.Sepolia(settings.hedera_testnet_rpc_url), db,
                                            buyer.id, offer, recipient, admitted, delegated=not item.owner_approved)
                policy_id = draft_for(db, buyer.id).id
                generation = signer_generation(db, buyer.id) if db.get(AgentWalletSetup, buyer.id) else None
                payment_terms = next((terms for terms in result["accepts"] if terms["network"] == NETWORK
                                      and terms["scheme"] == "exact" and terms["asset"] == ASSET
                                      and terms["payTo"] == offer.pay_to and terms["amount"] == str(item.amount_tinybar)
                                      and terms["extra"].get("assetTransferMethod") == "transferExecutor"
                                      and target[0] in terms["extra"].get("executors", ())), None)
                if result["resource"]["url"] != url or not payment_terms:
                    raise ValueError("The seller did not offer a matching Bloxchain payment.")
            payload = authorization(settings, item, target, recipient, generation)
            with Session(engine) as db:
                require_can_spend(db, item.buyer_id)
                current_policy = draft_for(db, item.buyer_id)
                if not current_policy or current_policy.id != policy_id:
                    raise ValueError("The spending policy changed before submission. Ask again under the current policy.")
                if not item.owner_approved and not has_payment_approval(db, item.buyer_id, item.seller_name, current_policy):
                    raise ValueError("Approval for this specialist was revoked before submission.")
            submitted = True
            status, result = seller_request(url, item, encode_header(
                {"x402Version": 2, "resource": {"url": url}, "accepted": payment_terms, "payload": payload},
            ))
        if status == 402:
            result = {"status": "payment_review"}
    except HTTPException as error:
        details = str(error.detail)
        result = {"status": "payment_review" if submitted else "blocked"}
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError,
            ens.ChainUnavailable, ens.NameUnavailable) as error:
        if type(error) is ValueError:
            details = str(error)
        result = {"status": "payment_review" if submitted else "blocked"}

    with Session(engine) as db, db.begin():
        row = db.get(PaidAgentRequest, item.id)
        state = result.get("status")
        if state in ("queued", "running", "settling") and current - row.created_at.replace(tzinfo=timezone.utc) < timedelta(minutes=12):
            row.status, row.due_at = "pending", now() + timedelta(seconds=8)
            return True
        receipt = result.get("transaction") or ""
        if state == "completed" and result.get("answer") and TX_ID.fullmatch(receipt):
            row.status = "completed"
            row.transaction = receipt
            answer = result["answer"]
            source = result["source"]
            fee_payer, timestamp = receipt.split("@")
            transaction = f"{fee_payer}-{timestamp.replace('.', '-')}"
            text = f"{item.seller_name} replied:\n\n{answer[:3100]}\n\nSource: {source}\nhttps://hashscan.io/testnet/transaction/{transaction}"
            metadata = {"agent": item.seller_name, "question": item.question, "completed": True}
        elif state == "failed" and TX_ID.fullmatch(receipt):
            row.status, row.transaction = "answer_failed", receipt
            text = f"{item.seller_name} received the payment and could not return an answer."
            metadata = {"agent": item.seller_name, "question": item.question, "completed": False}
        else:
            row.status = "blocked" if state == "blocked" else "payment_review"
            text = details if row.status == "blocked" else "The paid question needs review. I won’t submit another payment for it."
            metadata = {"agent": item.seller_name, "question": item.question, "completed": False}
        db.add(AgentUpdate(agent_id=item.buyer_id, kind="agent_reply", text=text[:4000], response=json.dumps(metadata)))
        wake_agent(db, item.buyer_id)
    return True
