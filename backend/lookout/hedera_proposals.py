"""One-time workspace approval for bounded, Bloxchain-governed testnet execution."""

import json
import re
import subprocess
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated, Literal

from eth_abi import decode
from eth_abi.exceptions import DecodingError
from eth_utils import keccak
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import literal, or_, select, update
from sqlalchemy.orm import Session

from .ens import ChainUnavailable, NameUnavailable, Sepolia
from .hedera_market import CHAIN_ID
from .store import AgentAccount, AgentUpdate, HederaProposal, HederaProposalBinding, now
from .telegram import enqueue_notice


DEPOSIT_TINYBAR = 1_000_000
RUNNER = "/opt/lookout-bloxchain/agent-vault.mjs"
TX_HASH = re.compile(r"0x[0-9a-fA-F]{64}")
ADDRESS = re.compile(r"0x[0-9a-fA-F]{40}")
TRANSACTION_EVENT = "0x" + keccak(text="TransactionEvent(uint256,bytes4,uint8,address,address,bytes32,bytes32)").hex()
DEPOSIT_EVENT = "0x" + keccak(text="Deposited(address,uint256,uint256)").hex()
DEPOSIT_OPERATION = keccak(text="LOOKOUT_HBAR_DEPOSIT")
Action = Literal["bloxchain_deposit", "swap", "lending", "staking", "liquidity", "prediction_market", "other"]


class ProposalDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Action
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=110)]
    rationale: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
    amount_tinybar: Annotated[int, Field(strict=True, gt=0, le=2**53 - 1)] | None = None


class ProposalView(ProposalDecision):
    id: str
    status: str
    account: str | None
    tx_hash: str | None
    expires_at: datetime


@dataclass(frozen=True)
class ExecutionTarget:
    address: str
    signer_address: str
    vault: str


def compatible_account(db, settings, agent_id):
    if not settings.lookout_hedera_vault_manifest:
        return None
    account = db.get(AgentAccount, agent_id)
    if not account or account.chain_id != CHAIN_ID:
        return None
    try:
        manifest = json.loads(Path(settings.lookout_hedera_vault_manifest).read_text())
        if (manifest["verified"] is True and manifest["chainId"] == CHAIN_ID
                and manifest["account"].lower() == account.address.lower()
                and manifest["signer"].lower() == account.signer_address.lower()
                and ADDRESS.fullmatch(manifest["vault"])):
            return ExecutionTarget(account.address.lower(), account.signer_address.lower(), manifest["vault"].lower())
    except (OSError, KeyError, TypeError, ValueError, AttributeError):
        pass
    return None


def bound_target(db, item, settings):
    binding = db.get(HederaProposalBinding, item.id)
    account = compatible_account(db, settings, item.agent_id)
    if binding and account and (account.address, account.signer_address, account.vault) == (
        item.account, binding.signer, binding.vault,
    ):
        return account
    return None


def proposal_view(item):
    result = {key: getattr(item, key) for key in ProposalView.model_fields}
    result["expires_at"] = item.expires_at.replace(tzinfo=timezone.utc)
    return result


def record_proposal(db, settings, owner, agent_id, run_id, decision):
    current = now()
    duplicate = db.scalar(select(HederaProposal.id).where(
        HederaProposal.agent_id == agent_id, HederaProposal.action == decision.action,
        or_(HederaProposal.status.in_(("queued", "executing", "review")),
            HederaProposal.status.in_(("proposed", "research_only")) & (HederaProposal.expires_at > current)),
    ).limit(1))
    if duplicate:
        return
    executable = decision.action == "bloxchain_deposit" and decision.amount_tinybar == DEPOSIT_TINYBAR
    account = compatible_account(db, settings, agent_id) if executable else None
    item = HederaProposal(
        id=run_id, agent_id=agent_id, owner=owner, **decision.model_dump(),
        account=account.address if account else None, status="proposed" if account else "research_only",
        expires_at=current + timedelta(minutes=20),
    )
    db.add(item)
    if account:
        db.add(HederaProposalBinding(proposal_id=item.id, vault=account.vault, signer=account.signer_address))
    db.add(AgentUpdate(agent_id=agent_id, kind="hedera_proposal", text=decision.title, response=run_id))
    if account:
        enqueue_notice(db, owner, agent_id, f"proposal:{run_id}", "A Hedera Testnet deposit is ready for your approval.")


