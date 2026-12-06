from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, JSON, String, Text, UniqueConstraint, create_engine, or_, select
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def new_id() -> str:
    return str(uuid4())


def now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class WorkspaceSecret(Base):
    __tablename__ = "workspace_secrets"

    owner: Mapped[str] = mapped_column(String(255), primary_key=True)
    name: Mapped[str] = mapped_column(String(64), primary_key=True)
    encrypted_value: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Sandbox(Base):
    __tablename__ = "sandboxes"

    owner: Mapped[str] = mapped_column(String(255), primary_key=True)
    id: Mapped[str] = mapped_column(String(36), unique=True, default=new_id)
    lease_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Agent(Base):
    __tablename__ = "agents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    owner: Mapped[str] = mapped_column(String(255), index=True)
    name: Mapped[str] = mapped_column(String(80))
    threshold_bps: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

    appearance: Mapped["AgentAppearance | None"] = relationship(lazy="selectin")


class AgentAppearance(Base):
    __tablename__ = "agent_appearances"

    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), primary_key=True)
    shape: Mapped[str] = mapped_column(String(16))
    color: Mapped[str] = mapped_column(String(16))


class AgentControls(Base):
    __tablename__ = "agent_controls"

    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), primary_key=True)
    paused_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    spending_suspended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AgentConnectorGrant(Base):
    __tablename__ = "agent_connector_grants"

    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), primary_key=True)
    connector: Mapped[str] = mapped_column(String(24), primary_key=True)


class AgentWalletWatch(Base):
    __tablename__ = "agent_wallet_watches"

    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), primary_key=True)
    network: Mapped[str] = mapped_column(String(12))
    address: Mapped[str] = mapped_column(String(42))


class AgentPublicFeed(Base):
    __tablename__ = "agent_public_feeds"

    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), primary_key=True)
    kind: Mapped[str] = mapped_column(String(8))
    url: Mapped[str] = mapped_column(String(1024))


class AgentTurn(Base):
    __tablename__ = "agent_turns"
    __table_args__ = (UniqueConstraint("agent_id", "request_key"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id"), index=True)
    request_key: Mapped[str] = mapped_column(String(100))
    instruction: Mapped[str] = mapped_column(String(4000))
    acknowledgement: Mapped[str] = mapped_column(String(500))
    archived: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class AgentRuntimeState(Base):
    __tablename__ = "agent_runtime_state"

    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id"), primary_key=True)
    session_id: Mapped[str | None] = mapped_column(String(150), unique=True, nullable=True)
    memory_summary: Mapped[str | None] = mapped_column(String(12000), nullable=True)
    watch_summary: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    next_check_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    last_check_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(120), nullable=True)
    failures: Mapped[int] = mapped_column(default=0)
    revision: Mapped[int] = mapped_column(default=0)
    lease_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AgentContextCheckpoint(Base):
    __tablename__ = "agent_context_checkpoints"

    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id"), primary_key=True)
    answered_through: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    history_after: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AgentActivity(Base):
    __tablename__ = "agent_activity"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id"), index=True)
    revision: Mapped[int]
    status: Mapped[str] = mapped_column(String(16), default="running")
    entries: Mapped[list] = mapped_column(JSON, default=list)
    draft: Mapped[str] = mapped_column(String(4000), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class AgentUpdate(Base):
    __tablename__ = "agent_updates"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))
    text: Mapped[str] = mapped_column(String(4000))
    connector: Mapped[str | None] = mapped_column(String(50), nullable=True)
    response: Mapped[str | None] = mapped_column(String(4000), nullable=True)
    delivered: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class AgentAccount(Base):
    __tablename__ = "agent_accounts"
    __table_args__ = (UniqueConstraint("chain_id", "address"),)

    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id"), primary_key=True)
    chain_id: Mapped[int]
    address: Mapped[str] = mapped_column(String(42))
    signer_address: Mapped[str] = mapped_column(String(42), unique=True)


class AgentWalletSetup(Base):
    __tablename__ = "agent_wallet_setups"

    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id"), primary_key=True)
    wallet_owner: Mapped[str] = mapped_column(String(42))
    recovery: Mapped[str] = mapped_column(String(42))
    deployment_hash: Mapped[str | None] = mapped_column(String(66), unique=True, nullable=True)


class PolicyDraft(Base):
    __tablename__ = "policy_drafts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id"), index=True)
    terms: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class AgentPaymentSetup(Base):
    __tablename__ = "agent_payment_setups"

    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id"), primary_key=True)
    draft_id: Mapped[str] = mapped_column(ForeignKey("policy_drafts.id"))
    deployment_config: Mapped[dict] = mapped_column(JSON)
    executor: Mapped[str | None] = mapped_column(String(42), nullable=True, unique=True)
    executor_id: Mapped[str | None] = mapped_column(String(30), nullable=True, unique=True)
    deployment_hash: Mapped[str | None] = mapped_column(String(66), nullable=True, unique=True)
    owner_intent: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class AgentWithdrawalSetup(Base):
    __tablename__ = "agent_withdrawal_setups"

    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id"), primary_key=True)
    owner_intent: Mapped[dict] = mapped_column(JSON)


