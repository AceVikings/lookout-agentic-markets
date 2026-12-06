"""Read-only, block-pinned observations from fixed Hedera contracts."""

from datetime import datetime, timezone
from functools import lru_cache
from time import time

from eth_abi import decode
from eth_abi.exceptions import DecodingError

from .ens import ChainUnavailable, NameUnavailable, Sepolia, calldata, transaction


CHAIN_ID = 296
NETWORKS = {
    CHAIN_ID: ("Hedera Testnet", 19264, 15058, 1183558, "0.0.2656382"),
    295: ("Hedera Mainnet", 3045981, 1456986, 731861, None),
}
# The router's wrapped HBAR route uses HTS units. The outer JSON-RPC value uses 18 decimals.
TINYBAR = 10**8
FIXED_SOURCES = {
    "mirror": "https://testnet.mirrornode.hedera.com/api/v1/docs/",
    "swap": "https://github.com/hedera-dev/hak-saucerswap-plugin",
    "lending": "https://docs.bonzo.finance/",
    "prediction": "https://docs.prism.market/protocol/overview",
}


@lru_cache(maxsize=8)
def _observe(url, chain_id, _cache_window):
    network, router_id, whbar_id, sauce_id, pool = NETWORKS[chain_id]
    router, whbar, sauce = (f"0x{num:040x}" for num in (router_id, whbar_id, sauce_id))
    rpc = Sepolia(url)
    if int(rpc.rpc("eth_chainId"), 16) != chain_id:
        raise ValueError("Unexpected Hedera network")
    block = rpc.rpc("eth_getBlockByNumber", "latest", False)
    timestamp = int(block["timestamp"], 16)
    if not -30 <= time() - timestamp <= 120:
        raise ValueError("Stale quote block")
    number = block["number"]

    def quote(amount, route):
        call = calldata("getAmountsOut(uint256,address[])", ["uint256", "address[]"], amount, route)
        response = rpc.rpc("eth_call", transaction(router, call), number)
        outputs, = decode(["uint256[]"], bytes.fromhex(response[2:]))
        if len(outputs) != 2 or outputs[0] != amount or outputs[1] == 0:
            raise ValueError("Invalid SaucerSwap quote")
        return outputs[1]

    one = quote(TINYBAR, [whbar, sauce])
    ten = quote(10 * TINYBAR, [whbar, sauce])
    raw_back = quote(one, [sauce, whbar])
    return {
        "chain_id": chain_id, "network": network, "venue": "SaucerSwap V1", "router": router, "pool": pool,
        "block": int(number, 16), "observed_at": datetime.fromtimestamp(timestamp, timezone.utc).isoformat(),
        "sauce_raw_out_for_1_hbar": str(one), "sauce_raw_out_for_10_hbar": str(ten), "sauce_decimals": 6,
        "size_impact_bps_vs_1_hbar": max(0, (10 * one - ten) * 10_000 // (10 * one)),
        "indicative_round_trip_tinybar_out": str(raw_back), "tinybar_per_hbar": TINYBAR,
        "limitations": "Read-only quote. Reverse quote uses unchanged pool state and excludes network fees.",
    }


def market_observation(url, chain_id=CHAIN_ID):
    try:
        quote = _observe(url, chain_id, int(time()) // 30)
        return {"status": "available", "quote": quote, "references": FIXED_SOURCES}
    except (ChainUnavailable, NameUnavailable, DecodingError, ValueError, TypeError, KeyError, IndexError, OverflowError):
        return {"status": "unavailable", "network": NETWORKS[chain_id][0], "references": FIXED_SOURCES}
