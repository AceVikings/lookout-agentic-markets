import argparse
import json
import logging
import subprocess
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from .agent_runtime import RuntimeJob, invoke_http, run_due_agent
from .agent_calls import run_due_invocation
from .agent_controls import can_run
from .agent_payment_setup import index_pending_executor
from .config import Settings
from .custom_feed import observe_public_feed
from .demo_runtime import invoke_demo
from .ens import Sepolia
from .hedera_market import market_observation
from .hedera_wallet_watch import wallet_observation
from .hedera_proposals import process_proposal
from .paid_questions import run_paid_question
from .paid_question_buy import run_buyer_question
from .public_releases import release_observation
from .store import Agent, Run, Sandbox, make_engine, new_id, now
from .telegram import deliver_notice


class Outcome(BaseModel):
    kind: Literal["opportunity", "no_match"]
    market: Literal["HBAR lending"]
    rate_bps: int
    threshold_bps: int
    source: str


def run_container(image: str, lease_id: str, payload: dict) -> dict:
    container_name = f"lookout-{lease_id}"
    command = [
        "docker", "run", "--rm", "--name", container_name, "--pull=never",
        "--network=none", "--read-only", "--cap-drop=ALL",
        "--security-opt=no-new-privileges", "--pids-limit=32",
        "--memory=128m", "--cpus=0.5", "-i", image,
    ]
    try:
        process = subprocess.run(
            command, input=json.dumps(payload), text=True, capture_output=True, check=True, timeout=30,
        )
    except subprocess.TimeoutExpired:
        subprocess.run(
            ["docker", "rm", "-f", container_name], capture_output=True, check=False, timeout=10,
        )
        raise
    outcome = Outcome.model_validate_json(process.stdout)
    if any(getattr(outcome, key) != payload[key] for key in ("rate_bps", "threshold_bps", "source")):
        raise ValueError("Sandbox returned different observation data")
    return outcome.model_dump()


def run_one(engine, runner: Callable[[str, dict], dict]) -> bool:
    lease_id = new_id()
    observed_at = now()
    eligible = or_(Run.status == "queued", (Run.status == "running") & (Run.lease_expires_at < observed_at))
    available = or_(Sandbox.lease_id.is_(None), Sandbox.lease_expires_at < observed_at)
    deadline = observed_at + timedelta(minutes=2)

    with Session(engine) as session, session.begin():
        candidate = session.execute(
            select(Run.id, Sandbox.owner)
            .join(Agent, Agent.id == Run.agent_id)
            .join(Sandbox, Sandbox.owner == Agent.owner)
            .where(eligible, available, can_run(Run.agent_id))
            .order_by(Run.created_at, Run.id)
            .limit(1)
        ).one_or_none()
        if candidate is None:
            return False

        owner = session.execute(
            update(Sandbox).where(Sandbox.owner == candidate.owner, available)
            .values(lease_id=lease_id, lease_expires_at=deadline)
            .returning(Sandbox.owner)
        ).scalar_one_or_none()
        if owner is None:
            return False

        job = session.execute(
            update(Run).where(Run.id == candidate.id, eligible, can_run(Run.agent_id))
            .values(status="running", lease_id=lease_id, lease_expires_at=deadline)
            .returning(Run.id, Run.payload)
        ).one_or_none()
        if job is None:
            session.execute(
                update(Sandbox).where(Sandbox.owner == owner, Sandbox.lease_id == lease_id)
                .values(lease_id=None, lease_expires_at=None)
            )
            return False

    try:
        result = runner(lease_id, job.payload)
        status = "succeeded"
    except (OSError, ValueError, subprocess.SubprocessError):
        result = {"error": "sandbox_run_failed"}
        status = "failed"

    with Session(engine) as session, session.begin():
        session.execute(
            update(Run).where(Run.id == job.id, Run.lease_id == lease_id)
            .values(status=status, result=result, lease_id=None, lease_expires_at=None)
        )
        session.execute(
            update(Sandbox).where(Sandbox.owner == owner, Sandbox.lease_id == lease_id)
            .values(lease_id=None, lease_expires_at=None)
        )
    return True


def attach_market_observations(job: RuntimeJob, settings: Settings) -> RuntimeJob:
    approved = set(job.connector_grants)
    approved.update(
        entry.get("connector")
        for entry in job.responses
        if entry.get("kind") == "access" and entry.get("response") == "allow"
    )
    if job.market_role or "market_data" in approved:
        job = replace(job, hedera_observation=market_observation(settings.hedera_testnet_rpc_url),
                      hedera_mainnet_observation=market_observation(settings.hedera_mainnet_rpc_url, 295))
    if "public_rss" in approved:
        job = replace(job, public_release_observation=release_observation())
    if job.hedera_wallet_watch:
        job = replace(job, hedera_wallet_observation=wallet_observation(*job.hedera_wallet_watch))
    if job.custom_feed:
        job = replace(job, custom_feed_observation=observe_public_feed(*job.custom_feed))
    return job


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    settings = Settings()
    engine = make_engine(settings.database_url)
    ens_chain = Sepolia(settings.sepolia_rpc_url)

    def runner(lease_id: str, payload: dict) -> dict:
        return run_container(settings.sandbox_image, lease_id, payload)

    def run_agent(job):
        job = attach_market_observations(job, settings)
        if settings.opencode_runtime_url and settings.opencode_runtime_token:
            return invoke_http(settings.opencode_runtime_url, settings.opencode_runtime_token, job)
        return invoke_demo(job, settings.openai_api_key.get_secret_value(),
                           state_root=settings.lookout_opencode_state_dir)

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    next_executor_check = 0.0
    while True:
        did_run = deliver_notice(engine, settings)
        did_run = process_proposal(engine, settings) or did_run
        did_run = run_one(engine, runner) or did_run
        if time.monotonic() >= next_executor_check:
            next_executor_check = time.monotonic() + 10
            did_run = index_pending_executor(engine, settings) or did_run
        if settings.runtime_configured:
            did_run = run_due_agent(
                engine,
                run_agent,
                settings.agent_min_check_seconds,
                ens_chain=ens_chain,
                settings=settings,
            ) or did_run
            did_run = run_due_invocation(engine, run_agent) or did_run
            did_run = run_paid_question(engine, run_agent) or did_run
            if settings.lookout_x402_executor_id or settings.lookout_agent_signer_seed.get_secret_value():
                did_run = run_buyer_question(engine, settings) or did_run
        if args.once:
            break
        if not did_run:
            time.sleep(2)


if __name__ == "__main__":
    main()