def install_proposals(app, DB, User, require_agent):
    @app.post("/v1/agents/{agent_id}/hedera-proposals/{proposal_id}/{action}", response_model=ProposalView)
    def decide(agent_id: str, proposal_id: str, action: Literal["approve", "decline"], db: DB, user: User):
        require_agent(db, agent_id, user)
        item = db.scalar(select(HederaProposal).where(
            HederaProposal.id == proposal_id, HederaProposal.agent_id == agent_id, HederaProposal.owner == user,
        ))
        if item is None:
            raise HTTPException(404, "Transaction proposal not found.")
        state = "queued" if action == "approve" else "declined"
        if item.status == state or (action == "approve" and item.status in ("executing", "confirmed", "review", "reverted")):
            return proposal_view(item)
        allowed = ("proposed",) if action == "approve" else ("proposed", "research_only")
        if action == "approve":
            from .agent_controls import require_can_spend

            require_can_spend(db, agent_id)
            account = bound_target(db, item, app.state.settings)
            if (item.action != "bloxchain_deposit" or item.amount_tinybar != DEPOSIT_TINYBAR
                    or not account or account.address != item.account):
                raise HTTPException(409, "This action has no configured Bloxchain execution path.")
        changed = db.execute(update(HederaProposal).where(
            HederaProposal.id == proposal_id, HederaProposal.status.in_(allowed), HederaProposal.expires_at > now(),
        ).values(status=state).execution_options(synchronize_session=False)).rowcount
        if not changed:
            raise HTTPException(409, "This proposal is no longer awaiting a decision.")
        db.commit()
        db.refresh(item)
        return proposal_view(item)


def run_deposit(settings, item, account, directory):
    """Invoke the pinned runner with only the two delegated testnet credentials."""
    rpc = Sepolia(settings.hedera_testnet_rpc_url)
    if int(rpc.rpc("eth_chainId"), 16) != CHAIN_ID:
        raise ValueError("Expected Hedera Testnet")
    block = int(rpc.rpc("eth_blockNumber"), 16)
    decision = directory / "decision.json"
    decision.write_text(json.dumps({
        "action": "deposit", "reason": item.rationale, "observedBlock": block,
    }))
    completed = subprocess.run(
        ["/usr/local/bin/node", RUNNER, "deposit", "--decision", str(decision)],
        env={
            "HEDERA_RPC_URL": settings.hedera_testnet_rpc_url,
            "TEST_BROADCASTER_PRIVATE_KEY": settings.lookout_hedera_broadcaster_key.get_secret_value(),
            "LOOKOUT_TEST_AGENT_PRIVATE_KEY": settings.lookout_hedera_delegated_key.get_secret_value(),
            "LOOKOUT_HEDERA_VAULT_MANIFEST": settings.lookout_hedera_vault_manifest,
            "LOOKOUT_EXPECTED_HEDERA_ACCOUNT": item.account,
            "LOOKOUT_EXPECTED_HEDERA_SIGNER": account.signer_address,
            "LOOKOUT_EXPECTED_HEDERA_VAULT": account.vault,
            "LOOKOUT_HEDERA_BROADCAST_JOURNAL": str(directory / "broadcast"),
        },
        check=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=65,
    )
    evidence = json.loads(completed.stdout.splitlines()[-1])
    tx_hash = evidence["depositTx"]
    if (not TX_HASH.fullmatch(tx_hash) or tx_hash.lower() != (journal_hash(directory) or "").lower()
            or evidence["chainId"] != CHAIN_ID
            or evidence["account"].lower() != item.account.lower()
            or int(evidence["verifiedVaultIncrease"]) != DEPOSIT_TINYBAR):
        raise ValueError("Runner did not confirm the approved deposit")
    return tx_hash


def _address_topic(address):
    return "0x" + ("00" * 12) + address[2:].lower()


def receipt_outcome(receipt, tx_hash, target):
    if not isinstance(receipt, dict) or (receipt.get("transactionHash") or "").lower() != tx_hash.lower():
        return "review"
    if (receipt.get("to") or "").lower() != target.address or not receipt.get("blockHash"):
        return "review"
    if receipt.get("status") == "0x0":
        return "reverted"
    if receipt.get("status") != "0x1":
        return "review"
    executed, deposited = False, False
    for entry in receipt.get("logs") or ():
        address = (entry.get("address") or "").lower()
        topics = [topic.lower() for topic in entry.get("topics") or ()]
        if (address == target.address and len(topics) == 4 and topics[0] == TRANSACTION_EVENT
                and topics[3] == _address_topic(target.signer_address)):
            status, recipient, operation, _ = decode(
                ["uint8", "address", "bytes32", "bytes32"], bytes.fromhex(entry["data"][2:]),
            )
            executed |= (status == 5 and recipient == target.vault and operation == DEPOSIT_OPERATION)
        if address == target.vault and topics == [DEPOSIT_EVENT, _address_topic(target.address)]:
            amount, total = decode(["uint256", "uint256"], bytes.fromhex(entry["data"][2:]))
            deposited |= (amount == DEPOSIT_TINYBAR and total >= amount)
    return "confirmed" if executed and deposited else "review"


