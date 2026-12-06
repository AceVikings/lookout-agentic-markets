from functools import lru_cache
from hashlib import sha256
from hmac import digest
import json
from pathlib import Path
import re
from typing import Annotated

from eth_abi import encode
from eth_keys import keys
from eth_keys.constants import SECPK1_N
from fastapi import HTTPException, Request
from pydantic import BaseModel, StringConstraints
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from . import ens
from .marketplace import Address, Hash, signed_by
from .store import Agent, AgentAccount, AgentSignerRotation, AgentWalletSetup


class WalletChoice(BaseModel):
    owner: Address
    recovery: Address


class WalletProof(WalletChoice):
    signature: Annotated[str, StringConstraints(pattern=r"^0x[0-9a-fA-F]{130}$")]


class WalletReceipt(BaseModel):
    transaction: Hash


@lru_cache(maxsize=1)
def proxy_artifact():
    artifact = wallet_artifact()
    return artifact["bytecode"], artifact["implementation"].lower(), artifact["broadcaster"].lower()


@lru_cache(maxsize=1)
def wallet_artifact():
    return json.loads(Path(__file__).with_name("agent-wallet-proxy.json").read_text())


def agent_signer(settings, agent_id, generation=1):
    seed = settings.lookout_agent_signer_seed.get_secret_value()
    if not re.fullmatch(r"[0-9a-fA-F]{64}", seed):
        raise HTTPException(503, "Self-serve governed wallets are not configured yet.")
    material = digest(bytes.fromhex(seed), f"lookout/hedera-testnet/signer/v{generation}/{agent_id}".encode(), sha256)
    return keys.PrivateKey((int.from_bytes(material, "big") % (SECPK1_N - 1) + 1).to_bytes(32, "big"))


def signer_generation(db, agent_id):
    state = db.get(AgentSignerRotation, agent_id)
    return state.generation if state else 1


def deployment_data(recovery, broadcaster=None):
    bytecode, implementation, legacy_broadcaster = proxy_artifact()
    return "0x" + bytecode + encode(["address"] * 3, [implementation, broadcaster or legacy_broadcaster, recovery]).hex()


