import json
import re
from datetime import timedelta
from typing import Annotated, Literal
from uuid import NAMESPACE_URL, uuid5

from eth_abi import decode
from eth_keys import keys
from eth_keys.exceptions import BadSignature
from eth_utils.exceptions import ValidationError
from eth_utils import keccak
from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, HttpUrl, StringConstraints
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from . import ens, ens_accounts, registry, resolver_tools
from .agent_calls import LABEL, Question, namespace_name, queue_call
from .agent_reputation import PurchaseRating, already_rated, reputation_by_listing, save_paid_rating, verified_payer
from .agent_runtime import wake_agent
from .paid_questions import MIRROR, Ask, install_paid_questions, offer_view, paid_offer, question_id, remote_json
from .signal_a2a import agent_card, send_offer
from .signal_mcp import reply as mcp_reply
from .agent_controls import is_listed
from .store import AccountNamespace, Agent, AgentAccount, AgentUpdate, PaidAgentRequest, PaidQuestion, Run, SignalListing, SignalPurchase, find_signal_listings, new_id, now

Address = Annotated[str, StringConstraints(to_lower=True, pattern=r"^0x[0-9a-fA-F]{40}$")]
Hash = Annotated[str, StringConstraints(to_lower=True, pattern=r"^0x[0-9a-fA-F]{64}$")]
Identifier = Annotated[str, StringConstraints(pattern=r"^[0-9a-f-]{36}$")]


class AccountName(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, to_lower=True, max_length=75)]
    wallet: Address


class AccountProof(AccountName):
    signature: Annotated[str, StringConstraints(pattern=r"^0x[0-9a-fA-F]{130}$")]


def account_challenge(origin, user, name, wallet):
    return f"Link {name} to your Lookout account on Sepolia.\n\nOrigin: {origin}\nAccount: {user}\nWallet: {wallet}"


def signed_by(message, signature, wallet):
    payload = message.encode()
    digest = keccak(b"\x19Ethereum Signed Message:\n" + str(len(payload)).encode() + payload)
    value = bytes.fromhex(signature[2:])
    recovery = value[-1] - 27 if value[-1] in (27, 28) else value[-1]
    try:
        signer = keys.Signature(value[:-1] + bytes([recovery])).recover_public_key_from_msg_hash(digest)
        return signer.to_address() == wallet
    except (BadSignature, ValidationError):
        return False


class Publication(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, to_lower=True, max_length=253)]
    wallet: Address
    context: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    preview: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    price_wei: Annotated[str, StringConstraints(pattern=r"^(?:0|[1-9][0-9]{0,77})$")] = "0"
    run_id: Identifier | None = None
    signal: Annotated[str, StringConstraints(strip_whitespace=True, max_length=4000)] = ""
    source: HttpUrl | None = None


class Delegate(BaseModel):
    address: Address
    allowed: bool


class ConsentAccount(BaseModel):
    chain_id: Literal[11155111, 296]
    address: Address


class ConsentRequest(ConsentAccount):
    expires_at: int = Field(gt=0)


class ConsentProof(ConsentRequest):
    signature: Annotated[str, StringConstraints(pattern=r"^0x(?:[0-9a-fA-F]{2})+$", max_length=4098)]


class PaymentPreference(BaseModel):
    chain_id: int = Field(gt=0, lt=2**31)
    token: Address | None = None


class PaymentPreferences(BaseModel):
    preferences: list[PaymentPreference] = Field(min_length=1, max_length=16)
    hedera_recipient: Address | None = None


class Buy(BaseModel):
    agent_id: Identifier
    buyer: Address
    invocation_question: Question | None = None
    invocation_offer_id: Identifier | None = None
    expected_price_wei: Annotated[str, StringConstraints(pattern=r"^[1-9][0-9]{0,77}$")] | None = None


class Settlement(BaseModel):
    tx_hash: Hash


def publisher_url(request, listing):
    return f"{request.app.state.settings.frontend_origin.rstrip('/')}/discover?publisher={listing.id}"


def service_url(request, listing, path):
    origin = request.app.state.settings.public_api_origin.rstrip("/")
    return f"{origin}/v1/discover/{listing.id}/{path}" if origin else ""


A2A_CARD = "a2a/.well-known/agent-card.json"


def confirmed_profile(request, chain, listing, *, name=None, wallet=None):
    name = name or listing.name
    wallet = wallet or listing.wallet
    try:
        profile = chain.profile(name)
        owner = chain.owner(name)
    except ens.NameUnavailable as exc:
        raise HTTPException(409, "The registered Sepolia name and its payment records must resolve.") from exc
    if owner != wallet or profile["url"] != publisher_url(request, listing) or profile["recipient"] != wallet:
        raise HTTPException(409, "The current ENS owner, public endpoint, or payment address does not match this publication.")
    return profile


def public_listing(listing, *, hedera_only=False):
    return {
        "id": listing.id,
        "name": listing.name,
        "updated_at": listing.updated_at,
        "title": listing.offer["title"],
        "preview": listing.offer["preview"],
        "price_wei": "0" if hedera_only else listing.offer["price_wei"],
    }


def purchase_view(order):
    return {
        "id": order.id,
        "agent_id": order.agent_id,
        "created_at": order.created_at,
        **{key: order.snapshot[key] for key in ("publisher", "title", "price_wei", "recipient", "buyer")},
        "tx_hash": order.tx_hash,
        **({"invocation_question": order.snapshot["invocation"]["question"]} if "invocation" in order.snapshot else {}),
        **({key: order.snapshot[key] for key in ("signal", "source")} if order.tx_hash else {}),
    }


