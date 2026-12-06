from datetime import datetime, timedelta
import json
from pathlib import Path
import re
import shutil
import subprocess
from time import monotonic
from typing import Annotated

from eth_abi import encode
from eth_keys import keys
from eth_keys.constants import SECPK1_N
from eth_utils import keccak
from fastapi import HTTPException, Request
from pydantic import BaseModel, StringConstraints
from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import ens
from .agent_controls import change_controls, current_controls
from .agent_wallet_setup import WalletReceipt, agent_signer, signer_generation, wallet_artifact
from .marketplace import confirmed_profile
from .paid_question_buy import draft_for
from .paid_questions import ACCOUNT_ID, MIRROR, facilitator_support, paid_offer, remote_json, verify_payment_preference, verify_seller
from .store import AgentAccount, AgentPaymentSetup, AgentSignerRotation, AgentWalletSetup, AgentWithdrawalSetup, PendingExecutorIndex, SignalListing, new_id, now


class OwnerApproval(BaseModel):
    operation: str
    signature: Annotated[str, StringConstraints(pattern=r"^0x[0-9a-fA-F]{130}$")]


def contract_data(terms):
    return "0x" + wallet_artifact()["executor"] + encode(
        ["address", "address", "address", "uint256", "uint256", "uint256"],
        [terms[field] for field in ("account", "facilitator", "recipient", "cap", "budget", "expiry")],
    ).hex()


def runtime_configure(settings, payload):
    package = Path("/opt/lookout-bloxchain")
    if not package.is_dir():
        package = Path(__file__).resolve().parents[2] / "bloxchain-hedera"
    env = {"HEDERA_RPC_URL": settings.hedera_testnet_rpc_url}
    key = settings.lookout_hedera_broadcaster_key.get_secret_value()
    hosted_relay = (keys.PrivateKey(bytes.fromhex(key.removeprefix("0x"))).public_key.to_address()
                    if re.fullmatch(r"(?:0x)?[0-9a-fA-F]{64}", key) and 0 < int(key, 16) < SECPK1_N else None)
    if "signature" in payload and not payload["intent"].get("ownerBroadcasts"):
        if not hosted_relay:
            raise HTTPException(409, "The hosted relay is unavailable. Reopen setup to continue from your wallet.")
        env["LOOKOUT_HEDERA_BROADCASTER_KEY"] = key
    try:
        result = subprocess.run(
            [shutil.which("node") or "/usr/local/bin/node", str(package / "configure-paid-questions.mjs")],
            input=json.dumps({**payload, "hostedRelay": hosted_relay}), text=True, capture_output=True, timeout=32, check=True, env=env,
        )
        return json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        raise HTTPException(409, "Bloxchain could not confirm this configuration step. Reopen setup to check the chain before retrying.") from error


def executor_contract_id(address):
    contract = remote_json(f"{MIRROR}/contracts/{address}")
    identifier = contract["contract_id"]
    if contract.get("deleted") or contract["evm_address"].lower() != address.lower() or not ACCOUNT_ID.fullmatch(identifier):
        raise ValueError("The Hedera executor address could not be verified.")
    return identifier


def watch_executor_index(db, row):
    stamp = now()
    insert = postgres_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
    values = {"executor": row.executor, "next_attempt": stamp, "expires_at": stamp + timedelta(hours=1)}
    db.execute(insert(PendingExecutorIndex).values(agent_id=row.agent_id, **values)
               .on_conflict_do_update(index_elements=["agent_id"], set_=values))