def install_agent_wallet_setup(app, DB, User, require_agent):
    def chain(request):
        return request.app.state.ens_account_networks[296]

    def challenge_text(request, agent_id, user, choice):
        broadcaster = proxy_artifact()[2]
        if ens.ZERO in (choice.owner, choice.recovery) or broadcaster in (choice.owner, choice.recovery):
            raise HTTPException(422, "Choose owner and recovery addresses you control, separate from the legacy relay.")
        return (f"Set up a governed Lookout agent wallet on Hedera Testnet.\n\n"
                f"Origin: {request.app.state.settings.frontend_origin}\nWorkspace: {user}\nAgent: {agent_id}"
                f"\nOwner: {choice.owner}\nRecovery: {choice.recovery}\nConfiguration broadcaster: {choice.owner}")

    @app.get("/v1/agent-wallets")
    def workspace_wallets(db: DB, user: User):
        rows = db.execute(select(Agent.id, AgentAccount.address, AgentWalletSetup.wallet_owner)
                          .outerjoin(AgentAccount, AgentAccount.agent_id == Agent.id)
                          .outerjoin(AgentWalletSetup, AgentWalletSetup.agent_id == Agent.id)
                          .where(Agent.owner == user).order_by(Agent.created_at, Agent.id))
        return [{"agent_id": agent_id, "address": address, "setup_owner": owner if not address else None}
                for agent_id, address, owner in rows]

    @app.get("/v1/agents/{agent_id}/wallet/setup")
    def setup_status(agent_id: str, db: DB, user: User):
        require_agent(db, agent_id, user)
        account = db.get(AgentAccount, agent_id)
        if account:
            return {"address": account.address}
        setup = db.get(AgentWalletSetup, agent_id)
        return {"owner": setup.wallet_owner, "recovery": setup.recovery, "deployment_hash": setup.deployment_hash} if setup else {}

    @app.post("/v1/agents/{agent_id}/wallet/setup/challenge")
    def challenge(agent_id: str, body: WalletChoice, request: Request, db: DB, user: User):
        require_agent(db, agent_id, user)
        agent_signer(request.app.state.settings, agent_id)
        return {"message": challenge_text(request, agent_id, user, body)}

    @app.post("/v1/agents/{agent_id}/wallet/setup/prepare")
    def prepare(agent_id: str, body: WalletProof, request: Request, db: DB, user: User):
        require_agent(db, agent_id, user)
        signer = agent_signer(request.app.state.settings, agent_id, signer_generation(db, agent_id)).public_key.to_address()
        if not signed_by(challenge_text(request, agent_id, user, body), body.signature, body.owner):
            raise HTTPException(403, "Sign with the wallet that will own this agent account.")
        existing = db.get(AgentAccount, agent_id)
        if existing:
            return {"address": existing.address}
        setup = db.get(AgentWalletSetup, agent_id)
        if not setup:
            setup = AgentWalletSetup(agent_id=agent_id, wallet_owner=body.owner, recovery=body.recovery)
            db.add(setup)
            try:
                db.commit()
            except IntegrityError:
                db.rollback()
                setup = db.get(AgentWalletSetup, agent_id)
                if not setup:
                    raise
        if (setup.wallet_owner, setup.recovery) != (body.owner, body.recovery):
            raise HTTPException(409, "Resume this wallet with the owner and recovery addresses chosen at setup.")
        return {"deployment_hash": setup.deployment_hash, "signer": signer,
                "data": deployment_data(body.recovery, body.owner)}

    @app.post("/v1/agents/{agent_id}/wallet/setup/confirm")
    def confirm(agent_id: str, body: WalletReceipt, request: Request, db: DB, user: User):
        require_agent(db, agent_id, user)
        signer = agent_signer(request.app.state.settings, agent_id, signer_generation(db, agent_id)).public_key.to_address()
        setup = db.get(AgentWalletSetup, agent_id)
        if not setup or (setup.deployment_hash and setup.deployment_hash != body.transaction):
            raise HTTPException(409, "Resume the original agent wallet deployment.")
        existing = db.get(AgentAccount, agent_id)
        if existing:
            return {"address": existing.address, "stage": 3}
        hedera = chain(request)
        if int(hedera.rpc("eth_chainId"), 16) != 296:
            raise HTTPException(503, "The wallet verifier is not connected to Hedera Testnet.")
        transaction = hedera.rpc("eth_getTransactionByHash", body.transaction)
        receipt = hedera.rpc("eth_getTransactionReceipt", body.transaction)
        if not transaction or not receipt:
            return {"pending": True}
        address = receipt.get("contractAddress")
        tx_data = transaction.get("input", "").lower()
        # Keep accepting deployments sent before the owner became the initial broadcaster.
        initial_broadcaster = {deployment_data(setup.recovery, setup.wallet_owner): setup.wallet_owner,
                               deployment_data(setup.recovery): proxy_artifact()[2]}.get(tx_data)
        if (receipt.get("status") != "0x1" or not isinstance(address, str)
                or not re.fullmatch(r"0x[0-9a-fA-F]{40}", address) or transaction.get("to")
                or transaction.get("from", "").lower() != setup.wallet_owner
                or initial_broadcaster is None):
            raise HTTPException(409, "That receipt does not deploy this wallet’s governed account.")
        address = address.lower()
        stage, = hedera.call(address, ens.calldata("setupStage()", []), ["uint8"])
        if not 0 <= stage <= 3:
            raise HTTPException(409, "Invalid governed wallet setup stage.")
        setup.deployment_hash = body.transaction
        if stage == 3:
            for method, expected in (("owner()", setup.wallet_owner), ("getRecovery()", setup.recovery),
                                     ("implementation()", proxy_artifact()[1])):
                actual, = hedera.call(address, ens.calldata(method, []), ["address"])
                if actual.lower() != expected:
                    raise HTTPException(409, "The deployed account's governance does not match this setup.")
            broadcasters, = hedera.call(address, ens.calldata("getBroadcasters()", []), ["address[]"])
            if tuple(a.lower() for a in broadcasters) != (initial_broadcaster,):
                raise HTTPException(409, "The deployed account has a different broadcaster configuration.")
            db.add(AgentAccount(agent_id=agent_id, chain_id=296, address=address, signer_address=signer))
        try:
            db.commit()
        except IntegrityError as error:
            db.rollback()
            existing = db.get(AgentAccount, agent_id)
            if existing and existing.address == address:
                return {"address": address, "stage": 3}
            raise HTTPException(409, "This deployment is already attached to an agent.") from error
        return {"address": address, "stage": stage}
