from asyncio import sleep
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
import json
from threading import Lock
from time import monotonic
from typing import Annotated, Literal
from uuid import NAMESPACE_URL, uuid5

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool
from jwt import PyJWKClient
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, HttpUrl, StringConstraints, field_validator, model_validator
from sqlalchemy import BigInteger, cast, delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .agent_discovery import discovered_profiles, discovery_update, external_profile, search_agents
from .agent_controls import change_controls, current_controls, require_can_run, require_can_spend
from .opencode_state import discard_agent_session
from .agent_deletion import delete_archived_agent
from .agent_reputation import Reputation
from .agent_wallet_setup import install_agent_wallet_setup
from .agent_payment_setup import install_agent_payment_setup, payment_status
from .agent_runtime import (
    GREETING_REPLY, LEGACY_ACKNOWLEDGEMENT, LEGACY_GREETING_REPLY, Connector, Message, is_greeting, is_responsibility, pending_request,
    reset_agent_context, wake_agent, welcome_message,
)
from .auth import require_user
from .config import Settings
from .custom_feed import update_public_feed
from .ens import CHAIN_ID, ChainUnavailable, NameUnavailable, Sepolia
from .ens_accounts import HEDERA_TESTNET
from .hedera_proposals import ProposalView, install_proposals, proposal_view
from .hedera_market import market_observation
from .hedera_wallet_watch import update_wallet_watch
from .marketplace import install_marketplace
from .market_team import setup_market_team
from .paid_question_buy import draft_for
from .paid_questions import configured_executor
from .secrets import install_secrets
from .telegram import install_telegram, migrate_personal_bot_tokens
from .store import Agent, AgentAccount, AgentActivity, AgentAppearance, AgentConnectorGrant, AgentPaymentSetup, AgentRuntimeState, AgentTurn, AgentUpdate, Base, HederaProposal, PaidAgentRequest, PaidQuestion, PaidQuestionApproval, PolicyDraft, Run, Sandbox, SignalListing, make_engine, now


def activity_snapshot(engine, agent_id: str) -> str:
    with Session(engine) as db:
        state = db.get(AgentRuntimeState, agent_id)
        rows = db.scalars(select(AgentActivity).where(AgentActivity.agent_id == agent_id).order_by(
            AgentActivity.created_at.desc(), AgentActivity.id.desc(),
        ).limit(20)).all()
        active = state is not None and state.lease_expires_at is not None and (
            state.lease_expires_at.replace(tzinfo=timezone.utc) > datetime.now(timezone.utc)
        )
        return json.dumps([{
            "id": row.id, "created_at": row.created_at.isoformat(), "entries": row.entries,
            "status": ("interrupted" if row.status == "running" and (
                not active or state.lease_id != row.id or state.revision != row.revision
            ) else row.status),
            "draft": row.draft if active and state.lease_id == row.id and state.revision == row.revision else "",
        } for row in reversed(rows)])


class AgentName(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]


