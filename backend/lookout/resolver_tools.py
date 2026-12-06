from eth_utils import keccak

from . import ens

FACTORY = "0xda70306c98e97ece36f997a21368e53298572991"
IMPLEMENTATION = "0x115eb53f0c60696633855f90b138178fb40b2b2c"
TEXT_ROLE = 1 << 4
TEXT_RESOURCE = int.from_bytes(keccak(text="agent-context"))


def resolver_salt(name):
    return int.from_bytes(keccak(text=f"Lookout agent resolver {name}"))


def dedicated_resolver(chain, name, owner):
    return chain.call(
        FACTORY, ens.calldata("predictProxyAddress(address,uint256)", ["address", "uint256"], owner, resolver_salt(name)),
        ["address"],
    )[0]


def deploy_resolver(name, owner, records):
    roles = (1 << 0) | TEXT_ROLE | (1 << 24)
    initializer = ens.calldata(
        "initialize((address,uint256)[],bytes[])", ["(address,uint256)[]", "bytes[]"],
        [(owner, roles | (roles << 128))], records,
    )
    return ens.transaction(FACTORY, ens.calldata(
        "deployProxy(address,uint256,bytes)", ["address", "uint256", "bytes"],
        IMPLEMENTATION, resolver_salt(name), initializer,
    ))


def scoped_writer(chain, resolver, address):
    return chain.call(resolver, ens.calldata(
        "hasRoles(uint256,uint256,address)", ["uint256", "uint256", "address"],
        TEXT_RESOURCE, TEXT_ROLE, address,
    ), ["bool"])[0]


def set_writer(resolver, name, wallet, allowed):
    if allowed:
        setter = ens.calldata("setText(bytes,string,string)", ["bytes", "string", "string"],
                             ens.dns_name(name), "agent-context", "")
        call = ens.calldata("grantSetterRoles(bytes,address)", ["bytes", "address"], setter, wallet)
    else:
        call = ens.calldata("revokeRoles(uint256,uint256,address)", ["uint256", "uint256", "address"],
                            TEXT_RESOURCE, TEXT_ROLE, wallet)
    return ens.transaction(resolver, call)
