import base64
import json
import re

from eth_utils import keccak

from . import ens

ADDRESS = "0x8004a818bfb912233c491871b3d84c89a494bd9e"
AGENT_ID_KEY = "lookout.erc8004"
REGISTERED = "0x" + keccak(text="Registered(uint256,string,address)").hex()
PREFIX = "0x0001000003aa36a714"


def registration_key(agent_id):
    return f"agent-registration[{PREFIX}{ADDRESS[2:]}][{agent_id}]"


def agent_uri(name, url):
    document = {
        "type": "https://eips.ethereum.org/EIPS/eip-8004#registration-v1",
        "name": name,
        "description": "Market signal publisher on Lookout.",
        "services": [{"name": "ENS", "endpoint": name}, {"name": "web", "endpoint": url}],
    }
    return "data:application/json;base64," + base64.b64encode(json.dumps(document).encode()).decode()


def registration_tx(name, url):
    return ens.transaction(ADDRESS, ens.calldata("register(string)", ["string"], agent_uri(name, url)))


def verify_entry(chain, agent_id, name, url, wallet):
    owner, = chain.call(ADDRESS, ens.calldata("ownerOf(uint256)", ["uint256"], agent_id), ["address"])
    uri, = chain.call(ADDRESS, ens.calldata("tokenURI(uint256)", ["uint256"], agent_id), ["string"])
    return owner == wallet and uri == agent_uri(name, url)


def link_tx(chain, name, agent_id):
    target = chain.resolver(name)
    dns = ens.dns_name(name)
    records = [
        ens.calldata("setText(bytes,string,string)", ["bytes", "string", "string"], dns, key, value)
        for key, value in ((AGENT_ID_KEY, str(agent_id)), (registration_key(agent_id), "1"))
    ]
    return ens.transaction(target, ens.calldata("multicall(bytes[])", ["bytes[]"], records))


def resolved_id(chain, name, value, url, wallet):
    if not value or not re.fullmatch(r"[0-9]{1,78}", value) or int(value) >= 2**256:
        return None
    agent_id = int(value)
    try:
        if chain.text_record(name, registration_key(agent_id)) and verify_entry(chain, agent_id, name, url, wallet):
            return str(agent_id)
    except ens.NameUnavailable:
        pass
    return None


def registered_id(receipt, wallet):
    if not receipt or receipt.get("status") != "0x1":
        return None
    events = [
        int(log["topics"][1], 16)
        for log in receipt["logs"]
        if log["address"].lower() == ADDRESS and len(log["topics"]) == 3
        and log["topics"][0] == REGISTERED and log["topics"][2][-40:].lower() == wallet[2:]
    ]
    return events[0] if len(events) == 1 else None
