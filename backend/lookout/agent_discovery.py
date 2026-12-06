"""Lookout's searchable index of published ENS agent profiles."""

import json
import re
from http.client import HTTPException as HTTPProtocolError
from uuid import NAMESPACE_URL, uuid5
from urllib.parse import urlsplit, urlunsplit

from eth_abi.exceptions import DecodingError
from sqlalchemy import case, select

from . import ens
from .agent_controls import is_listed
from .agent_reputation import reputation_by_listing, reputation_stats
from .custom_feed import fetch_public_document, public_url
from .store import AgentUpdate, SignalListing


MATCH_LIMIT = 5
COMMON_WORDS = {"a", "an", "and", "are", "agent", "agents", "for", "from", "in", "me", "of", "on", "or", "signal", "signals", "the", "to", "who", "with"}
EXTERNAL_ENS = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.){1,6}eth")


def search_agents(db, agent_id: str, query: str, *, exclude=()):
    terms = list(dict.fromkeys(
        word for word in re.findall(r"[a-z0-9]+(?:[.-][a-z0-9]+)*", query.lower()) if word not in COMMON_WORDS
    ))[:8]
    if not terms:
        return []
    name = SignalListing.name
    context = SignalListing.offer["context"].as_string()
    title = SignalListing.offer["title"].as_string()
    preview = SignalListing.offer["preview"].as_string()
    score = sum(case(
        (name.icontains(term, autoescape=True), 4),
        (context.icontains(term, autoescape=True), 3),
        (title.icontains(term, autoescape=True), 2),
        (preview.icontains(term, autoescape=True), 1),
        else_=0,
    ) for term in terms)
    reputation = reputation_stats().subquery()
    return db.scalars(
        select(SignalListing.id).outerjoin(reputation, reputation.c.listing_id == SignalListing.id)
        .where(SignalListing.published.is_(True), SignalListing.agent_id != agent_id, is_listed(SignalListing.agent_id),
               SignalListing.id.not_in(exclude), score > 0)
        .order_by(score.desc(), reputation.c.average.desc().nulls_last(), reputation.c.count.desc().nulls_last(),
                  SignalListing.updated_at.desc(), SignalListing.id)
        .limit(MATCH_LIMIT)
    ).all()


def external_profile(chain, query):
    name = query.strip().lower()
    if name.endswith(".lookout.eth") or not EXTERNAL_ENS.fullmatch(name):
        return None
    try:
        if chain.owner(name) == ens.ZERO:
            return None
        context = chain.text_record(name, "agent-context")
        endpoints = {}
        for protocol in ("a2a", "mcp"):
            try:
                endpoint = chain.text_record(name, f"agent-endpoint[{protocol}]")
                if endpoint and len(endpoint) <= 512:
                    endpoints[protocol] = public_url(endpoint)
            except (ValueError, DecodingError, ens.NameUnavailable):
                continue
        if not endpoints:
            return None
        title = name
        if endpoint := endpoints.get("a2a"):
            url = urlsplit(endpoint)
            card_url = endpoint if url.path.endswith("/agent-card.json") else urlunsplit((
                "https", url.netloc, "/.well-known/agent-card.json", "", "",
            ))
            try:
                card = json.loads(fetch_public_document(card_url, "application/json"))
                if isinstance(card.get("name"), str) and isinstance(card.get("skills"), list):
                    title = card["name"][:120] or name
                    endpoints["a2a"] = card_url
            except (OSError, ValueError, AttributeError, TypeError, HTTPProtocolError):
                pass
        return {"id": name, "name": name, "title": title, "context": context[:350], **endpoints}
    except (ens.ChainUnavailable, ens.NameUnavailable, DecodingError, TypeError, ValueError):
        return None


def discovery_update(agent_id: str, query: str, matches, request_key: str | None = None, external=None) -> AgentUpdate:
    fields = {"id": str(uuid5(NAMESPACE_URL, f"lookout:agent-search:{agent_id}:{request_key}"))} if request_key else {}
    return AgentUpdate(
        **fields, agent_id=agent_id, kind="agent_discovery", text=query,
        response=json.dumps({"ids": list(matches), "requested": request_key is not None, **({"external": external} if external else {})}),
    )


def previous_recommendations(db, agent_id: str):
    updates = db.execute(select(AgentUpdate.kind, AgentUpdate.response).where(
        AgentUpdate.agent_id == agent_id, AgentUpdate.kind.in_(("signal", "agent_discovery")),
    ).order_by(AgentUpdate.created_at.desc()).limit(50))
    seen = set()
    for kind, response in updates:
        if kind == "signal" and response:
            seen.add(response)
        elif kind == "agent_discovery":
            group = json.loads(response)
            if not group["requested"]:
                seen.update(group["ids"])
    return seen


def discovered_profiles(db, updates):
    groups = {item.id: json.loads(item.response) for item in updates if item.kind == "agent_discovery"}
    ids = {identifier for group in groups.values() for identifier in group["ids"]}
    reputation = reputation_by_listing(db, ids)
    listings = db.scalars(select(SignalListing).where(
        SignalListing.id.in_(ids), SignalListing.published.is_(True), is_listed(SignalListing.agent_id),
    )) if ids else []
    profiles = {item.id: {
        "id": item.id, "name": item.name, "context": item.offer.get("context", ""),
        "title": item.offer["title"],
        "reputation": reputation.get(item.id),
    } for item in listings}
    return {identifier: {
        "requested": group["requested"], "matches": [
            *([group["external"]] if group.get("external") else []),
            *(profiles[key] for key in group["ids"] if key in profiles),
        ],
    } for identifier, group in groups.items()}


def latest_discovery(db, agent_id):
    item = db.scalar(select(AgentUpdate).where(
        AgentUpdate.agent_id == agent_id, AgentUpdate.kind == "agent_discovery",
    ).order_by(AgentUpdate.created_at.desc(), AgentUpdate.id.desc()).limit(1))
    return {"query": item.text, "matches": discovered_profiles(db, [item])[item.id]["matches"]} if item else None