def install_marketplace(app: FastAPI, DB, User, require_agent):
    def chain_for(request):
        return request.app.state.sepolia

    @app.exception_handler(ens.ChainUnavailable)
    async def chain_error(_request, _error):
        return JSONResponse({"detail": "Sepolia is temporarily unavailable. Try again."}, status_code=503)

    @app.exception_handler(ens.NameUnavailable)
    async def resolver_error(_request, _error):
        return JSONResponse({"detail": "The ENS contract or record could not be read on Sepolia."}, status_code=409)

    @app.get("/v1/identity")
    def account_identity(db: DB, user: User):
        namespace = db.get(AccountNamespace, user)
        return {"name": namespace_name(namespace), "wallet": namespace.wallet} if namespace else None

    @app.post("/v1/identity/challenge")
    def namespace_challenge(body: AccountName, request: Request, user: User):
        if "--" in body.name or not re.fullmatch(rf"{LABEL}\.lookout\.eth", body.name) or body.wallet == ens.ZERO:
            raise HTTPException(422, "Enter your account subname under lookout.eth and connect its owner wallet.")
        return {"message": account_challenge(request.app.state.settings.frontend_origin, user, body.name, body.wallet)}

    @app.post("/v1/identity")
    def link_namespace(body: AccountProof, request: Request, db: DB, user: User):
        message = namespace_challenge(body, request, user)["message"]
        if not signed_by(message, body.signature, body.wallet):
            raise HTTPException(403, "The signature does not match this account and wallet.")
        chain = chain_for(request)
        if chain.owner(body.name) != body.wallet:
            raise HTTPException(409, "The connected wallet must own this account subname on Sepolia.")
        if chain.registry(body.name) == ens.ZERO or chain.resolver(body.name) == ens.ZERO:
            raise HTTPException(409, "This name needs a subname registry and a writable resolver.")
        namespace = db.get(AccountNamespace, user)
        if namespace is None:
            namespace = AccountNamespace(owner=user, name=body.name.split(".")[0], wallet=body.wallet)
            db.add(namespace)
        else:
            namespace.name = body.name.split(".")[0]
            namespace.wallet = body.wallet
        db.commit()
        return {"name": namespace_name(namespace), "wallet": namespace.wallet}

    @app.get("/v1/agents/{agent_id}/identity")
    def identity(agent_id: str, db: DB, user: User):
        require_agent(db, agent_id, user)
        listing = db.scalar(select(SignalListing).where(SignalListing.agent_id == agent_id))
        if listing is None:
            return None
        return {
            "id": listing.id, "name": listing.name, "wallet": listing.wallet,
            "published": listing.published, "offer": listing.pending or listing.offer,
            "pending_name": listing.pending.get("name") if listing.pending else None,
            "previous_names": listing.offer.get("previous_names", []),
        }

    @app.post("/v1/agents/{agent_id}/identity/prepare")
    def prepare(agent_id: str, body: Publication, request: Request, db: DB, user: User):
        require_agent(db, agent_id, user)
        if "--" in body.name or not re.fullmatch(rf"{LABEL}\.{LABEL}\.lookout\.eth", body.name):
            raise HTTPException(422, "Use a name such as research.yourname.lookout.eth.")
        if body.wallet == ens.ZERO:
            raise HTTPException(422, "Connect a Sepolia wallet.")
        if int(body.price_wei) >= 2**256:
            raise HTTPException(422, "The price exceeds the transaction value range.")
        chain = chain_for(request)
        label, parent = body.name.split(".", 1)
        namespace = db.get(AccountNamespace, user)
        if namespace is None or (namespace_name(namespace), namespace.wallet) != (parent, body.wallet):
            raise HTTPException(409, "Publish this agent under your linked account ENS name.")
        if chain.owner(parent) != body.wallet:
            raise HTTPException(409, "The connected wallet must still own the parent name on Sepolia.")
        owner = chain.owner(body.name)
        if owner not in (ens.ZERO, body.wallet):
            raise HTTPException(409, "This subname belongs to another wallet.")
        registration_tx = None
        create_resolver = False
        if owner == ens.ZERO:
            registry = chain.registry(parent)
            if registry == ens.ZERO:
                raise HTTPException(409, "Set up a subname registry for the parent on Sepolia, then retry.")
            resolver = resolver_tools.dedicated_resolver(chain, body.name, body.wallet)
            create_resolver = chain.rpc("eth_getCode", resolver, "latest") == "0x"
            expiry = chain.call(
                chain.registry(parent.split(".", 1)[1]),
                ens.calldata("getExpiry(uint256)", ["uint256"], int.from_bytes(keccak(text=parent.split(".")[0]))),
                ["uint64"],
            )[0]
            expiry = min(expiry, int((now() + timedelta(days=365)).timestamp()))
            registration = ens.calldata(
                "register(string,address,address,address,uint256,uint64)",
                ["string", "address", "address", "address", "uint256", "uint64"],
                label, body.wallet, ens.ZERO, resolver, (1 << 24) | (1 << 16) | (1 << 156), expiry,
            )
            registration_tx = {**ens.transaction(registry, registration), "label": "Registering subname…"}
        else:
            resolver = chain.resolver(body.name)
        if resolver == ens.ZERO:
            raise HTTPException(409, "Set up a Permissioned Resolver for this name on Sepolia first.")

        listing = db.scalar(select(SignalListing).where(SignalListing.agent_id == agent_id))
        conflicting = db.scalar(select(SignalListing).where(
            SignalListing.name == body.name, SignalListing.agent_id != agent_id,
        ))
        if conflicting:
            raise HTTPException(409, "This ENS name is already attached to another Lookout agent.")
        if listing and listing.published and listing.name != body.name and listing.name.split(".", 1)[1] == parent:
            raise HTTPException(409, "This agent already has a subname under your account.")
        signal, source = body.signal, str(body.source) if body.source else None
        if body.run_id:
            run = db.get(Run, body.run_id)
            if run is None or run.agent_id != agent_id or run.status != "succeeded":
                raise HTTPException(404, "Completed agent run not found.")
            source = run.payload["source"]
            rate = run.payload["rate_bps"] / 100
            signal = f"Observed HBAR lending rate of {rate:.2f}% APR ({run.created_at.isoformat()})."
        if not signal or not source:
            raise HTTPException(422, "Select a completed run or enter a signal with its source.")
        if listing is None:
            listing = SignalListing(id=new_id(), agent_id=agent_id, name=body.name, wallet=body.wallet, offer={})
            db.add(listing)
        listing.pending = {
            "name": body.name, "wallet": body.wallet,
            "title": body.title, "preview": body.preview, "price_wei": body.price_wei,
            "signal": signal, "source": source, "context": body.context,
        }

        dns = ens.dns_name(body.name)
        hedera_only = bool(request.app.state.settings.lookout_x402_facilitator_url)
        if hedera_only and body.price_wei != "0":
            raise HTTPException(422, "Publish the agent for discovery and set its paid-question price in Hedera Testnet HBAR.")
        payment_data = ens.SEPOLIA_ETH if body.price_wei != "0" else None
        if owner != ens.ZERO:
            (saved_preferences,) = chain.data_records(body.name, [ens.PAYMENT_KEY])
            if saved_preferences:
                payment_data = saved_preferences
                if hedera_only:
                    native_hbar = ens.evm_preference(296, None)
                    payment_data = native_hbar if native_hbar in (ens.payment_entries(saved_preferences) or ()) else b""
        writes = [
            ens.calldata("setText(bytes,string,string)", ["bytes", "string", "string"], dns, key, value)
            for key, value in (
                ("agent-context", body.context),
                ("agent-endpoint[web]", publisher_url(request, listing)),
                ("agent-endpoint[mcp]", service_url(request, listing, "mcp")),
                ("agent-endpoint[a2a]", service_url(request, listing, A2A_CARD)),
                (ens.REPUTATION_KEY, service_url(request, listing, "reputation")),
            )
        ]
        if payment_data is not None:
            writes.append(ens.calldata("setData(bytes,string,bytes)", ["bytes", "string", "bytes"], dns, ens.PAYMENT_KEY, payment_data))
        writes.append(ens.calldata("setAddress(bytes,uint256,bytes)", ["bytes", "uint256", "bytes"], dns,
                                   ens.COIN_TYPE, bytes.fromhex(body.wallet[2:])))
        if owner != ens.ZERO:
            writes.append(ens_accounts.index_record(body.name, ens_accounts.listed_chains(chain, body.name)))
        if create_resolver:
            records = {**resolver_tools.deploy_resolver(body.name, body.wallet, writes), "label": "Setting up agent resolver…"}
            transactions = [records, registration_tx]
        else:
            records = {**ens.transaction(resolver, ens.calldata("multicall(bytes[])", ["bytes[]"], writes)),
                       "label": "Publishing records…"}
            transactions = [registration_tx, records] if registration_tx else [records]
        # Simulate from the selected wallet before suggesting any transactions.
        try:
            for tx in transactions:
                chain.rpc("eth_call", {"to": tx["to"], "data": tx["data"], "from": body.wallet}, "latest")
        except ens.NameUnavailable as exc:
            raise HTTPException(409, "This wallet cannot register the subname or write to its resolver.") from exc
        try:
            db.commit()
        except IntegrityError as exc:
            raise HTTPException(409, "This ENS name is already attached to a Lookout agent.") from exc
        return {"transactions": transactions}

    @app.post("/v1/agents/{agent_id}/identity/confirm")
    def confirm(agent_id: str, request: Request, db: DB, user: User):
        require_agent(db, agent_id, user)
        listing = db.scalar(select(SignalListing).where(SignalListing.agent_id == agent_id).with_for_update())
        if listing is None:
            raise HTTPException(404, "Start publishing from the agent’s Identity tab.")
        if listing.pending:
            pending = dict(listing.pending)
            name = pending.pop("name", listing.name)
            wallet = pending.pop("wallet", listing.wallet)
            namespace = db.get(AccountNamespace, user)
            if namespace is None or (namespace_name(namespace), namespace.wallet) != (name.split(".", 1)[1], wallet):
                raise HTTPException(409, "Link your account ENS name before confirming this publication.")
            chain = chain_for(request)
            if chain.owner(namespace_name(namespace)) != wallet:
                raise HTTPException(409, "The connected wallet must still own the parent name on Sepolia.")
            profile = confirmed_profile(request, chain, listing, name=name, wallet=wallet)
            if profile["context"] != pending["context"]:
                raise HTTPException(409, "The latest description is still waiting for wallet confirmation.")
            previous_names = list(listing.offer.get("previous_names", []))
            if listing.published and listing.name != name:
                previous_names.append(listing.name)
            pending["previous_names"] = [old_name for old_name in dict.fromkeys(previous_names) if old_name != name]
            listing.name, listing.wallet = name, wallet
            listing.offer, listing.pending = pending, None
            listing.published = True
            listing.updated_at = now()
            try:
                db.commit()
            except IntegrityError as exc:
                raise HTTPException(409, "This ENS name is already attached to another Lookout agent.") from exc
        else:
            confirmed_profile(request, chain_for(request), listing)
        return public_listing(listing, hedera_only=bool(request.app.state.settings.lookout_x402_facilitator_url))

    @app.get("/v1/discover")
    def discover(request: Request, db: DB, q: Annotated[str, Query(max_length=100)] = ""):
        items = db.scalars(find_signal_listings(q, limit=30).where(is_listed(SignalListing.agent_id))).all()
        ratings = reputation_by_listing(db, [item.id for item in items])
        hedera_only = bool(request.app.state.settings.lookout_x402_facilitator_url)
        return [{**public_listing(item, hedera_only=hedera_only), "reputation": ratings.get(item.id)} for item in items]

    def published(db, listing_id):
        listing = db.get(SignalListing, listing_id)
        if listing is None or not listing.published or not db.scalar(select(is_listed(listing.agent_id))):
            raise HTTPException(404, "Publisher not found.")
        return listing

    def owned_publication(agent_id, db, user):
        require_agent(db, agent_id, user)
        listing = db.scalar(select(SignalListing).where(
            SignalListing.agent_id == agent_id, SignalListing.published.is_(True),
        ))
        if listing is None:
            raise HTTPException(404, "Publish the ENS identity before linking a registry.")
        return listing

    def clear_publication(chain, request, listing, name):
        if chain.owner(name) != listing.wallet:
            raise HTTPException(409, "The publisher wallet must still own this subname.")
        endpoint = chain.text_record(name, "agent-endpoint[web]")
        if not endpoint:
            return None
        if endpoint != publisher_url(request, listing):
            raise HTTPException(409, "This subname now points to a different publisher.")
        registry_id = chain.text_record(name, registry.AGENT_ID_KEY)
        keys = ["agent-context", "agent-endpoint[web]", "agent-endpoint[mcp]", "agent-endpoint[a2a]",
                registry.AGENT_ID_KEY, ens.REPUTATION_KEY]
        if registry_id and re.fullmatch(r"[0-9]{1,78}", registry_id):
            keys.append(registry.registration_key(registry_id))
        dns = ens.dns_name(name)
        calls = [ens.calldata("setText(bytes,string,string)", ["bytes", "string", "string"], dns, key, "")
                 for key in keys]
        calls.extend(
            ens.calldata("setData(bytes,string,bytes)", ["bytes", "string", "bytes"], dns, key, b"")
            for key in (ens.PAYMENT_KEY, ens_accounts.CHAINS_KEY, *(ens_accounts.account_key(network) for network in ens_accounts.SUPPORTED_CHAINS))
        )
        calls.append(ens.calldata("setAddress(bytes,uint256,bytes)", ["bytes", "uint256", "bytes"], dns, ens.COIN_TYPE, b""))
        tx = ens.transaction(chain.resolver(name), ens.calldata("multicall(bytes[])", ["bytes[]"], calls))
        chain.rpc("eth_call", {**tx, "from": listing.wallet}, "latest")
        return tx

    @app.post("/v1/agents/{agent_id}/identity/unpublish")
    def unpublish(agent_id: str, request: Request, db: DB, user: User):
        listing = owned_publication(agent_id, db, user)
        tx = clear_publication(chain_for(request), request, listing, listing.name)
        if tx is None:
            listing.published = False
            listing.pending = None
            db.commit()
        return {"transaction": tx}

    @app.post("/v1/agents/{agent_id}/identity/retire-old")
    def retire_old(agent_id: str, request: Request, db: DB, user: User):
        listing = owned_publication(agent_id, db, user)
        previous = listing.offer.get("previous_names", [])
        transactions = [clear_publication(chain_for(request), request, listing, name) for name in previous]
        transactions = [tx for tx in transactions if tx]
        if not transactions:
            listing.offer = {**listing.offer, "previous_names": []}
            db.commit()
        return {"transactions": transactions}

    def scoped_resolver(agent_id, request, db, user):
        listing = owned_publication(agent_id, db, user)
        chain = chain_for(request)
        confirmed_profile(request, chain, listing)
        resolver = chain.resolver(listing.name)
        if resolver != resolver_tools.dedicated_resolver(chain, listing.name, listing.wallet):
            raise HTTPException(409, "This name uses an existing resolver. Publish under a dedicated Lookout resolver to manage agent permissions here.")
        return listing, chain, resolver

    @app.get("/v1/agents/{agent_id}/identity/delegation")
    def delegation(agent_id: str, address: Address, request: Request, db: DB, user: User):
        _, chain, resolver = scoped_resolver(agent_id, request, db, user)
        return {"allowed": resolver_tools.scoped_writer(chain, resolver, address)}

    @app.post("/v1/agents/{agent_id}/identity/delegation")
    def delegate(agent_id: str, body: Delegate, request: Request, db: DB, user: User):
        listing, chain, resolver = scoped_resolver(agent_id, request, db, user)
        if body.address in (listing.wallet, ens.ZERO):
            raise HTTPException(422, "Enter a separate agent signer address.")
        tx = resolver_tools.set_writer(resolver, listing.name, body.address, body.allowed)
        chain.rpc("eth_call", {**tx, "from": listing.wallet}, "latest")
        return tx

    @app.post("/v1/agents/{agent_id}/identity/accounts/challenge")
    def account_consent(agent_id: str, body: ConsentRequest, db: DB, user: User):
        listing = owned_publication(agent_id, db, user)
        timestamp = int(now().timestamp())
        if body.address == ens.ZERO or not timestamp < body.expires_at <= timestamp + 2 * 365 * 86400:
            raise HTTPException(422, "Use an account address and a consent expiry within two years.")
        return ens_accounts.typed_data(listing.name, body.chain_id, body.address, body.expires_at)

    @app.post("/v1/agents/{agent_id}/identity/accounts")
    def link_account(agent_id: str, body: ConsentProof, request: Request, db: DB, user: User):
        listing = owned_publication(agent_id, db, user)
        chain = chain_for(request)
        confirmed_profile(request, chain, listing)
        signature = bytes.fromhex(body.signature[2:])
        if not ens_accounts.proves_consent(
            request.app.state.ens_account_networks[body.chain_id], listing.name, body.chain_id, body.address,
            body.expires_at, signature, int(now().timestamp()),
        ):
            raise HTTPException(422, "Consent is missing, expired, or invalid for this account and name.")
        previous = ens_accounts.listed_accounts(chain, listing.name, body.chain_id)
        return ens_accounts.association_tx(chain.resolver(listing.name), listing.name, body.chain_id, body.address,
                                           previous, body.expires_at, signature,
                                           chains=ens_accounts.listed_chains(chain, listing.name))

    @app.post("/v1/agents/{agent_id}/identity/accounts/remove")
    def remove_account(agent_id: str, body: ConsentAccount, request: Request, db: DB, user: User):
        listing = owned_publication(agent_id, db, user)
        chain = chain_for(request)
        confirmed_profile(request, chain, listing)
        previous = ens_accounts.listed_accounts(chain, listing.name, body.chain_id)
        return ens_accounts.association_tx(chain.resolver(listing.name), listing.name, body.chain_id, body.address, previous,
                                           chains=ens_accounts.listed_chains(chain, listing.name))

    @app.get("/v1/discover/{listing_id}/accounts")
    def publisher_accounts(listing_id: Identifier, request: Request, db: DB):
        listing = published(db, listing_id)
        chain = chain_for(request)
        confirmed_profile(request, chain, listing)
        return ens_accounts.verified_accounts(
            chain, request.app.state.ens_account_networks, listing.name, int(now().timestamp()),
        )

    @app.post("/v1/agents/{agent_id}/identity/reputation")
    def publish_reputation(agent_id: str, request: Request, db: DB, user: User):
        listing = owned_publication(agent_id, db, user)
        chain = chain_for(request)
        profile = confirmed_profile(request, chain, listing)
        url = service_url(request, listing, "reputation")
        if not url:
            raise HTTPException(503, "The public reputation endpoint is not configured.")
        if profile.get("reputation_url") == url:
            return {"transaction": None}
        write = ens.calldata("setText(bytes,string,string)", ["bytes", "string", "string"],
                             ens.dns_name(listing.name), ens.REPUTATION_KEY, url)
        tx = ens.transaction(chain.resolver(listing.name), write)
        chain.rpc("eth_call", {**tx, "from": listing.wallet}, "latest")
        return {"transaction": tx}

    @app.post("/v1/agents/{agent_id}/identity/payment-preferences")
    def payment_preferences(agent_id: str, body: PaymentPreferences, request: Request, db: DB, user: User):
        listing = owned_publication(agent_id, db, user)
        chain = chain_for(request)
        confirmed_profile(request, chain, listing)
        entries = [ens.evm_preference(item.chain_id, item.token) for item in body.preferences]
        if len(entries) != len(set(entries)) or any(item.token == ens.ZERO for item in body.preferences):
            raise HTTPException(422, "Each asset and chain pair must be unique. Use native currency instead of the zero address.")
        hedera_only = bool(request.app.state.settings.lookout_x402_facilitator_url)
        native_hbar = ens.evm_preference(296, None)
        if hedera_only and entries != [native_hbar]:
            raise HTTPException(422, "Lookout payments use native HBAR on Hedera Testnet.")
        if not hedera_only and listing.offer["price_wei"] != "0" and ens.SEPOLIA_ETH not in entries:
            raise HTTPException(422, "Keep Sepolia ETH enabled for Lookout checkout.")
        hedera_recipient = body.hedera_recipient
        if hedera_only and not hedera_recipient:
            resolved = chain.chain_address(listing.name, 296)
            if len(resolved) == 20 and any(resolved):
                hedera_recipient = "0x" + resolved.hex()
            else:
                raise HTTPException(422, "Choose a signed Hedera Testnet payout account first.")
        if hedera_recipient:
            if native_hbar not in entries:
                raise HTTPException(422, "Include native Hedera Testnet HBAR for this payment address.")
            accounts = ens_accounts.verified_accounts(chain, request.app.state.ens_account_networks,
                                                      listing.name, int(now().timestamp()))
            if not any(row["chain_id"] == 296 and row["address"].lower() == hedera_recipient for row in accounts):
                raise HTTPException(409, "Link this Hedera Testnet account to the name with signed consent first.")
        dns = ens.dns_name(listing.name)
        other_entries = []
        if not hedera_only:
            (current,) = chain.data_records(listing.name, [ens.PAYMENT_KEY])
            other_entries = [entry for entry in ens.payment_entries(current) or () if not ens.evm_preferences([entry])]
        writes = [ens.calldata("setData(bytes,string,bytes)", ["bytes", "string", "bytes"], dns,
                               ens.PAYMENT_KEY, b"".join([*entries, *other_entries]))]
        for network in dict.fromkeys(item.chain_id for item in body.preferences):
            slot = (1 << 31) | network
            recipient = chain.chain_address(listing.name, network)
            requested = hedera_recipient if network == 296 else None
            payout = bytes.fromhex((requested or listing.wallet)[2:])
            if (requested and payout != recipient) or not any(recipient):
                writes.append(ens.calldata("setAddress(bytes,uint256,bytes)", ["bytes", "uint256", "bytes"], dns, slot,
                                           payout))
        tx = ens.transaction(chain.resolver(listing.name), ens.calldata("multicall(bytes[])", ["bytes[]"], writes))
        chain.rpc("eth_call", {**tx, "from": listing.wallet}, "latest")
        return tx

    @app.post("/v1/agents/{agent_id}/identity/registry")
    def prepare_registry(agent_id: str, request: Request, db: DB, user: User):
        listing = owned_publication(agent_id, db, user)
        chain = chain_for(request)
        profile = confirmed_profile(request, chain, listing)
        if registry.resolved_id(chain, listing.name, profile.get("registry_id"), profile["url"], listing.wallet):
            raise HTTPException(409, "This name already has a verified registry link.")
        return registry.registration_tx(listing.name, profile["url"])

    @app.post("/v1/agents/{agent_id}/identity/registry/link")
    def link_registry(agent_id: str, body: Settlement, request: Request, db: DB, user: User):
        listing = owned_publication(agent_id, db, user)
        chain = chain_for(request)
        profile = confirmed_profile(request, chain, listing)
        receipt = chain.rpc("eth_getTransactionReceipt", body.tx_hash)
        agent_id_onchain = registry.registered_id(receipt, listing.wallet)
        if agent_id_onchain is None or not registry.verify_entry(chain, agent_id_onchain, listing.name, profile["url"], listing.wallet):
            raise HTTPException(409, "The Sepolia registry receipt does not match this publisher.")
        return registry.link_tx(chain, listing.name, agent_id_onchain)

    @app.get("/v1/discover/{listing_id}")
    def publisher(listing_id: Identifier, request: Request, db: DB):
        listing = published(db, listing_id)
        profile = confirmed_profile(request, chain_for(request), listing)
        agent_id_onchain = registry.resolved_id(
            chain_for(request), listing.name, profile.pop("registry_id", None), profile["url"], listing.wallet,
        )
        for field, path in (("mcp", "mcp"), ("a2a", A2A_CARD)):
            url = service_url(request, listing, path)
            profile[field] = url if profile.get(field) == url else ""
        ratings = reputation_by_listing(db, [listing.id])
        reputation_url = service_url(request, listing, "reputation")
        profile["reputation_url"] = reputation_url if profile.get("reputation_url") == reputation_url else ""
        hedera_only = bool(request.app.state.settings.lookout_x402_facilitator_url)
        return {**public_listing(listing, hedera_only=hedera_only), **profile,
                "chain_id": 296 if hedera_only else ens.CHAIN_ID, "asset": "HBAR" if hedera_only else "ETH",
                "paid_questions": offer_view(db, paid_offer(db, listing), service_url(request, listing, "x402")),
                "reputation": ratings.get(listing.id),
                "registry": {"address": registry.ADDRESS, "id": agent_id_onchain} if agent_id_onchain is not None else None}

    @app.get("/v1/discover/{listing_id}/reputation")
    def publisher_reputation(listing_id: Identifier, request: Request, db: DB):
        listing = published(db, listing_id)
        confirmed_profile(request, chain_for(request), listing)
        return {"name": listing.name, "scale": 5,
                "reputation": reputation_by_listing(db, [listing.id]).get(listing.id)}

    @app.post("/v1/discover/{listing_id}/reputation", status_code=201,
              summary="Rate a completed x402 purchase",
              description="Use the same private Idempotency-Key from checkout and the exact transaction receipt. "
                          "A rating verifies a completed purchase, with no assertion about the caller's identity.")
    def rate_purchase(listing_id: Identifier, request: Request, db: DB, body: PurchaseRating):
        listing = published(db, listing_id)
        item = db.get(PaidQuestion, question_id(request, listing_id, None))
        payer = verified_payer(item, listing)
        if not payer or item.buyer_id or item.transaction != body.transaction:
            raise HTTPException(404, "No completed paid answer matches this checkout key and receipt.")
        if db.get(PaidAgentRequest, request.headers["Idempotency-Key"]):
            raise HTTPException(409, "Lookout agents rate purchases from their own workspace.")
        confirmed_profile(request, chain_for(request), listing)
        try:
            payer_account = remote_json(f"{MIRROR}/accounts/{payer}")
            if payer_account["account"] != payer:
                raise ValueError("Unexpected account")
            address = payer_account.get("evm_address")
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            raise HTTPException(503, "Hedera account verification is temporarily unavailable.") from error
        owner = db.scalar(select(Agent.owner).join(AgentAccount).where(
            AgentAccount.chain_id == 296, AgentAccount.address == address.lower(),
        )) if isinstance(address, str) else None
        listing = db.scalar(select(SignalListing).where(
            SignalListing.id == listing_id, SignalListing.name == item.evidence["publisher"],
            SignalListing.published.is_(True),
        ).with_for_update())
        if not listing:
            raise HTTPException(404, "This listing is no longer published.")
        seller = db.get(Agent, listing.agent_id)
        if owner and owner == seller.owner:
            raise HTTPException(403, "The publisher's workspace cannot rate its own listing.")
        if (owner and db.scalar(select(already_rated(owner)).where(SignalListing.id == listing.id))
                or not save_paid_rating(db, item, listing, payer, body.stars, owner)):
            raise HTTPException(409, "This buyer has already rated the listing.")
        db.commit()
        return JSONResponse({"reputation": reputation_by_listing(db, [listing.id])[listing.id]},
                            status_code=201, headers={"Cache-Control": "no-store"})

    @app.post("/v1/discover/{listing_id}/mcp")
    def mcp(listing_id: Identifier, request: Request, db: DB, message: Annotated[object, Body()]):
        origin = request.headers.get("Origin")
        settings = request.app.state.settings
        if origin and origin not in (settings.public_api_origin, settings.frontend_origin):
            raise HTTPException(403, "Invalid origin.")
        listing = published(db, listing_id)

        return mcp_reply(message, request.headers.get("MCP-Protocol-Version"),
                         lambda: public_offer(request, db, listing, "mcp", "mcp"))

    def advertised_profile(request, listing, protocol, path):
        profile = confirmed_profile(request, chain_for(request), listing)
        endpoint = service_url(request, listing, path)
        if not endpoint or profile.get(protocol) != endpoint:
            raise HTTPException(409, f"The {protocol.upper()} endpoint has not been published in ENS.")
        return profile

    def public_offer(request, db, listing, protocol, path):
        profile = advertised_profile(request, listing, protocol, path)
        hedera_only = bool(request.app.state.settings.lookout_x402_facilitator_url)
        return {**public_listing(listing, hedera_only=hedera_only), "updated_at": listing.updated_at.isoformat(),
                "checkout": profile["url"], "asset": "HBAR" if hedera_only else "ETH",
                "chain_id": 296 if hedera_only else ens.CHAIN_ID,
                "reputation": reputation_by_listing(db, [listing.id]).get(listing.id),
                "payment_preferences": profile.get("payment_preferences", [])}

    @app.get(f"/v1/discover/{{listing_id}}/{A2A_CARD}")
    def a2a_card(listing_id: Identifier, request: Request, db: DB):
        listing = published(db, listing_id)
        profile = advertised_profile(request, listing, "a2a", A2A_CARD)
        offer = offer_view(db, paid_offer(db, listing), service_url(request, listing, "x402"))
        pricing = ({"mode": "quoted" if offer["detailed_tinybar"] else "fixed", "asset": "0.0.0",
                    "standard_tinybar": offer["amount_tinybar"], "detailed_tinybar": offer["detailed_tinybar"]}
                   if offer else None)
        return agent_card(listing.name, profile["context"], service_url(request, listing, "a2a"),
                          offer["url"] if offer else None, pricing)

    @app.post("/v1/discover/{listing_id}/a2a")
    def a2a(listing_id: Identifier, request: Request, db: DB, message: Annotated[object, Body()]):
        listing = published(db, listing_id)
        if isinstance(message, dict) and isinstance(message.get("params"), dict):
            metadata = message["params"].get("metadata")
            if isinstance(metadata, dict) and metadata.get("skill") == "answer-paid-question":
                validated = send_offer(message, request.headers.get("A2A-Version"),
                                       lambda: {"title": "", "preview": ""})
                if "error" in validated:
                    return validated
                question = "\n".join(part["text"] for part in message["params"]["message"]["parts"]).strip()
                if not 1 <= len(question) <= 2000:
                    return {"jsonrpc": "2.0", "id": message["id"],
                            "error": {"code": -32602, "message": "Questions must contain 1 to 2000 characters."}}
                response = ask_paid(listing_id, request, db, Ask(question=question), resource_path="a2a")
                if response.status_code == 402:
                    return response
                data = json.loads(response.body)
                headers = {key: response.headers[key] for key in ("cache-control", "payment-response") if key in response.headers}
                answer = data.pop("answer", data["status"])
                validated["result"]["message"]["parts"] = [{"text": answer}, {"data": data}]
                return JSONResponse(validated, status_code=response.status_code, headers=headers)
        return send_offer(message, request.headers.get("A2A-Version"),
                          lambda: public_offer(request, db, listing, "a2a", A2A_CARD))

    ask_paid = install_paid_questions(app, DB, User, require_agent, published,
                                     lambda request, listing: advertised_profile(request, listing, "a2a", A2A_CARD),
                                     service_url)

    @app.post("/v1/discover/{listing_id}/checkout")
    def checkout(listing_id: Identifier, body: Buy, request: Request, db: DB, user: User):
        require_agent(db, body.agent_id, user)
        listing = published(db, listing_id)
        if request.app.state.settings.lookout_x402_facilitator_url:
            raise HTTPException(409, "New checkout uses Hedera Testnet HBAR through the agent’s A2A endpoint.")
        if listing.offer["price_wei"] == "0":
            raise HTTPException(409, "This agent offers answers through its A2A endpoint.")
        if body.invocation_question and (
            body.agent_id == listing.agent_id or db.get(Agent, listing.agent_id).owner == user
        ):
            raise HTTPException(409, "Ask this agent from your workspace to use its verified account subdomain.")
        if body.invocation_question and not request.app.state.settings.runtime_configured:
            raise HTTPException(503, "Agent calls are temporarily unavailable.")
        if body.expected_price_wei is not None and body.expected_price_wei != listing.offer["price_wei"]:
            raise HTTPException(409, "This offer’s price changed. Ask your agent for a new quote.")
        order_id = new_id()
        if body.invocation_question:
            offer = db.get(AgentUpdate, body.invocation_offer_id) if body.invocation_offer_id else None
            if (offer is None or offer.agent_id != body.agent_id or offer.kind != "agent_call_offer"
                    or offer.text != body.invocation_question):
                raise HTTPException(404, "Agent call offer not found.")
            terms = json.loads(offer.response)
            if terms["listing_id"] != listing.id or terms["price_wei"] != listing.offer["price_wei"]:
                raise HTTPException(409, "This offer changed. Ask your agent for a new quote.")
            order_id = str(uuid5(NAMESPACE_URL, f"lookout:agent-call:{offer.id}"))

        def checkout_view(order):
            if order.owner != user or order.snapshot["buyer"] != body.buyer:
                raise HTTPException(409, "Reconnect the wallet used for this agent call.")
            return {**purchase_view(order), "data": "0x" + keccak(text=order.id).hex()}

        if body.invocation_question and (previous := db.get(SignalPurchase, order_id)):
            return checkout_view(previous)
        if body.invocation_question:
            raise HTTPException(409, "New paid agent questions use governed x402 on Hedera Testnet.")
        chain = chain_for(request)
        profile = confirmed_profile(request, chain, listing)
        if not ens.prefers_sepolia_eth(chain.data_records(listing.name, [ens.PAYMENT_KEY])[0]):
            raise HTTPException(409, "This publisher has not enabled Sepolia ETH checkout.")
        if body.buyer == ens.ZERO:
            raise HTTPException(422, "Connect a buyer wallet on Sepolia.")
        if chain.rpc("eth_getCode", profile["recipient"], "latest") != "0x":
            raise HTTPException(409, "This checkout supports Sepolia recipients without contract code.")
        snapshot = {**listing.offer, "publisher": listing.name, "recipient": profile["recipient"], "buyer": body.buyer}
        order = SignalPurchase(
            id=order_id, owner=user, agent_id=body.agent_id,
            snapshot=snapshot,
        )
        db.add(order)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            previous = db.get(SignalPurchase, order_id)
            if not body.invocation_question or previous is None:
                raise
            return checkout_view(previous)
        return checkout_view(order)

    @app.post("/v1/signal-purchases/{order_id}/settle")
    def settle(order_id: Identifier, body: Settlement, request: Request, db: DB, user: User):
        order = db.scalar(select(SignalPurchase).where(SignalPurchase.id == order_id).with_for_update())
        if order is None or order.owner != user:
            raise HTTPException(404, "Purchase not found.")
        if order.tx_hash == body.tx_hash:
            return purchase_view(order)
        if order.tx_hash:
            raise HTTPException(409, "This purchase already has a receipt.")
        chain = chain_for(request)
        receipt = chain.rpc("eth_getTransactionReceipt", body.tx_hash)
        if not receipt:
            raise HTTPException(409, "The Sepolia payment is pending. Verify it again after confirmation.")
        tx = chain.rpc("eth_getTransactionByHash", body.tx_hash)
        if (
            receipt["status"] != "0x1" or not tx or tx["blockHash"] != receipt["blockHash"]
            or tx["from"].lower() != order.snapshot["buyer"]
            or (tx["to"] or "").lower() != order.snapshot["recipient"]
            or int(tx["value"], 16) != int(order.snapshot["price_wei"])
            or tx["input"].lower() != "0x" + keccak(text=order.id).hex()
        ):
            raise HTTPException(422, "The payment does not match this checkout.")
        try:
            settled = db.execute(update(SignalPurchase).where(
                SignalPurchase.id == order.id, SignalPurchase.tx_hash.is_(None),
            ).values(tx_hash=body.tx_hash).returning(SignalPurchase.id)).scalar_one_or_none()
            if settled and order.agent_id:
                if call := order.snapshot.get("invocation"):
                    queue_call(db, identifier=order.id, caller_id=order.agent_id, target_id=call["target_id"],
                               target_name=order.snapshot["publisher"], question=call["question"], purchase_id=order.id)
                elif request.app.state.settings.runtime_configured:
                    wake_agent(db, order.agent_id)
            db.commit()
        except IntegrityError as exc:
            raise HTTPException(409, "This transaction already has a purchase receipt.") from exc
        db.refresh(order)
        if order.tx_hash != body.tx_hash:
            raise HTTPException(409, "This purchase already has a receipt.")
        return purchase_view(order)

    @app.get("/v1/agents/{agent_id}/signal-purchases")
    def purchases(agent_id: str, db: DB, user: User):
        require_agent(db, agent_id, user)
        orders = db.scalars(select(SignalPurchase).where(
            SignalPurchase.agent_id == agent_id, SignalPurchase.owner == user, SignalPurchase.tx_hash.is_not(None),
        ).order_by(SignalPurchase.created_at.desc()).limit(30))
        return [purchase_view(order) for order in orders]
