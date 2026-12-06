import json
from urllib.error import URLError
from urllib.request import Request, urlopen

from eth_abi import decode, encode
from eth_abi.exceptions import DecodingError
from eth_utils import keccak

CHAIN_ID = 11155111
UNIVERSAL = "0xeeeeeeee14d718c2b47d9923deab1335e144eeee"
HELPER = "0xd453e5bdb62cc3bea84341b1e306319c8ffd7dfe"
ZERO = "0x" + "00" * 20
SEPOLIA_ETH = bytes.fromhex("0001000003aa36a700")
PAYMENT_KEY = "payment-preference"
REPUTATION_KEY = "lookout.reputation"
COIN_TYPE = (1 << 31) | CHAIN_ID


class ChainUnavailable(Exception):
    pass


class NameUnavailable(Exception):
    pass


def dns_name(name):
    return b"".join(bytes([len(label)]) + label.encode("ascii") for label in name.split(".")) + b"\0"


def namehash(name):
    node = bytes(32)
    for label in reversed(name.split(".")):
        node = keccak(node + keccak(text=label))
    return node


def calldata(signature, types, *args):
    return keccak(text=signature)[:4] + encode(types, args)


def transaction(address, data):
    return {"to": address, "data": "0x" + data.hex()}


def payment_entries(data):
    entries = []
    while data:
        if len(data) < 6 or data[:2] != b"\x00\x01":
            return None
        end = 5 + data[4]
        if end >= len(data):
            return None
        end += 1 + data[end]
        if end > len(data):
            return None
        entries.append(data[:end])
        data = data[end:]
    return entries


def prefers_sepolia_eth(data):
    return SEPOLIA_ETH in (payment_entries(data) or ())


def evm_preference(chain_id, token):
    chain = chain_id.to_bytes((chain_id.bit_length() + 7) // 8, "big")
    target = bytes.fromhex(token[2:]) if token else b""
    return b"\x00\x01\x00\x00" + bytes([len(chain)]) + chain + bytes([len(target)]) + target


def evm_preferences(entries):
    result = []
    for entry in entries or ():
        chain_length = entry[4]
        token = entry[6 + chain_length:]
        if entry[2:4] != b"\x00\x00" or chain_length == 0 or len(token) not in (0, 20):
            continue
        chain_id = int.from_bytes(entry[5:5 + chain_length])
        if 0 < chain_id < 1 << 31 and not (token and not any(token)):
            result.append({"chain_id": chain_id, "token": "0x" + token.hex() if token else None})
    return result



class Sepolia:
    def __init__(self, url):
        self.url = url

    def rpc(self, method, *params):
        payload = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
        request = Request(self.url, payload, {"Content-Type": "application/json", "User-Agent": "Lookout/1.0"})
        try:
            with urlopen(request, timeout=6) as response:
                body = json.load(response)
            if "result" in body:
                return body["result"]
        except (URLError, TimeoutError, ValueError) as exc:
            raise ChainUnavailable from exc
        if body.get("error", {}).get("code") in (3, -32000):
            raise NameUnavailable
        raise ChainUnavailable

    def call(self, address, data, output):
        result = self.rpc("eth_call", transaction(address, data), "latest")
        try:
            return decode(output, bytes.fromhex(result[2:]))
        except (DecodingError, ValueError, TypeError) as exc:
            raise NameUnavailable from exc

    def owner(self, name):
        return self.call(HELPER, calldata("findExactOwner(bytes)", ["bytes"], dns_name(name)), ["address"])[0]

    def resolver(self, name):
        return self.call(
            UNIVERSAL, calldata("findResolver(bytes)", ["bytes"], dns_name(name)),
            ["address", "bytes32", "uint256"],
        )[0]

    def registry(self, name):
        return self.call(HELPER, calldata("findExactRegistry(bytes)", ["bytes"], dns_name(name)), ["address"])[0]

    def resolve(self, name, query):
        return self.call(
            UNIVERSAL, calldata("resolve(bytes,bytes)", ["bytes", "bytes"], dns_name(name), query),
            ["bytes", "address"],
        )[0]

    def text_record(self, name, key):
        query = calldata("text(bytes32,string)", ["bytes32", "string"], namehash(name), key)
        return decode(["string"], self.resolve(name, query))[0]

    def chain_address(self, name, chain_id):
        query = calldata("addr(bytes32,uint256)", ["bytes32", "uint256"], namehash(name), (1 << 31) | chain_id)
        try:
            return decode(["bytes"], self.resolve(name, query))[0]
        except DecodingError as exc:
            raise NameUnavailable from exc

    def data_records(self, name, field_names):
        reads = [calldata("data(bytes32,string)", ["bytes32", "string"], namehash(name), key) for key in field_names]
        try:
            batch = calldata("multicall(bytes[])", ["bytes[]"], reads)
            values = decode(["bytes[]"], self.resolve(name, batch))[0]
            return [decode(["bytes"], value)[0] for value in values]
        except DecodingError as exc:
            raise NameUnavailable from exc

    def profile(self, name):
        node = namehash(name)
        reads = [
            calldata("text(bytes32,string)", ["bytes32", "string"], node, key)
            for key in ("agent-context", "agent-endpoint[web]", "agent-endpoint[mcp]", "agent-endpoint[a2a]",
                        "lookout.erc8004", REPUTATION_KEY)
        ]
        reads.extend([
            calldata("data(bytes32,string)", ["bytes32", "string"], node, PAYMENT_KEY),
            calldata("addr(bytes32,uint256)", ["bytes32", "uint256"], node, COIN_TYPE),
        ])
        batch = calldata("multicall(bytes[])", ["bytes[]"], reads)
        result = self.resolve(name, batch)
        try:
            values = decode(["bytes[]"], result)[0]
            context, url, mcp, a2a, registry_id, reputation_url, preferences, address = [
                decode([kind], value)[0] for kind, value in zip(
                    ("string", "string", "string", "string", "string", "string", "bytes", "bytes"), values, strict=True,
                )
            ]
        except (DecodingError, ValueError) as exc:
            raise NameUnavailable from exc
        entries = payment_entries(preferences)
        if not context or len(address) != 20 or not any(address) or entries is None:
            raise NameUnavailable
        return {"context": context, "url": url, "mcp": mcp, "a2a": a2a,
                "recipient": "0x" + address.hex(), "registry_id": registry_id, "reputation_url": reputation_url,
                "payment_preferences": evm_preferences(entries)}