def index_pending_executor(engine, settings):
    stamp = now()
    with Session(engine) as db, db.begin():
        db.execute(delete(PendingExecutorIndex).where(PendingExecutorIndex.expires_at <= stamp))
        pending = db.scalar(select(PendingExecutorIndex).where(PendingExecutorIndex.next_attempt <= stamp)
                            .order_by(PendingExecutorIndex.next_attempt).limit(1))
        if not pending:
            return False
        agent_id, target = pending.agent_id, pending.executor
        # Let the database compare the timestamps. SQLite loads them without a timezone.
        lease = db.execute(update(PendingExecutorIndex).where(
            PendingExecutorIndex.agent_id == agent_id, PendingExecutorIndex.executor == target,
            PendingExecutorIndex.next_attempt <= stamp,
        ).values(next_attempt=stamp + timedelta(seconds=30)).execution_options(synchronize_session=False)).rowcount
        account = db.get(AgentAccount, agent_id)
        address = account.address if account and account.chain_id == 296 else None
    if not lease or not address:
        return False
    chain = ens.Sepolia(settings.hedera_testnet_rpc_url)
    try:
        broadcasters, = chain.call(address, ens.calldata("getBroadcasters()", []), ["address[]"])
        if target.lower() not in {item.lower() for item in broadcasters}:
            return False
        executor_id = executor_contract_id(target)
    except (ens.ChainUnavailable, ens.NameUnavailable, OSError, ValueError, KeyError, TypeError, AttributeError):
        return False
    with Session(engine) as db, db.begin():
        db.execute(update(AgentPaymentSetup).where(AgentPaymentSetup.agent_id == agent_id, AgentPaymentSetup.executor == target,
                                                  AgentPaymentSetup.executor_id.is_(None)).values(executor_id=executor_id))
        db.execute(delete(PendingExecutorIndex).where(PendingExecutorIndex.agent_id == agent_id, PendingExecutorIndex.executor == target))
    return True


