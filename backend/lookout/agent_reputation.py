"""Reputation backed by completed calls and verified purchases."""

from datetime import timezone
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import func, or_, select, union_all
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import aliased

from .paid_questions import ACCOUNT_ID, NETWORK, TX_ID, paid_question_id
from .store import Agent, AgentInvocation, AgentRating, PaidAgentRequest, PaidQuestion, PaidQuestionRating, SignalListing, SignalPurchase

Stars = Annotated[int, Field(strict=True, ge=1, le=5)]


class RatingDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    invocation_id: UUID
    stars: Stars


class PurchaseRating(BaseModel):
    model_config = ConfigDict(extra="forbid")
    transaction: Annotated[str, StringConstraints(pattern=f"^{TX_ID.pattern}$", max_length=55)]
    stars: Stars


class Reputation(BaseModel):
    average: float
    count: int


def reputation_stats():
    ratings = union_all(
        select(AgentRating.listing_id, AgentRating.stars),
        select(PaidQuestionRating.listing_id, PaidQuestionRating.stars),
    ).subquery()
    return select(ratings.c.listing_id, func.avg(ratings.c.stars).label("average"),
                  func.count().label("count")).group_by(ratings.c.listing_id)


def reputation_by_listing(db, ids):
    stats = reputation_stats()
    return {listing_id: {"average": round(float(average), 2), "count": count}
            for listing_id, average, count in db.execute(stats.where(stats.selected_columns.listing_id.in_(ids)))} if ids else {}


def already_rated(owner):
    return or_(
        select(AgentRating.listing_id).where(
            AgentRating.listing_id == SignalListing.id, AgentRating.reviewer == owner,
        ).exists(),
        select(PaidQuestionRating.listing_id).where(
            PaidQuestionRating.listing_id == SignalListing.id, PaidQuestionRating.reviewer == owner,
        ).exists(),
    )


def eligible_calls(agent_id, owner):
    return (
        select(AgentInvocation, SignalListing)
        .join(SignalListing, SignalListing.agent_id == AgentInvocation.target_id)
        .join(Agent, Agent.id == AgentInvocation.target_id)
        .join(SignalPurchase, SignalPurchase.id == AgentInvocation.purchase_id)
        .where(
            AgentInvocation.caller_id == agent_id, AgentInvocation.status == "completed",
            Agent.owner != owner, SignalListing.published.is_(True),
            SignalPurchase.agent_id == agent_id, SignalPurchase.owner == owner,
            SignalPurchase.tx_hash.is_not(None),
            SignalPurchase.snapshot["invocation"]["target_id"].as_string() == AgentInvocation.target_id,
            SignalPurchase.snapshot["buyer"].as_string() != SignalPurchase.snapshot["recipient"].as_string(),
            ~already_rated(owner),
        )
    )


def eligible_paid_requests(agent_id, owner):
    buyer, seller = aliased(Agent), aliased(Agent)
    return (
        select(PaidAgentRequest, SignalListing, PaidQuestion)
        .join(SignalListing, SignalListing.id == PaidAgentRequest.listing_id)
        .join(PaidQuestion, PaidQuestion.transaction == PaidAgentRequest.transaction)
        .join(buyer, buyer.id == PaidAgentRequest.buyer_id)
        .join(seller, seller.id == SignalListing.agent_id)
        .where(
            buyer.id == agent_id, buyer.owner == owner, seller.owner != owner, SignalListing.published.is_(True),
            PaidAgentRequest.status == "completed", PaidAgentRequest.seller_name == SignalListing.name,
            PaidQuestion.target_id == seller.id, PaidQuestion.listing_id == SignalListing.id,
            PaidQuestion.question == PaidAgentRequest.question,
            PaidQuestion.evidence["amount_tinybar"].as_integer() == PaidAgentRequest.amount_tinybar,
            ~already_rated(owner),
            ~select(PaidQuestionRating.paid_question_id).where(
                PaidQuestionRating.listing_id == SignalListing.id,
                PaidQuestionRating.payer == PaidQuestion.payment["payer"].as_string(),
            ).exists(),
        )
    )


def verified_payer(item, listing):
    if (item is None or item.status != "completed" or not item.answer or not item.transaction
            or not TX_ID.fullmatch(item.transaction) or item.target_id != listing.agent_id
            or item.listing_id != listing.id or item.evidence.get("publisher") != listing.name):
        return None
    payment = item.payment or {}
    payer, payee = payment.get("payer"), item.evidence.get("pay_to")
    if (payment.get("success") is True and payment.get("network") == NETWORK
            and payment.get("transaction") == item.transaction
            and isinstance(payer, str) and ACCOUNT_ID.fullmatch(payer)
            and isinstance(payee, str) and ACCOUNT_ID.fullmatch(payee) and payer != payee):
        return payer
    return None


def workspace_paid_request(item, listing, call):
    return item.buyer_id is None and item.id == paid_question_id(listing.id, None, call.id)


def rateable_calls(db, agent_id, owner):
    calls = list(db.execute(eligible_calls(agent_id, owner)
                           .order_by(AgentInvocation.created_at.desc(), AgentInvocation.id).limit(8)))
    paid_calls = db.execute(eligible_paid_requests(agent_id, owner)
                            .order_by(PaidAgentRequest.created_at.desc(), PaidAgentRequest.id).limit(8))
    calls.extend((call, listing) for call, listing, item in paid_calls
                 if workspace_paid_request(item, listing, call) and verified_payer(item, listing))
    calls.sort(key=lambda pair: (pair[0].created_at.replace(tzinfo=timezone.utc), pair[0].id), reverse=True)
    return [{"invocation_id": call.id, "agent": listing.name, "question": call.question} for call, listing in calls[:8]]


def save_paid_rating(db, item, listing, payer, stars, owner=None):
    insert = postgres_insert if db.bind.dialect.name == "postgresql" else sqlite_insert
    return db.execute(insert(PaidQuestionRating).values(
        listing_id=listing.id, payer=payer, reviewer=owner, paid_question_id=item.id, stars=stars,
    ).on_conflict_do_nothing().returning(PaidQuestionRating.paid_question_id)).scalar_one_or_none()


def record_rating(db, agent_id, owner, decision):
    invocation_id = str(decision.invocation_id)
    found = db.execute(eligible_paid_requests(agent_id, owner).where(PaidAgentRequest.id == invocation_id)
                       .with_for_update(of=SignalListing)).first()
    if found:
        call, listing, item = found
        payer = verified_payer(item, listing)
        if (payer and workspace_paid_request(item, listing, call)
                and not db.scalar(select(already_rated(owner)).where(SignalListing.id == listing.id))):
            if save_paid_rating(db, item, listing, payer, decision.stars, owner):
                return listing.name
        return None
    legacy = db.execute(eligible_calls(agent_id, owner).where(AgentInvocation.id == invocation_id)
                        .with_for_update(of=SignalListing)).first()
    if not legacy:
        return None
    call, listing = legacy
    if db.scalar(select(already_rated(owner)).where(SignalListing.id == listing.id)):
        return None
    insert = postgres_insert if db.bind.dialect.name == "postgresql" else sqlite_insert
    saved = db.execute(insert(AgentRating).values(
        listing_id=listing.id, reviewer=owner, invocation_id=call.id, stars=decision.stars,
    ).on_conflict_do_nothing().returning(AgentRating.invocation_id)).scalar_one_or_none()
    return listing.name if saved else None