class Appearance(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    shape: Literal["watch", "research", "signals", "risk", "approvals", "activity"]
    color: Literal["mint", "lavender", "rose", "periwinkle", "lime", "peach"]


class NewAgent(AgentName):
    threshold_bps: int | None = Field(default=None, ge=1, le=100_000)
    appearance: Appearance | None = None


class AgentView(NewAgent):
    model_config = ConfigDict(from_attributes=True)
    id: str

    @field_validator("threshold_bps", mode="before")
    @classmethod
    def unconfigured_watch(cls, value):
        return None if value == 0 else value


class ControlledAgentView(AgentView):
    paused: bool = False
    archived: bool = False
    spending_suspended: bool = False


class NewInstruction(BaseModel):
    instruction: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


class AgentTurnView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    instruction: str
    acknowledgement: str
    archived: bool
    created_at: datetime

    @model_validator(mode="after")
    def normalize_legacy_acknowledgement(self):
        if self.acknowledgement in (LEGACY_ACKNOWLEDGEMENT, LEGACY_GREETING_REPLY):
            self.acknowledgement = GREETING_REPLY if is_greeting(self.instruction) else ""
        return self


class RequestResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    answer: Message | None = None
    decision: Literal["allow", "allow_always", "decline"] | None = None


class AgentMatch(BaseModel):
    id: str
    name: str
    context: str
    title: str
    reputation: Reputation | None = None
    a2a: HttpUrl | None = Field(default=None, exclude_if=lambda value: value is None)
    mcp: HttpUrl | None = Field(default=None, exclude_if=lambda value: value is None)


class AgentDiscovery(BaseModel):
    requested: bool
    matches: list[AgentMatch]


class DiscoveryQuery(BaseModel):
    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class AgentCallOffer(BaseModel):
    listing_id: str
    name: str
    price_wei: str
    x402_id: str | None = Field(default=None, exclude_if=lambda value: value is None)
    amount_tinybar: int | None = Field(default=None, exclude_if=lambda value: value is None)
    x402_status: str | None = Field(default=None, exclude_if=lambda value: value is None)
    x402_transaction: str | None = Field(default=None, exclude_if=lambda value: value is None)


class AgentUpdateView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    kind: Literal["welcome", "information", "access", "progress", "result", "signal", "agent_discovery", "agent_call_offer", "agent_reply", "hedera_proposal"]
    text: str
    connector: Connector | None
    response: str | None
    created_at: datetime
    discovery: AgentDiscovery | None = None
    call_offer: AgentCallOffer | None = None
    hedera_proposal: ProposalView | None = None

    @field_validator("created_at")
    @classmethod
    def timestamp_in_utc(cls, value: datetime) -> datetime:
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


class PolicyTerms(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["supply_hbar", "ask_paid_question"]
    approval: Literal["owner", "delegated"]
    max_per_action_tinybar: int = Field(gt=0, le=2**53 - 1)
    budget_tinybar: int = Field(gt=0, le=2**53 - 1)
    expires_at: AwareDatetime
    recipient_scope: Literal["any_external", "specific_external"] | None = None
    seller_name: str | None = Field(default=None, max_length=253, pattern=r"^[a-z0-9-]+\.[a-z0-9-]+\.lookout\.eth$")

    @model_validator(mode="after")
    def check_limits(self):
        if self.max_per_action_tinybar > self.budget_tinybar:
            raise ValueError("Per-action limit must fit within the total budget")
        if self.action == "ask_paid_question":
            if self.recipient_scope is None or (self.recipient_scope == "specific_external") != bool(self.seller_name):
                raise ValueError("Choose any external agent or supply the exact ENS name of one external agent")
        elif self.recipient_scope is not None or self.seller_name:
            raise ValueError("Recipient scope applies to paid questions only")
        return self


class PolicyDraftView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    terms: PolicyTerms
    created_at: datetime
    status: Literal["draft"] = "draft"


class AccountView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    chain_id: int
    address: str
    signer_address: str


class ExecutionView(BaseModel):
    account: AccountView | None
    latest_draft: PolicyDraftView | None
    payments: dict


class AgentWalletView(BaseModel):
    address: str | None
    balance_evm_units: str | None
    x402_earnings_tinybar: str


class Observation(BaseModel):
    rate_bps: int = Field(ge=0, le=100_000)
    source: HttpUrl


class RunView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    agent_id: str
    status: Literal["queued", "running", "succeeded", "failed"]
    result: dict | None
    observation: Observation = Field(validation_alias="payload")
    created_at: datetime


def database(request: Request):
    with Session(request.app.state.engine, expire_on_commit=False) as session:
        yield session


User = Annotated[str, Depends(require_user)]
DB = Annotated[Session, Depends(database)]


def require_agent(db: Session, agent_id: str, user: str) -> Agent:
    agent = db.scalar(select(Agent).where(Agent.id == agent_id, Agent.owner == user))
    if agent is None:
        raise HTTPException(404, "Agent not found")
    return agent


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    engine = make_engine(settings.database_url)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        Base.metadata.create_all(engine)
        migrate_personal_bot_tokens(engine, settings)
        yield
        engine.dispose()

    app = FastAPI(title="Lookout", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.engine = engine
    app.state.sepolia = Sepolia(settings.sepolia_rpc_url)
    app.state.ens_account_networks = {CHAIN_ID: app.state.sepolia, HEDERA_TESTNET: Sepolia(settings.hedera_testnet_rpc_url)}
    install_marketplace(app, DB, User, require_agent)
    install_agent_wallet_setup(app, DB, User, require_agent)
    install_agent_payment_setup(app, DB, User, require_agent)
    install_proposals(app, DB, User, require_agent)
    install_secrets(
        app, DB, User, settings.lookout_secrets_key.get_secret_value(), settings.lookout_secrets_transport_key_file,
        require_envelope=bool(settings.public_api_origin),
    )
    install_telegram(app, DB, User)
    app.state.privy_keys = (
        PyJWKClient(f"https://auth.privy.io/api/v1/apps/{settings.privy_app_id}/jwks.json", lifespan=300, timeout=5)
        if settings.privy_app_id else None
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.frontend_origin],
        allow_methods=["GET", "POST"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "Payment-Signature", "A2A-Version"],
        expose_headers=["Payment-Required", "Payment-Response"],
    )

    @app.get("/healthz")
    def health():
        return {"status": "ok"}

    preview_lock = Lock()
    preview_until = 0.0
    preview = {"status": "unavailable"}

    @app.get("/v1/market-preview")
    def live_market_preview(response: Response):
        nonlocal preview, preview_until
        if monotonic() >= preview_until and preview_lock.acquire(blocking=False):
            try:
                if monotonic() >= preview_until:
                    preview = market_observation(settings.hedera_mainnet_rpc_url, 295)
                    preview_until = monotonic() + 30
            finally:
                preview_lock.release()
        response.headers["Cache-Control"] = "public, max-age=15" if preview["status"] == "available" else "no-store"
        return preview

    @app.get("/v1/me")
    def me(user: User):
        return {"id": user}

    @app.get("/v1/notifications/browser")
    def recent_browser_notifications(user: User, db: DB, response: Response):
        response.headers["Cache-Control"] = "no-store"
        rows = db.execute(select(AgentUpdate.id, AgentUpdate.agent_id, Agent.name, AgentUpdate.kind, AgentUpdate.created_at)
                          .join(Agent, Agent.id == AgentUpdate.agent_id)
                          .where(Agent.owner == user, AgentUpdate.created_at > now() - timedelta(hours=24),
                                 AgentUpdate.kind.in_(("result", "access", "information", "agent_call_offer", "hedera_proposal")))
                          .order_by(AgentUpdate.created_at.desc(), AgentUpdate.id.desc()).limit(50))
        return [{"id": row.id, "agentId": row.agent_id, "name": row.name, "kind": row.kind,
                 "createdAt": row.created_at.replace(tzinfo=timezone.utc)} for row in rows]

    @app.get("/v1/agents", response_model=list[ControlledAgentView])
    def list_agents(user: User, db: DB):
        agents = db.scalars(select(Agent).where(Agent.owner == user).order_by(Agent.created_at)).all()
        return [ControlledAgentView.model_validate(agent).model_copy(update=current_controls(db, agent.id)) for agent in agents]

    @app.post("/v1/agents/{agent_id}/controls/{action}", response_model=ControlledAgentView)
    def control_agent(agent_id: str, action: Literal["pause", "resume", "archive", "restore", "suspend_spending", "resume_spending"],
                      user: User, db: DB):
        agent = require_agent(db, agent_id, user)
        state = change_controls(db, agent_id, action)
        if action == "resume" and settings.runtime_configured:
            wake_agent(db, agent_id)
        db.commit()
        return ControlledAgentView.model_validate(agent).model_copy(update=state)

    @app.post("/v1/market-team")
    def create_market_team(user: User, db: DB):
        ids = setup_market_team(db, user)
        db.commit()
        return {"lead_id": ids["lead"], "agent_ids": list(ids.values())}

    @app.post("/v1/agents/{agent_id}/delete")
    def delete_agent(agent_id: str, user: User, db: DB):
        delete_archived_agent(db, agent_id, user)
        discard_agent_session(settings.lookout_opencode_state_dir, agent_id)
        return {"deleted": True}

    @app.post("/v1/agents", response_model=AgentView, status_code=201)
    def create_agent(
        data: NewAgent, user: User, db: DB, response: Response,
        request_key: Annotated[str | None, Header(alias="Idempotency-Key", min_length=1, max_length=100)] = None,
    ):
        if db.get(Sandbox, user) is None:
            try:
                with db.begin_nested():
                    db.add(Sandbox(owner=user))
                    db.flush()
            except IntegrityError:
                if db.get(Sandbox, user) is None:
                    raise
        agent = Agent(owner=user, name=data.name, threshold_bps=data.threshold_bps or 0)
        if request_key:
            agent.id = str(uuid5(NAMESPACE_URL, f"lookout:agent:{user}:{request_key}"))
        if data.appearance:
            agent.appearance = AgentAppearance(**data.appearance.model_dump())
        db.add(agent)
        try:
            db.flush()
            db.add(AgentUpdate(agent_id=agent.id, kind="welcome", text=welcome_message()))
            db.commit()
        except IntegrityError:
            db.rollback()
            existing = db.get(Agent, agent.id) if request_key else None
            if not existing or existing.owner != user:
                raise
            response.status_code = 200
            return existing
        return agent


    @app.post("/v1/agents/{agent_id}/name", response_model=AgentView)
    def rename_agent(agent_id: str, data: AgentName, user: User, db: DB):
        agent = require_agent(db, agent_id, user)
        agent.name = data.name
        db.commit()
        return agent

    @app.get("/v1/agents/{agent_id}/watch-status")
    def watch_status(agent_id: str, user: User, db: DB):
        require_agent(db, agent_id, user)
        state = db.get(AgentRuntimeState, agent_id)
        lease_until = state.lease_expires_at if state is not None else None
        active = lease_until is not None and lease_until.replace(tzinfo=timezone.utc) > datetime.now(timezone.utc)
        return {
            "running": active,
            "next_check_at": state.next_check_at if state is not None else None,
            "last_check_at": state.last_check_at if state is not None else None,
            "watch_summary": state.watch_summary if state is not None else None,
            "memory_summary": state.memory_summary if state is not None else None,
            "last_error": state.last_error if state is not None else None,
        }

    def update_views(db, items):
        groups = discovered_profiles(db, items)
        views = []
        for item in items:
            view = AgentUpdateView.model_validate(item)
            if item.id in groups:
                view.response = None
                view.discovery = AgentDiscovery.model_validate(groups[item.id])
            if item.kind == "agent_call_offer":
                view.call_offer = AgentCallOffer.model_validate_json(item.response)
                if view.call_offer.x402_id:
                    paid = db.get(PaidAgentRequest, view.call_offer.x402_id)
                    if paid and paid.buyer_id == item.agent_id:
                        view.call_offer.amount_tinybar = paid.amount_tinybar
                        view.call_offer.x402_transaction = paid.transaction
                        view.call_offer.x402_status = (
                            "unavailable" if paid.status in ("approval", "blocked")
                            and not configured_executor(db, settings, item.agent_id) else paid.status
                        )
            if item.kind in ("agent_call_offer", "agent_reply"):
                view.response = None
            if item.kind == "hedera_proposal":
                proposal = db.get(HederaProposal, item.response)
                if proposal and proposal.agent_id == item.agent_id:
                    view.hedera_proposal = ProposalView.model_validate(proposal_view(proposal))
                view.response = None
            views.append(view)
        return views

    @app.post("/v1/agents/{agent_id}/find-agents", response_model=AgentUpdateView)
    def find_agents(
        agent_id: str, data: DiscoveryQuery, user: User, db: DB,
        request_key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=100)],
    ):
        require_agent(db, agent_id, user)
        external = external_profile(app.state.sepolia, data.query)
        result = discovery_update(agent_id, data.query, search_agents(db, agent_id, data.query), request_key, external)
        db.add(result)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            existing = db.get(AgentUpdate, result.id)
            if existing is None:
                raise
            if existing.text != data.query:
                raise HTTPException(409, "Idempotency-Key is already used for a different search")
            result = existing
        return update_views(db, [result])[0]

    @app.get("/v1/agents/{agent_id}/updates", response_model=list[AgentUpdateView])
    def updates(agent_id: str, user: User, db: DB):
        require_agent(db, agent_id, user)
        recent = list(db.scalars(
            select(AgentUpdate).where(AgentUpdate.agent_id == agent_id)
            .order_by(AgentUpdate.created_at.desc(), AgentUpdate.id.desc()).limit(50)
        ).all())
        outstanding = db.scalar(pending_request(agent_id))
        if outstanding is not None and outstanding not in recent:
            recent.append(outstanding)
        return update_views(db, list(reversed(recent)))

    @app.get("/v1/agents/{agent_id}/activity")
    def stream_activity(agent_id: str, user: User):
        with Session(engine) as db:
            require_agent(db, agent_id, user)

        async def events():
            previous = None
            heartbeat = started = monotonic()
            while monotonic() - started < 55:
                snapshot = await run_in_threadpool(activity_snapshot, engine, agent_id)
                if snapshot != previous:
                    yield f"data: {snapshot}\n\n"
                    previous = snapshot
                    heartbeat = monotonic()
                elif monotonic() - heartbeat >= 8:
                    yield ": keepalive\n\n"
                    heartbeat = monotonic()
                await sleep(0.3 if '"status": "running"' in snapshot else 1)

        return StreamingResponse(events(), media_type="text/event-stream", headers={
            "Cache-Control": "no-cache, no-store, no-transform", "X-Accel-Buffering": "no",
        })

    @app.post("/v1/agents/{agent_id}/updates/{update_id}/respond", response_model=AgentUpdateView)
    def respond(agent_id: str, update_id: str, data: RequestResponse, user: User, db: DB):
        require_agent(db, agent_id, user)
        item = db.scalar(select(AgentUpdate).where(
            AgentUpdate.id == update_id, AgentUpdate.agent_id == agent_id,
            AgentUpdate.kind.in_(("information", "access")),
        ))
        if item is None:
            raise HTTPException(404, "Agent request not found")
        if item.kind == "information" and data.answer is not None and data.decision is None:
            reply = data.answer
        elif item.kind == "access" and data.decision is not None and data.answer is None:
            reply = data.decision
        else:
            raise HTTPException(422, "Send a response that matches the request")
        received = db.execute(
            update(AgentUpdate).where(AgentUpdate.id == item.id, AgentUpdate.response.is_(None))
            .values(response=reply).returning(AgentUpdate.id)
        ).scalar_one_or_none()
        if received is not None:
            if reply == "allow_always" and item.kind == "access" and item.connector:
                try:
                    with db.begin_nested():
                        if db.get(AgentConnectorGrant, (agent_id, item.connector)) is None:
                            db.add(AgentConnectorGrant(agent_id=agent_id, connector=item.connector))
                except IntegrityError:
                    pass
            wake_agent(db, agent_id)
        else:
            db.refresh(item)
            if item.response != reply:
                raise HTTPException(409, "This request already has a response")
        db.commit()
        return item

    @app.get("/v1/agents/{agent_id}/connectors", response_model=list[Connector])
    def connector_grants(agent_id: str, user: User, db: DB):
        require_agent(db, agent_id, user)
        return list(db.scalars(select(AgentConnectorGrant.connector).where(AgentConnectorGrant.agent_id == agent_id)))

    @app.post("/v1/agents/{agent_id}/connectors/{connector}/revoke")
    def revoke_connector(agent_id: str, connector: Connector, user: User, db: DB):
        require_agent(db, agent_id, user)
        row = db.get(AgentConnectorGrant, (agent_id, connector))
        if row:
            db.delete(row)
            db.commit()
        return {"revoked": True}

    @app.get("/v1/agents/{agent_id}/conversation", response_model=list[AgentTurnView])
    def conversation(agent_id: str, user: User, db: DB):
        require_agent(db, agent_id, user)
        turns = db.scalars(
            select(AgentTurn).where(AgentTurn.agent_id == agent_id)
            .order_by(AgentTurn.created_at.desc(), AgentTurn.id.desc()).limit(50)
        ).all()
        return list(reversed(turns))

    @app.get("/v1/agents/{agent_id}/memory")
    def memory(agent_id: str, user: User, db: DB):
        require_agent(db, agent_id, user)
        state = db.get(AgentRuntimeState, agent_id)
        return {"notes": state.memory_summary if state else None}

    @app.delete("/v1/agents/{agent_id}/memory")
    def clear_memory(agent_id: str, user: User, db: DB):
        require_agent(db, agent_id, user)
        state = db.get(AgentRuntimeState, agent_id, with_for_update=True)
        if state is not None:
            state.memory_summary = None
            state.session_id = None
            state.revision += 1
            reset_agent_context(db, agent_id)
        db.commit()
        return {"notes": None}

    @app.post("/v1/agents/{agent_id}/conversation", response_model=AgentTurnView, status_code=201)
    def learn(
        agent_id: str,
        data: NewInstruction,
        user: User,
        db: DB,
        response: Response,
        request_key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=100)],
    ):
        require_agent(db, agent_id, user)
        require_can_run(db, agent_id)
        greeting = is_greeting(data.instruction)
        queued = settings.runtime_configured
        acknowledgement = GREETING_REPLY if greeting and not queued else ""
        turn = AgentTurn(
            agent_id=agent_id,
            request_key=request_key,
            instruction=data.instruction,
            acknowledgement=acknowledgement,
        )
        db.add(turn)
        try:
            db.flush()
            update_wallet_watch(db, agent_id, data.instruction)
            update_public_feed(db, agent_id, data.instruction)
            if queued:
                wake_agent(db, agent_id)
            db.commit()
        except IntegrityError:
            db.rollback()
            existing = db.scalar(select(AgentTurn).where(
                AgentTurn.agent_id == agent_id, AgentTurn.request_key == request_key,
            ))
            if existing is None:
                raise
            if existing.instruction != data.instruction:
                raise HTTPException(409, "Idempotency-Key is already used for a different message")
            response.status_code = 200
            return existing
        return turn

    @app.post("/v1/agents/{agent_id}/memory/{turn_id}/forget", response_model=AgentTurnView)
    def forget(agent_id: str, turn_id: str, user: User, db: DB):
        require_agent(db, agent_id, user)
        turn = db.scalar(select(AgentTurn).where(AgentTurn.agent_id == agent_id, AgentTurn.id == turn_id))
        if turn is None or not is_responsibility(turn.instruction):
            raise HTTPException(404, "Memory item not found")
        if not turn.archived:
            turn.archived = True
            state = db.get(AgentRuntimeState, agent_id)
            if state is not None:
                state.session_id = None
                state.memory_summary = None
                state.watch_summary = None
            if settings.runtime_configured:
                wake_agent(db, agent_id)
            reset_agent_context(db, agent_id)
        db.commit()
        return turn

    @app.get("/v1/agents/{agent_id}/execution", response_model=ExecutionView)
    def execution(agent_id: str, user: User, db: DB):
        require_agent(db, agent_id, user)
        account = db.get(AgentAccount, agent_id)
        draft = db.scalar(
            select(PolicyDraft).where(PolicyDraft.agent_id == agent_id)
            .order_by(PolicyDraft.created_at.desc(), PolicyDraft.id.desc()).limit(1)
        )
        return {"account": account, "latest_draft": draft, "payments": payment_status(app, db, agent_id)}

    @app.get("/v1/agents/{agent_id}/wallet", response_model=AgentWalletView)
    def agent_wallet(agent_id: str, user: User, db: DB, response: Response):
        require_agent(db, agent_id, user)
        response.headers["Cache-Control"] = "no-store"
        account = db.get(AgentAccount, agent_id)
        address = account.address if account and account.chain_id == HEDERA_TESTNET else None
        # The worker increments attempts only after confirming settlement via the Hedera Mirror Node.
        earnings = db.scalar(select(func.sum(cast(PaidQuestion.evidence["amount_tinybar"].as_string(), BigInteger))).where(
            PaidQuestion.target_id == agent_id, PaidQuestion.transaction.is_not(None), PaidQuestion.attempts > 0,
        ))
        db.rollback()
        balance = None
        if address:
            try:
                relay = Sepolia(settings.hedera_testnet_rpc_url)
                if int(relay.rpc("eth_chainId"), 16) == HEDERA_TESTNET:
                    balance = str(int(relay.rpc("eth_getBalance", address, "latest"), 16))
            except (ChainUnavailable, NameUnavailable, ValueError, TypeError):
                pass
        return AgentWalletView(address=address, balance_evm_units=balance, x402_earnings_tinybar=str(earnings or 0))

    @app.post("/v1/agents/{agent_id}/paid-requests/{request_id}/{decision}")
    def decide_paid_request(agent_id: str, request_id: str, decision: Literal["approve", "deny", "always"], user: User, db: DB):
        require_agent(db, agent_id, user)
        item = db.scalar(select(PaidAgentRequest).where(PaidAgentRequest.id == request_id, PaidAgentRequest.buyer_id == agent_id))
        if not item:
            raise HTTPException(404, "Paid question not found.")
        status = "denied" if decision == "deny" else "queued"
        if decision != "deny":
            require_can_spend(db, agent_id)
            if not configured_executor(db, settings, agent_id):
                raise HTTPException(409, "This deployment does not have an active Bloxchain x402 executor.")
        if decision == "always":
            draft = draft_for(db, agent_id)
            setup = db.get(AgentPaymentSetup, agent_id)
            if (not draft or not setup or setup.draft_id != draft.id
                    or datetime.fromisoformat(draft.terms["expires_at"]) <= now()
                    or draft.terms.get("seller_name") not in (None, item.seller_name)
                    or item.amount_tinybar > draft.terms["max_per_action_tinybar"]):
                raise HTTPException(409, "Activate a current policy covering this specialist and amount first.")
            insert = postgres_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
            db.execute(insert(PaidQuestionApproval).values(agent_id=agent_id, seller_name=item.seller_name, draft_id=draft.id)
                       .on_conflict_do_update(index_elements=["agent_id", "seller_name"], set_={"draft_id": draft.id}))
        eligible = ("approval", "blocked", "queued") if decision == "deny" else ("approval", "blocked")
        changed = db.execute(update(PaidAgentRequest).where(
            PaidAgentRequest.id == request_id, PaidAgentRequest.buyer_id == agent_id,
            PaidAgentRequest.status.in_(eligible),
            PaidAgentRequest.created_at > now() - timedelta(minutes=20),
        ).values(status=status, owner_approved=decision != "deny", due_at=now())
           .execution_options(synchronize_session=False)).rowcount
        if not changed:
            raise HTTPException(409, "This request has expired or is already being processed.")
        db.commit()
        return {"status": status}

    @app.get("/v1/agents/{agent_id}/payment-approvals")
    def payment_approvals(agent_id: str, user: User, db: DB):
        require_agent(db, agent_id, user)
        draft = draft_for(db, agent_id)
        if not draft or datetime.fromisoformat(draft.terms["expires_at"]) <= now():
            return []
        return list(db.scalars(select(PaidQuestionApproval.seller_name).where(
            PaidQuestionApproval.agent_id == agent_id, PaidQuestionApproval.draft_id == draft.id,
        ).order_by(PaidQuestionApproval.seller_name)))

    @app.post("/v1/agents/{agent_id}/payment-approvals/{seller}/revoke")
    def revoke_payment_approval(agent_id: str, seller: str, user: User, db: DB):
        require_agent(db, agent_id, user)
        db.execute(delete(PaidQuestionApproval).where(
            PaidQuestionApproval.agent_id == agent_id, PaidQuestionApproval.seller_name == seller,
        ))
        db.commit()
        return {"revoked": True}

    @app.post("/v1/agents/{agent_id}/policy-drafts", response_model=PolicyDraftView, status_code=201)
    def draft_policy(agent_id: str, data: PolicyTerms, user: User, db: DB):
        require_agent(db, agent_id, user)
        if data.expires_at <= datetime.now(timezone.utc):
            raise HTTPException(422, "Policy expiry must be in the future")
        if data.seller_name:
            seller = db.scalar(select(Agent).join(SignalListing, SignalListing.agent_id == Agent.id)
                               .where(SignalListing.name == data.seller_name, SignalListing.published.is_(True)))
            if not seller or seller.owner == user:
                raise HTTPException(422, "Choose a published agent from another workspace.")
        draft = PolicyDraft(agent_id=agent_id, terms=data.model_dump(mode="json"))
        db.add(draft)
        db.commit()
        return draft

    @app.get("/v1/agents/{agent_id}/runs", response_model=list[RunView])
    def list_runs(agent_id: str, user: User, db: DB):
        require_agent(db, agent_id, user)
        return db.scalars(
            select(Run).where(Run.agent_id == agent_id)
            .order_by(Run.created_at.desc(), Run.id.desc()).limit(50)
        ).all()

    @app.post("/v1/agents/{agent_id}/runs", response_model=RunView, status_code=202)
    def queue_run(
        agent_id: str,
        data: Observation,
        user: User,
        db: DB,
        response: Response,
        request_key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=100)],
    ):
        agent = require_agent(db, agent_id, user)
        require_can_run(db, agent_id)
        if not agent.threshold_bps:
            raise HTTPException(409, "This agent has no rate watch configured")
        payload = {**data.model_dump(mode="json"), "threshold_bps": agent.threshold_bps}
        run = Run(agent_id=agent_id, request_key=request_key, payload=payload)
        db.add(run)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            existing = db.scalar(select(Run).where(Run.agent_id == agent_id, Run.request_key == request_key))
            if existing is None:
                raise
            if any(existing.payload[key] != payload[key] for key in ("rate_bps", "source")):
                raise HTTPException(409, "Idempotency-Key is already used for different input")
            response.status_code = 200
            return existing
        return run

    @app.get("/v1/runs/{run_id}", response_model=RunView)
    def get_run(run_id: str, user: User, db: DB):
        run = db.scalar(select(Run).join(Agent).where(Run.id == run_id, Agent.owner == user))
        if run is None:
            raise HTTPException(404, "Run not found")
        return run

    return app


app = create_app()
