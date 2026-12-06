"""Watch a public Hedera account selected by the owner in the agent's chat."""

from datetime import datetime, timezone
import re

from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from .paid_questions import remote_json
from .store import AgentWalletWatch


MIRRORS = {
    "mainnet": "https://mainnet-public.mirrornode.hedera.com/api/v1",
    "testnet": "https://testnet.mirrornode.hedera.com/api/v1",
}
ACCOUNT = r"0\.0\.[1-9][0-9]{0,19}"
ADDRESS = rf"(?:{ACCOUNT}|0x[a-f0-9]{{40}})"
COMMAND = re.compile(rf"watch (?:the )?hedera (mainnet|testnet) (?:wallet|account) ({ADDRESS})(?:[.!])?", re.I)
STOP = re.compile(r"stop watching (?:the )?wallet[.!]?", re.I)


def update_wallet_watch(db, agent_id, instruction):
    if STOP.fullmatch(instruction):
        db.execute(delete(AgentWalletWatch).where(AgentWalletWatch.agent_id == agent_id))
    elif match := COMMAND.fullmatch(instruction):
        network, address = (value.lower() for value in match.groups())
        insert = postgres_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
        db.execute(insert(AgentWalletWatch).values(agent_id=agent_id, network=network, address=address)
                   .on_conflict_do_update(index_elements=["agent_id"], set_={"network": network, "address": address}))


def wallet_observation(network, address):
    if network not in MIRRORS or not re.fullmatch(ADDRESS, address):
        raise ValueError("Invalid watched account")
    mirror = MIRRORS[network]
    source = f"{mirror}/accounts/{address}"
    observation = {"network": f"Hedera {network}", "address": address, "source": source}
    try:
        account = remote_json(source)
        number = account["account"]
        if not re.fullmatch(ACCOUNT, number) or account.get("deleted"):
            raise ValueError("The watched account is unavailable.")
        transactions = remote_json(f"{mirror}/transactions?account.id={number}&limit=5&order=desc")["transactions"]
        activity = []
        for item in transactions:
            hashscan = item["transaction_id"]
            if not re.fullmatch(r"0\.0\.\d{1,20}-\d{1,19}-\d{1,9}", hashscan):
                continue
            activity.append({
                "type": item["name"], "result": item["result"], "timestamp": item["consensus_timestamp"],
                "native_change_tinybar": sum(row["amount"] for row in item.get("transfers", []) if row["account"] == number),
                "receipt": f"https://hashscan.io/{network}/transaction/{hashscan}",
            })
        return {**observation, "status": "available", "account": number, "balance_tinybar": account["balance"]["balance"],
                "transactions": activity, "observed_at": datetime.now(timezone.utc).isoformat()}
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return {**observation, "status": "unavailable"}
