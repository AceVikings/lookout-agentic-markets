"""Attach a Bloxchain account verified by the testnet runner to a Lookout agent."""

import argparse
import json
from pathlib import Path

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import Settings
from .store import Agent, AgentAccount, make_engine


class VerifiedDeployment(BaseModel):
    account: str = Field(pattern=r"^0x[0-9a-fA-F]{40}$")
    signer: str = Field(pattern=r"^0x[0-9a-fA-F]{40}$")


def attach_account(db: Session, agent_id: str, owner: str, deployment: VerifiedDeployment) -> AgentAccount:
    agent = db.scalar(select(Agent).where(Agent.id == agent_id, Agent.owner == owner))
    if agent is None:
        raise ValueError("No agent matches the supplied owner and ID")
    address = deployment.account.lower()
    signer = deployment.signer.lower()
    account = db.get(AgentAccount, agent_id)
    if account is not None:
        if (account.chain_id, account.address.lower(), account.signer_address.lower()) != (296, address, signer):
            raise ValueError("Agent already has a different account")
        return account
    assigned = db.scalar(select(AgentAccount.agent_id).where(
        (AgentAccount.address.ilike(address) & (AgentAccount.chain_id == 296))
        | AgentAccount.signer_address.ilike(signer)
    ))
    if assigned is not None:
        raise ValueError("Account or delegated signer is already assigned")
    account = AgentAccount(agent_id=agent_id, chain_id=296, address=address, signer_address=signer)
    db.add(account)
    db.flush()
    return account


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--agent-id", required=True)
    parser.add_argument("--owner", required=True, help="The agent owner's Privy user ID")
    parser.add_argument("--deployment", required=True, type=Path, help="Locally verified chain-296 runner manifest")
    options = parser.parse_args()
    raw = json.loads(options.deployment.read_text())
    if raw.get("chainId") != 296 or not raw.get("verified"):
        parser.error("Expected a Hedera Testnet manifest produced by the runner's verify command")
    deployment = VerifiedDeployment.model_validate(raw)
    engine = make_engine(Settings().database_url)
    with Session(engine) as db, db.begin():
        account = attach_account(db, options.agent_id, options.owner, deployment)
        print(f"Agent account {account.address} attached on chain {account.chain_id}")


if __name__ == "__main__":
    main()
