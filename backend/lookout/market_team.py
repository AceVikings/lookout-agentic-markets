"""Preconfigured specialist mandates for a workspace's Hedera research team."""

from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from .store import Agent, AgentAppearance, AgentTurn, AgentUpdate, Sandbox


TEAM = {
    "quotes": ("Hedera Quote Scout", "watch", "mint",
               "Track SaucerSwap V1 HBAR/SAUCE quotes on Hedera Testnet. Report block, quote time, size, price impact "
               "and changes. Report missing or stale quotes. Provide research only and never propose a trade."),
    "liquidity": ("Liquidity and Risk", "risk", "rose",
                  "Measure quote depth, size sensitivity and round-trip costs with the available SaucerSwap quotes. "
                  "Flag slippage, thin liquidity, stale quotes and testnet execution limitations. Provide research only."),
    "research": ("Hedera Protocol Research", "research", "lavender",
                 "Research available Hedera capabilities using the documented venue references and observations provided. "
                 "Identify liquidity, lending, staking and prediction-market leads and which deployment and receipt "
                 "details still need verification. Provide research only. Never imply you visited a source you did not read."),
    "lead": ("Hedera Strategy Lead", "signals", "periwinkle",
             "Coordinate this workspace's Quote Scout, Liquidity and Risk, and Protocol Research. Use their recent "
             "reports and call the appropriate specialist when evidence is missing. Look for opportunities after "
             "fees, slippage and risk. If the evidence is weak or testnet-only, say so and hold. "
             "Propose specific actions with costs, risks and execution requirements. Use the governed proposal flow "
             "and rely on the verified execution receipt before reporting that any action took place."),
}


def team_ids(owner):
    return {role: str(uuid5(NAMESPACE_URL, f"lookout:hedera-team:v1:{role}:{owner}")) for role in TEAM}


def team_role(owner, agent_id):
    return next((role for role, candidate in team_ids(owner).items() if candidate == agent_id), None)


def specialist_reports(db, owner):
    reports = []
    for role, agent_id in team_ids(owner).items():
        if role == "lead":
            continue
        latest = db.scalar(select(AgentUpdate).join(Agent, Agent.id == AgentUpdate.agent_id).where(
            AgentUpdate.agent_id == agent_id, Agent.owner == owner, AgentUpdate.kind == "result",
        ).order_by(AgentUpdate.created_at.desc(), AgentUpdate.id.desc()).limit(1))
        if latest:
            reports.append({"role": role, "reported_at": latest.created_at.isoformat(), "report": latest.text[:1400]})
    return reports


def setup_market_team(db, owner):
    from .agent_runtime import wake_agent, welcome_message

    insert = postgres_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
    db.execute(insert(Sandbox).values(owner=owner).on_conflict_do_nothing())
    ids = team_ids(owner)
    for role, (name, shape, color, instruction) in TEAM.items():
        agent_id = ids[role]
        created = db.execute(insert(Agent).values(
            id=agent_id, owner=owner, name=name, threshold_bps=0,
        ).on_conflict_do_nothing().returning(Agent.id)).scalar_one_or_none()
        if not created:
            continue
        db.add(AgentAppearance(agent_id=agent_id, shape=shape, color=color))
        db.add(AgentUpdate(agent_id=agent_id, kind="welcome", text=welcome_message()))
        db.add(AgentTurn(agent_id=agent_id, request_key=f"market-team:{role}", instruction=instruction, acknowledgement=""))
        wake_agent(db, agent_id)
    return ids
