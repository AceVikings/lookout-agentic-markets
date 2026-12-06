"""Delete archived private agents that have no wallet or financial records."""

from fastapi import HTTPException
from sqlalchemy import delete, or_, select
from sqlalchemy.exc import IntegrityError

from .market_team import team_role
from .store import (
    Agent, AgentAccount, AgentActivity, AgentAppearance, AgentConnectorGrant, AgentContextCheckpoint, AgentControls,
    AgentInvocation, AgentPublicFeed, AgentRuntimeState, AgentTurn, AgentUpdate, AgentWalletSetup, AgentWalletWatch,
    HederaProposal, PaidAgentRequest, PaidQuestion, PolicyDraft, Run, SignalListing, SignalPurchase, TelegramNotice, now,
)


def delete_archived_agent(db, agent_id, owner):
    agent = db.scalar(select(Agent).where(Agent.id == agent_id, Agent.owner == owner).with_for_update())
    if not agent:
        raise HTTPException(404, "Agent not found.")
    state = db.get(AgentControls, agent_id)
    if not state or not state.archived_at:
        raise HTTPException(409, "Archive the agent before permanently deleting it.")
    if team_role(owner, agent_id):
        raise HTTPException(409, "Preset team agents can be archived.")
    if db.get(AgentAccount, agent_id) or db.get(AgentWalletSetup, agent_id):
        raise HTTPException(409, "Keep this agent archived to retain access to its governed wallet.")
    references = (
        select(SignalListing.id).where(SignalListing.agent_id == agent_id),
        select(SignalPurchase.id).where(SignalPurchase.agent_id == agent_id),
        select(PaidQuestion.id).where(or_(PaidQuestion.target_id == agent_id, PaidQuestion.buyer_id == agent_id)),
        select(PaidAgentRequest.id).where(PaidAgentRequest.buyer_id == agent_id),
        select(HederaProposal.id).where(HederaProposal.agent_id == agent_id),
    )
    if any(db.scalar(reference.limit(1)) for reference in references):
        raise HTTPException(409, "Keep this agent archived to retain its publication or financial records.")
    invocations = or_(AgentInvocation.caller_id == agent_id, AgentInvocation.target_id == agent_id)
    current = now()
    active = (
        select(AgentRuntimeState.agent_id).where(AgentRuntimeState.agent_id == agent_id, AgentRuntimeState.lease_expires_at > current),
        select(Run.id).where(Run.agent_id == agent_id, Run.status == "running", Run.lease_expires_at > current),
        select(AgentInvocation.id).where(invocations, AgentInvocation.status == "running", AgentInvocation.lease_until > current),
    )
    if any(db.scalar(check.limit(1)) for check in active):
        raise HTTPException(409, "An existing run is finishing. Try deleting again shortly.")
    try:
        db.execute(delete(AgentInvocation).where(invocations))
        for table in (TelegramNotice, AgentActivity, AgentTurn, AgentUpdate, AgentContextCheckpoint, AgentRuntimeState,
                      AgentConnectorGrant, AgentWalletWatch, AgentPublicFeed, PolicyDraft, Run, AgentControls, AgentAppearance):
            db.execute(delete(table).where(table.agent_id == agent_id))
        db.execute(delete(Agent).where(Agent.id == agent_id, Agent.owner == owner))
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "This agent still has linked records. Keep it archived.") from None
