from fastapi import HTTPException
from sqlalchemy import exists, or_, select, update
from sqlalchemy.exc import IntegrityError

from .store import AgentControls, AgentRuntimeState, now


def can_run(agent_id):
    return ~exists(select(AgentControls.agent_id).where(
        AgentControls.agent_id == agent_id,
        or_(AgentControls.paused_at.is_not(None), AgentControls.archived_at.is_not(None)),
    ))


def is_listed(agent_id):
    return ~exists(select(AgentControls.agent_id).where(
        AgentControls.agent_id == agent_id, AgentControls.archived_at.is_not(None),
    ))


def can_spend(db, agent_id):
    row = db.get(AgentControls, agent_id)
    return not (row and (row.paused_at or row.archived_at or row.spending_suspended_at))


def current_controls(db, agent_id):
    row = db.get(AgentControls, agent_id)
    return {
        "paused": bool(row and row.paused_at),
        "archived": bool(row and row.archived_at),
        "spending_suspended": bool(row and row.spending_suspended_at),
    }


def require_can_run(db, agent_id):
    if not db.scalar(select(can_run(agent_id))):
        raise HTTPException(409, "Resume this agent before starting new work.")


def require_can_spend(db, agent_id):
    if not can_spend(db, agent_id):
        raise HTTPException(409, "New spending is suspended for this agent in Lookout.")


def change_controls(db, agent_id, action):
    row = db.get(AgentControls, agent_id)
    if row is None:
        try:
            with db.begin_nested():
                row = AgentControls(agent_id=agent_id)
                db.add(row)
                db.flush()
        except IntegrityError:
            row = db.get(AgentControls, agent_id)
            if row is None:
                raise
    if action in ("pause", "archive"):
        row.paused_at = row.paused_at or now()
        if action == "archive":
            row.archived_at = row.archived_at or now()
            row.spending_suspended_at = row.spending_suspended_at or now()
        db.execute(update(AgentRuntimeState).where(AgentRuntimeState.agent_id == agent_id)
                   .values(revision=AgentRuntimeState.revision + 1))
    elif action == "restore":
        row.archived_at = None
    elif action == "resume":
        if row.archived_at:
            raise HTTPException(409, "Restore this agent before resuming it.")
        row.paused_at = None
    elif action == "suspend_spending":
        row.spending_suspended_at = row.spending_suspended_at or now()
    elif action == "resume_spending":
        if row.archived_at:
            raise HTTPException(409, "Restore this agent before resuming spending.")
        row.spending_suspended_at = None
    db.flush()
    return current_controls(db, agent_id)
