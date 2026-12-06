from eth_abi import decode, encode
from eth_abi.exceptions import DecodingError
from eth_keys import keys
from eth_keys.exceptions import BadSignature
from eth_utils import keccak
from eth_utils.exceptions import ValidationError

from . import ens

SEPOLIA_DOMAIN = bytes.fromhex("0e8de794261382cbb6e04b05bebc36d7e32e3461ee7f992d81fb7236a1419cd6")
CONSENT_TYPE = keccak(text="Consent(bytes32 node,uint256 accountChainId,address account,uint256 expiresAt)")
HEDERA_TESTNET = 296
SUPPORTED_CHAINS = (ens.CHAIN_ID, HEDERA_TESTNET)
CHAINS_KEY = "accounts-chains"


def account_key(chain_id, address=None):
    return f"accounts[{chain_id}]" + (f"[{address}]" if address is not None else "")


def typed_data(name, chain_id, address, expires_at):
    return {
        "domain": {"name": "ENS Name Owned Accounts", "version": "1", "chainId": ens.CHAIN_ID},
        "types": {"Consent": [
            {"name": "node", "type": "bytes32"}, {"name": "accountChainId", "type": "uint256"},
            {"name": "account", "type": "address"}, {"name": "expiresAt", "type": "uint256"},
        ]},
        "primaryType": "Consent",
        "message": {"node": "0x" + ens.namehash(name).hex(), "accountChainId": chain_id,
                    "account": address, "expiresAt": expires_at},
    }


def digest(name, chain_id, address, expires_at):
    struct = keccak(encode(["bytes32", "bytes32", "uint256", "address", "uint256"],
                           [CONSENT_TYPE, ens.namehash(name), chain_id, address, expires_at]))
    return keccak(b"\x19\x01" + SEPOLIA_DOMAIN + struct)


def proves_consent(chain, name, chain_id, address, expires_at, signature, now):
    if address == ens.ZERO or not signature or not now < expires_at <= now + 2 * 365 * 86400:
        return False
    hashed = digest(name, chain_id, address, expires_at)
    try:
        if chain.rpc("eth_getCode", address, "latest") != "0x":
            magic, = chain.call(address, ens.calldata("isValidSignature(bytes32,bytes)", ["bytes32", "bytes"],
                                                       hashed, signature), ["bytes4"])
            return magic == bytes.fromhex("1626ba7e")
    except ens.NameUnavailable:
        return False
    if len(signature) != 65:
        return False
    try:
        recovery = signature[-1] - 27 if signature[-1] in (27, 28) else signature[-1]
        signed = keys.Signature(signature[:-1] + bytes([recovery]))
        return signed.recover_public_key_from_msg_hash(hashed).to_address() == address
    except (BadSignature, ValidationError):
        return False


def listed_accounts(chain, name, chain_id):
    (data,) = chain.data_records(name, [account_key(chain_id)])
    if len(data) % 32:
        return []
    try:
        return list(dict.fromkeys(decode(["address"] * (len(data) // 32), data)))
    except DecodingError:
        return []


def verified_accounts(chain, networks, name, timestamp):
    results = []
    for chain_id in SUPPORTED_CHAINS:
        try:
            addresses = listed_accounts(chain, name, chain_id)
        except ens.NameUnavailable:
            continue
        if not addresses:
            continue
        proofs = chain.data_records(name, [account_key(chain_id, address) for address in addresses])
        for address, data in zip(addresses, proofs, strict=True):
            try:
                expiry, signature = decode(["uint256", "bytes"], data)
            except DecodingError:
                continue
            if proves_consent(networks[chain_id], name, chain_id, address, expiry, signature, timestamp):
                results.append({"chain_id": chain_id, "address": address, "expires_at": expiry})
    return results


def listed_chains(chain, name):
    values = chain.data_records(name, [CHAINS_KEY, *(account_key(network) for network in SUPPORTED_CHAINS)])
    encoded, *listings = values
    try:
        chain_ids = decode(["uint256"] * (len(encoded) // 32), encoded) if len(encoded) % 32 == 0 else ()
    except DecodingError:
        chain_ids = ()
    existing = set(chain_ids) - set(SUPPORTED_CHAINS)
    existing.update(network for network, accounts in zip(SUPPORTED_CHAINS, listings, strict=True) if accounts)
    return existing


def index_record(name, network_ids):
    chain_ids = sorted(set(network_ids))
    return ens.calldata("setData(bytes,string,bytes)", ["bytes", "string", "bytes"],
                        ens.dns_name(name), CHAINS_KEY, encode(["uint256"] * len(chain_ids), chain_ids))


def association_tx(resolver, name, chain_id, address, addresses, expires_at=None, signature=b"", *, chains=()):
    next_addresses = [item for item in addresses if item != address]
    if expires_at is not None:
        next_addresses.append(address)
    dns = ens.dns_name(name)
    proof = encode(["uint256", "bytes"], [expires_at, signature]) if expires_at is not None else b""
    values = (
        (account_key(chain_id), encode(["address"] * len(next_addresses), next_addresses)),
        (account_key(chain_id, address), proof),
    )
    calls = [ens.calldata("setData(bytes,string,bytes)", ["bytes", "string", "bytes"], dns, key, data)
             for key, data in values]
    current = set(chains) - {chain_id}
    if next_addresses:
        current.add(chain_id)
    return ens.transaction(resolver, ens.calldata("multicall(bytes[])", ["bytes[]"], [*calls, index_record(name, current)]))