def reconcile_deposit(settings, tx_hash, target):
    rpc = Sepolia(settings.hedera_testnet_rpc_url)
    if int(rpc.rpc("eth_chainId"), 16) != CHAIN_ID:
        raise ValueError("Expected Hedera Testnet")
    return receipt_outcome(rpc.rpc("eth_getTransactionReceipt", tx_hash), tx_hash, target)


def process_proposal(engine, settings, execute=run_deposit, *, evidence_root=Path("/data/hedera-executions"),
                     reconcile=reconcile_deposit):
    can_broadcast = bool(settings.lookout_hedera_vault_manifest and settings.lookout_hedera_broadcaster_key.get_secret_value()
                         and settings.lookout_hedera_delegated_key.get_secret_value())
    with Session(engine, expire_on_commit=False) as db, db.begin():
        current = now()
        item = db.scalar(select(HederaProposal).where(or_(
            (HederaProposal.status == "queued") & (literal(can_broadcast) | (HederaProposal.expires_at <= current)),
            (HederaProposal.status == "executing") & (HederaProposal.started_at < current - timedelta(minutes=3)),
            (HederaProposal.status == "review") & HederaProposal.tx_hash.is_not(None)
            & (HederaProposal.started_at < current - timedelta(minutes=1))
            & (HederaProposal.created_at > current - timedelta(hours=24)),
        )).order_by((HederaProposal.status == "queued").desc(), HederaProposal.created_at).limit(1))
        if item is None:
            return False
        previous = item.status
        recover = previous != "queued"
        if not db.execute(update(HederaProposal).where(
            HederaProposal.id == item.id, HederaProposal.status == previous,
            HederaProposal.started_at.is_(None) if item.started_at is None else HederaProposal.started_at == item.started_at,
        ).values(status="executing", started_at=current).execution_options(synchronize_session=False)).rowcount:
            return False
        if recover:
            binding = db.get(HederaProposalBinding, item.id)
            account = ExecutionTarget(item.account, binding.signer, binding.vault) if binding and item.account else None
        else:
            from .agent_controls import can_spend

            account = bound_target(db, item, settings) if can_spend(db, item.agent_id) else None
    directory = evidence_root / item.id
    state, tx_hash = "review", None
    try:
        if recover:
            tx_hash = item.tx_hash or journal_hash(directory)
            if tx_hash and account:
                state = reconcile(settings, tx_hash, account)
        elif (account is None or account.address != item.account or item.action != "bloxchain_deposit"
                or item.amount_tinybar != DEPOSIT_TINYBAR or item.expires_at.replace(tzinfo=now().tzinfo) <= now()):
            state = "unavailable"
        else:
            directory.mkdir(mode=0o700, parents=True, exist_ok=False)
            with Session(engine) as db:
                enabled = can_spend(db, item.agent_id)
            if enabled:
                tx_hash = execute(settings, item, account, directory)
                state = "confirmed"
            else:
                state = "unavailable"
    except (OSError, ValueError, KeyError, TypeError, AttributeError, DecodingError, subprocess.SubprocessError,
            ChainUnavailable, NameUnavailable):
        tx_hash = tx_hash or journal_hash(directory)
    with Session(engine) as db, db.begin():
        applied = db.execute(update(HederaProposal).where(
            HederaProposal.id == item.id, HederaProposal.status == "executing",
        ).values(status=state, tx_hash=tx_hash)).rowcount
        if not applied or (state == previous == "review" and tx_hash == item.tx_hash):
            return True
        text = {
            "confirmed": "The 0.01 HBAR deposit was confirmed through Bloxchain on Hedera Testnet.",
            "unavailable": "The approved Hedera deposit expired or its Bloxchain account is unavailable.",
            "review": "I couldn’t confirm the Hedera deposit. It needs review before any new submission.",
            "reverted": "The approved Hedera deposit reverted on chain.",
        }[state]
        if tx_hash:
            text += f" https://hashscan.io/testnet/transaction/{tx_hash}"
        db.add(AgentUpdate(agent_id=item.agent_id, kind="result", text=text))
        enqueue_notice(db, item.owner, item.agent_id, f"execution:{state}:{item.id}", text)
    return True


def journal_hash(directory):
    try:
        journal = (directory / "broadcast").read_text().strip()
        return journal if TX_HASH.fullmatch(journal) else None
    except OSError:
        return None