class PendingExecutorIndex(Base):
    __tablename__ = "pending_executor_indices"

    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id"), primary_key=True)
    executor: Mapped[str] = mapped_column(String(42))
    next_attempt: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AgentSignerRotation(Base):
    __tablename__ = "agent_signer_rotations"

    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id"), primary_key=True)
    generation: Mapped[int] = mapped_column(default=1)
    intent: Mapped[dict | None] = mapped_column(JSON)


class Run(Base):
    __tablename__ = "runs"
    __table_args__ = (UniqueConstraint("agent_id", "request_key"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id"), index=True)
    request_key: Mapped[str] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(16), default="queued", index=True)
    payload: Mapped[dict] = mapped_column(JSON)
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    lease_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


def make_engine(database_url: str):
    options = {"connect_args": {"check_same_thread": False, "timeout": 10}} if database_url.startswith("sqlite") else {"pool_pre_ping": True}
    return create_engine(database_url, **options)


class SignalListing(Base):
    __tablename__ = "signal_listings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id"), unique=True)
    name: Mapped[str] = mapped_column(String(253), unique=True)
    wallet: Mapped[str] = mapped_column(String(42))
    offer: Mapped[dict] = mapped_column(JSON)
    pending: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    published: Mapped[bool] = mapped_column(default=False, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class SignalPurchase(Base):
    __tablename__ = "signal_purchases"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner: Mapped[str] = mapped_column(String(255))
    agent_id: Mapped[str | None] = mapped_column(ForeignKey("agents.id"), index=True)
    snapshot: Mapped[dict] = mapped_column(JSON)
    tx_hash: Mapped[str | None] = mapped_column(String(66), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class PaidQuestionOffer(Base):
    __tablename__ = "paid_question_offers"

    listing_id: Mapped[str] = mapped_column(ForeignKey("signal_listings.id"), primary_key=True)
    seller_name: Mapped[str] = mapped_column(String(253))
    category: Mapped[str] = mapped_column(String(16))
    pay_to: Mapped[str] = mapped_column(String(40))
    amount_tinybar: Mapped[int] = mapped_column(BigInteger)


class PaidQuestionTier(Base):
    __tablename__ = "paid_question_tiers"

    listing_id: Mapped[str] = mapped_column(ForeignKey("signal_listings.id"), primary_key=True)
    detailed_tinybar: Mapped[int] = mapped_column(BigInteger)


class PaidQuestionQuote(Base):
    __tablename__ = "paid_question_quotes"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    question_digest: Mapped[str] = mapped_column(String(64))
    resource: Mapped[str] = mapped_column(String(1024))
    seller: Mapped[str] = mapped_column(String(253))
    pay_to: Mapped[str] = mapped_column(String(40))
    category: Mapped[str] = mapped_column(String(16))
    amount_tinybar: Mapped[int] = mapped_column(BigInteger)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class PaidQuestion(Base):
    __tablename__ = "paid_questions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    listing_id: Mapped[str] = mapped_column(ForeignKey("signal_listings.id"), index=True)
    target_id: Mapped[str] = mapped_column(ForeignKey("agents.id"), index=True)
    buyer_id: Mapped[str | None] = mapped_column(ForeignKey("agents.id"), index=True)
    question: Mapped[str] = mapped_column(String(2000))
    evidence: Mapped[dict] = mapped_column(JSON)
    payment_fingerprint: Mapped[str] = mapped_column(String(64), unique=True)
    payment: Mapped[dict | None] = mapped_column(JSON)
    transaction: Mapped[str | None] = mapped_column(String(100), unique=True)
    answer: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(24), index=True)
    attempts: Mapped[int] = mapped_column(default=0)
    lease_id: Mapped[str | None] = mapped_column(String(36))
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class PaidAgentRequest(Base):
    __tablename__ = "paid_agent_requests"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    buyer_id: Mapped[str] = mapped_column(ForeignKey("agents.id"), index=True)
    listing_id: Mapped[str] = mapped_column(ForeignKey("signal_listings.id"))
    question: Mapped[str] = mapped_column(String(2000))
    seller_name: Mapped[str] = mapped_column(String(253))
    amount_tinybar: Mapped[int] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(String(24), index=True)
    owner_approved: Mapped[bool] = mapped_column(default=False)
    transaction: Mapped[str | None] = mapped_column(String(100))
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class PaidQuestionApproval(Base):
    __tablename__ = "paid_question_approvals"

    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), primary_key=True)
    seller_name: Mapped[str] = mapped_column(String(253), primary_key=True)
    draft_id: Mapped[str] = mapped_column(ForeignKey("policy_drafts.id"))