def payment_status(app, db, agent_id):
    settings = app.state.settings
    setup = db.get(AgentPaymentSetup, agent_id)
    draft = draft_for(db, agent_id)
    if not setup:
        status = "legacy" if settings.lookout_x402_executor_id else "draft" if draft else "off"
        return {"state": status}
    data = {"state": "configuring", "executor_id": setup.executor_id, "executor_address": setup.executor,
            "bound_policy_id": setup.draft_id}
    if not draft or setup.draft_id != draft.id:
        return {**data, "state": "draft_changed"}
    if datetime.fromisoformat(draft.terms["expires_at"]) <= now():
        return {**data, "state": "expired"}
    if not setup.executor_id:
        return data
    chain = app.state.ens_account_networks[296]
    account = db.get(AgentAccount, agent_id)
    if not account:
        return data
    try:
        revoked, = chain.call(setup.executor, ens.calldata("revoked()", []), ["bool"])
        if revoked:
            return {**data, "state": "revoked"}
        spent, = chain.call(setup.executor, ens.calldata("spent()", []), ["uint256"])
        broadcasters, = chain.call(account.address, ens.calldata("getBroadcasters()", []), ["address[]"])
        role, = chain.call(account.address, ens.calldata("hasRole(bytes32,address)", ["bytes32", "address"],
                                                         keccak(text="LOOKOUT_PAID_QUESTION_AGENT"), account.signer_address), ["bool"])
        _, admitted = facilitator_support(int(monotonic()) // 60, settings.lookout_x402_facilitator_url)
    except (ens.ChainUnavailable, ens.NameUnavailable, ValueError, OSError, KeyError, StopIteration, TypeError):
        return {**data, "state": "check_unavailable"}
    data["spent_tinybar"] = str(spent)
    if not role or setup.executor.lower() not in {address.lower() for address in broadcasters}:
        return {**data, "state": "revoked"}
    if setup.executor_id not in admitted:
        return {**data, "state": "awaiting_admission"}
    controls = current_controls(db, agent_id)
    if controls["spending_suspended"] or controls["paused"]:
        return {**data, "state": "suspended"}
    return {**data, "state": "active"}


def install_agent_payment_setup(app, DB, User, require_agent):
    def rotation_config(db, agent_id, state):
        account = db.get(AgentAccount, agent_id)
        wallet = db.get(AgentWalletSetup, agent_id)
        payment = db.get(AgentPaymentSetup, agent_id)
        if not account or account.chain_id != 296 or not wallet or not payment or not payment.executor:
            raise HTTPException(409, "Activate governed paid-question signing before rotating its signer.")
        settings = app.state.settings
        signer = agent_signer(settings, agent_id, state.generation).public_key.to_address()
        replacement = agent_signer(settings, agent_id, state.generation + 1).public_key.to_address()
        if signer != account.signer_address:
            raise HTTPException(409, "The active signer does not match the current governed account.")
        return account, {"account": account.address, "owner": wallet.wallet_owner, "signer": signer, "rotateTo": replacement}

    def rotation_state(db, agent_id):
        return db.scalar(select(AgentSignerRotation).where(AgentSignerRotation.agent_id == agent_id).with_for_update())

    def complete_rotation(db, state, account, replacement):
        account.signer_address = replacement
        state.generation += 1
        state.intent = None
        db.commit()

    @app.post("/v1/agents/{agent_id}/wallet/signer/prepare")
    def prepare_rotation(agent_id: str, db: DB, user: User):
        require_agent(db, agent_id, user)
        state = rotation_state(db, agent_id)
        if state is None:
            state = AgentSignerRotation(agent_id=agent_id, generation=1)
            db.add(state)
        settings = app.state.settings
        account, config = rotation_config(db, agent_id, state)
        result = runtime_configure(settings, config)
        if result.get("rotated"):
            if not state.intent:
                raise HTTPException(409, "The on-chain signer changed outside this request.")
            complete_rotation(db, state, account, config["rotateTo"])
            return {"rotated": True}
        if "typed" not in result:
            return {"owner": config["owner"], **result}
        operation = new_id()
        state.intent = {**result, "id": operation}
        try:
            db.commit()
        except IntegrityError as error:
            raise HTTPException(409, "Signer rotation was prepared in another session. Reopen setup.") from error
        return {"owner": config["owner"], "operation": operation, "typed": result["typed"]}

    @app.post("/v1/agents/{agent_id}/wallet/signer/approve")
    def approve_rotation(agent_id: str, body: OwnerApproval, db: DB, user: User):
        require_agent(db, agent_id, user)
        state = rotation_state(db, agent_id)
        if not state or not state.intent or state.intent["id"] != body.operation:
            raise HTTPException(409, "This signer rotation changed. Prepare the current request again.")
        account, config = rotation_config(db, agent_id, state)
        generation, intent = state.generation, state.intent
        change_controls(db, agent_id, "suspend_spending")
        db.commit()
        result = runtime_configure(app.state.settings, {**config, "intent": intent, "signature": body.signature})
        if "walletTransaction" in result:
            return result
        if not result.get("rotated"):
            raise HTTPException(409, "Bloxchain has not confirmed the new signer. Reopen setup to reconcile.")
        state = rotation_state(db, agent_id)
        if state.generation == generation:
            complete_rotation(db, state, account, config["rotateTo"])
        return {"rotated": True, "transaction": result["transaction"]}

    def withdrawal_config(db, agent_id):
        account = db.get(AgentAccount, agent_id)
        wallet = db.get(AgentWalletSetup, agent_id)
        if not account or account.chain_id != 296 or not wallet or not wallet.deployment_hash:
            raise HTTPException(409, "Withdrawals require an agent wallet you created and own on Hedera Testnet.")
        return {"account": account.address, "owner": wallet.wallet_owner, "ownerWithdrawals": True}

    @app.post("/v1/agents/{agent_id}/wallet/withdrawal/prepare")
    def prepare_withdrawal(agent_id: str, db: DB, user: User):
        require_agent(db, agent_id, user)
        settings = app.state.settings
        config = withdrawal_config(db, agent_id)
        result = runtime_configure(settings, config)
        if result.get("enabled"):
            row = db.get(AgentWithdrawalSetup, agent_id)
            if row:
                db.delete(row)
                db.commit()
            return {"enabled": True}
        if "typed" not in result:
            return {"owner": config["owner"], **result}
        operation = new_id()
        row = db.get(AgentWithdrawalSetup, agent_id)
        intent = {**result, "id": operation}
        if row:
            row.owner_intent = intent
        else:
            db.add(AgentWithdrawalSetup(agent_id=agent_id, owner_intent=intent))
        try:
            db.commit()
        except IntegrityError as error:
            raise HTTPException(409, "A permission request already exists. Try preparing it again.") from error
        return {"owner": config["owner"], "operation": operation, "typed": result["typed"]}

    @app.post("/v1/agents/{agent_id}/wallet/withdrawal/approve")
    def approve_withdrawal(agent_id: str, body: OwnerApproval, db: DB, user: User):
        require_agent(db, agent_id, user)
        config = withdrawal_config(db, agent_id)
        row = db.scalar(select(AgentWithdrawalSetup).where(AgentWithdrawalSetup.agent_id == agent_id).with_for_update())
        if not row or row.owner_intent["id"] != body.operation:
            raise HTTPException(409, "This permission request changed. Prepare it again before signing.")
        result = runtime_configure(app.state.settings, {**config, "intent": row.owner_intent, "signature": body.signature})
        if "walletTransaction" in result:
            return result
        db.delete(row)
        db.commit()
        return result

    def bindings(db, agent_id):
        account = db.get(AgentAccount, agent_id)
        wallet = db.get(AgentWalletSetup, agent_id)
        draft = draft_for(db, agent_id)
        if not account or not wallet or not wallet.deployment_hash or account.chain_id != 296:
            raise HTTPException(409, "Set up a governed wallet in chat before activating paid questions.")
        if not draft or datetime.fromisoformat(draft.terms["expires_at"]) <= now():
            raise HTTPException(409, "Set a paid-question policy with a future expiry first.")
        return account, wallet, draft

    def current_setup(db, draft, agent_id):
        row = db.get(AgentPaymentSetup, agent_id)
        if not row or row.draft_id != draft.id:
            raise HTTPException(409, "This setup does not match the current policy draft.")
        return row

    def lookup_support(settings):
        try:
            return facilitator_support(int(monotonic()) // 60, settings.lookout_x402_facilitator_url)
        except (OSError, ValueError, KeyError, StopIteration, TypeError) as error:
            raise HTTPException(503, "The Hedera x402 facilitator cannot be reached right now.") from error

    def required_address(url):
        try:
            address = remote_json(url)["evm_address"].lower()
            if not re.fullmatch(r"0x[0-9a-f]{40}", address) or address == ens.ZERO:
                raise ValueError
            return address
        except (OSError, ValueError, KeyError, AttributeError) as error:
            raise HTTPException(409, "The Hedera payment address could not be verified.") from error

    @app.post("/v1/agents/{agent_id}/wallet/x402/prepare")
    def prepare(agent_id: str, request: Request, db: DB, user: User):
        require_agent(db, agent_id, user)
        account, wallet, draft = bindings(db, agent_id)
        row = db.scalar(select(AgentPaymentSetup).where(AgentPaymentSetup.agent_id == agent_id).with_for_update())
        replacing = row is not None and row.draft_id != draft.id
        if replacing:
            if row.executor and not row.executor_id:
                raise HTTPException(409, "Finish the existing executor setup before replacing its policy. Restore its draft in chat first.")
            if row.executor:
                hedera = request.app.state.ens_account_networks[296]
                if int(hedera.rpc("eth_chainId"), 16) != 296:
                    raise HTTPException(503, "The wallet verifier is not connected to Hedera Testnet.")
                broadcasters, = hedera.call(account.address, ens.calldata("getBroadcasters()", []), ["address[]"])
                if row.executor in {address.lower() for address in broadcasters}:
                    raise HTTPException(409, "Revoke the current executor in Settings → Account & policy before activating this new policy.")
        if not row or replacing:
            terms = draft.terms
            recipient = ens.ZERO
            if name := terms.get("seller_name"):
                listing = db.scalar(select(SignalListing).where(SignalListing.name == name, SignalListing.published.is_(True)))
                offer = paid_offer(db, listing) if listing else None
                if not offer:
                    raise HTTPException(409, "This specialist has not opted into Hedera paid questions.")
                profile = confirmed_profile(request, request.app.state.sepolia, listing)
                recipient = verify_seller(request, listing, offer.pay_to)
                verify_payment_preference(request.app.state.sepolia, listing.name, profile, recipient,
                                          hedera_only=bool(request.app.state.settings.lookout_x402_facilitator_url))
            fee_payer, _ = lookup_support(request.app.state.settings)
            facilitator = required_address(f"{MIRROR}/accounts/{fee_payer}")
            config = {"account": account.address, "facilitator": facilitator, "recipient": recipient,
                      "cap": terms["max_per_action_tinybar"], "budget": terms["budget_tinybar"],
                      "expiry": int(datetime.fromisoformat(terms["expires_at"]).timestamp())}
            if row:
                row.draft_id, row.deployment_config = draft.id, config
                row.executor = row.executor_id = row.deployment_hash = row.owner_intent = None
            else:
                row = AgentPaymentSetup(agent_id=agent_id, draft_id=draft.id, deployment_config=config)
                db.add(row)
            try:
                db.commit()
            except IntegrityError:
                db.rollback()
                row = current_setup(db, draft, agent_id)
        return {"owner": wallet.wallet_owner, "executor": row.executor, "deployment_hash": row.deployment_hash, "policy_id": draft.id,
                "data": contract_data(row.deployment_config) if not row.executor else None, "terms": draft.terms}

    @app.post("/v1/agents/{agent_id}/wallet/x402/confirm")
    def confirm(agent_id: str, body: WalletReceipt, request: Request, db: DB, user: User):
        require_agent(db, agent_id, user)
        _, wallet, draft = bindings(db, agent_id)
        row = current_setup(db, draft, agent_id)
        if row.executor:
            if row.deployment_hash != body.transaction:
                raise HTTPException(409, "Continue with the executor already bound to this agent.")
            return {"executor": row.executor}
        hedera = request.app.state.ens_account_networks[296]
        if int(hedera.rpc("eth_chainId"), 16) != 296:
            raise HTTPException(503, "The executor verifier is not connected to Hedera Testnet.")
        transaction = hedera.rpc("eth_getTransactionByHash", body.transaction)
        receipt = hedera.rpc("eth_getTransactionReceipt", body.transaction)
        if not transaction or not receipt:
            return {"pending": True}
        address = receipt.get("contractAddress") or ""
        if (receipt.get("status") != "0x1" or not re.fullmatch(r"0x[0-9a-fA-F]{40}", address)
                or transaction.get("to") or transaction.get("from", "").lower() != wallet.wallet_owner
                or transaction.get("input", "").lower() != contract_data(row.deployment_config)):
            raise HTTPException(409, "That receipt does not deploy this agent’s approved payment executor.")
        row.executor, row.deployment_hash = address.lower(), body.transaction
        try:
            db.commit()
        except IntegrityError as error:
            db.rollback()
            raise HTTPException(409, "That executor is already attached to an agent.") from error
        return {"executor": row.executor}

    def configuration_input(db, agent_id, settings):
        account, wallet, draft = bindings(db, agent_id)
        row = current_setup(db, draft, agent_id)
        if not row.executor:
            raise HTTPException(409, "Deploy and verify this agent’s payment executor first.")
        signer = agent_signer(settings, agent_id, signer_generation(db, agent_id)).public_key.to_address()
        if signer != account.signer_address:
            raise HTTPException(409, "The attached signer cannot be used for this setup.")
        return row, {"owner": wallet.wallet_owner, "signer": signer, "account": account.address, "executor": row.executor}

    @app.post("/v1/agents/{agent_id}/wallet/x402/next")
    def next_step(agent_id: str, request: Request, db: DB, user: User):
        require_agent(db, agent_id, user)
        settings = request.app.state.settings
        row, payload = configuration_input(db, agent_id, settings)
        result = runtime_configure(settings, payload)
        if row.executor_id and not result.get("broadcasterReady"):
            raise HTTPException(409, "The previous executor is no longer active. Draft a new policy to deploy its replacement.")
        if "typed" in result:
            operation = new_id()
            row.owner_intent = {**result, "id": operation}
            db.commit()
            return {"operation": operation, "kind": result["kind"], "typed": result["typed"]}
        if result.get("broadcasterReady"):
            try:
                executor_id = executor_contract_id(row.executor)
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                watch_executor_index(db, row)
                db.commit()
                return {"indexing": True}
            row.executor_id = executor_id
            db.commit()
            try:
                _, admitted = lookup_support(settings)
            except HTTPException:
                return {"executorId": executor_id, "admissionUnavailable": True}
            return {"executorId": executor_id, "admitted": executor_id in admitted}
        return result

    @app.post("/v1/agents/{agent_id}/wallet/x402/approve")
    def approve(agent_id: str, body: OwnerApproval, request: Request, db: DB, user: User):
        require_agent(db, agent_id, user)
        settings = request.app.state.settings
        row, payload = configuration_input(db, agent_id, settings)
        intent = row.owner_intent
        if not intent or intent["id"] != body.operation:
            raise HTTPException(409, "Load the current on-chain step before signing it.")
        if intent["kind"] == "Broadcaster":
            watch_executor_index(db, row)
            db.commit()
        return runtime_configure(settings, {**payload, "intent": intent, "signature": body.signature})