def find_signal_listings(query, limit):
    statement = select(SignalListing).where(SignalListing.published.is_(True))
    for keyword in query.split():
        statement = statement.where(or_(
            SignalListing.name.icontains(keyword, autoescape=True),
            SignalListing.offer["title"].as_string().icontains(keyword, autoescape=True),
            SignalListing.offer["preview"].as_string().icontains(keyword, autoescape=True),
        ))
    return statement.order_by(SignalListing.updated_at.desc()).limit(limit)


class AccountNamespace(Base):
    __tablename__ = "account_namespaces"

    owner: Mapped[str] = mapped_column(String(255), primary_key=True)
    name: Mapped[str] = mapped_column(String(67))
    wallet: Mapped[str] = mapped_column(String(42))


class AgentInvocation(Base):
    __tablename__ = "agent_invocations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    caller_id: Mapped[str] = mapped_column(ForeignKey("agents.id"), index=True)
    target_id: Mapped[str] = mapped_column(ForeignKey("agents.id"), index=True)
    target_name: Mapped[str] = mapped_column(String(253))
    question: Mapped[str] = mapped_column(String(2000))
    purchase_id: Mapped[str | None] = mapped_column(ForeignKey("signal_purchases.id"), unique=True)
    status: Mapped[str] = mapped_column(String(16), default="queued", index=True)
    lease_id: Mapped[str | None] = mapped_column(String(36))
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class AgentRating(Base):
    __tablename__ = "agent_ratings"
    __table_args__ = (CheckConstraint("stars BETWEEN 1 AND 5"),)

    listing_id: Mapped[str] = mapped_column(ForeignKey("signal_listings.id"), primary_key=True)
    reviewer: Mapped[str] = mapped_column(String(255), primary_key=True)
    invocation_id: Mapped[str] = mapped_column(ForeignKey("agent_invocations.id"), unique=True)
    stars: Mapped[int]


class PaidQuestionRating(Base):
    __tablename__ = "paid_question_ratings"
    __table_args__ = (CheckConstraint("stars BETWEEN 1 AND 5"), UniqueConstraint("listing_id", "reviewer"))

    listing_id: Mapped[str] = mapped_column(ForeignKey("signal_listings.id"), primary_key=True)
    payer: Mapped[str] = mapped_column(String(30), primary_key=True)
    reviewer: Mapped[str | None] = mapped_column(String(255))
    paid_question_id: Mapped[str] = mapped_column(ForeignKey("paid_questions.id"), unique=True)
    stars: Mapped[int]


class TelegramConnection(Base):
    __tablename__ = "telegram_connections"

    owner: Mapped[str] = mapped_column(String(255), primary_key=True)
    chat_id: Mapped[str | None] = mapped_column(String(32), unique=True)
    link_hash: Mapped[str | None] = mapped_column(String(64), unique=True)
    link_expires: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_market_notice: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PersonalTelegramBot(Base):
    __tablename__ = "personal_telegram_bots"

    owner: Mapped[str] = mapped_column(ForeignKey("telegram_connections.owner"), primary_key=True)
    bot_id: Mapped[str] = mapped_column(String(20), unique=True)
    username: Mapped[str] = mapped_column(String(32))
    hook_id: Mapped[str] = mapped_column(String(36), unique=True)
    hook_digest: Mapped[str] = mapped_column(String(64))
    encrypted_token: Mapped[str] = mapped_column(Text)


class TelegramNotice(Base):
    __tablename__ = "telegram_notices"

    id: Mapped[str] = mapped_column(String(90), primary_key=True)
    owner: Mapped[str] = mapped_column(ForeignKey("telegram_connections.owner"), index=True)
    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id"))
    chat_id: Mapped[str] = mapped_column(String(32))
    text: Mapped[str] = mapped_column(String(350))
    attempts: Mapped[int] = mapped_column(default=0)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)


class HederaProposal(Base):
    __tablename__ = "hedera_proposals"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id"), index=True)
    owner: Mapped[str] = mapped_column(String(255))
    action: Mapped[str] = mapped_column(String(24))
    title: Mapped[str] = mapped_column(String(110))
    rationale: Mapped[str] = mapped_column(String(1000))
    amount_tinybar: Mapped[int | None] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(String(20), index=True)
    account: Mapped[str | None] = mapped_column(String(42))
    tx_hash: Mapped[str | None] = mapped_column(String(66))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class HederaProposalBinding(Base):
    __tablename__ = "hedera_proposal_bindings"

    proposal_id: Mapped[str] = mapped_column(ForeignKey("hedera_proposals.id"), primary_key=True)
    vault: Mapped[str] = mapped_column(String(42))
    signer: Mapped[str] = mapped_column(String(42))
