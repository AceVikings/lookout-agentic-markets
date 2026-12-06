// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

interface ILookoutRegistry {
    function register(
        string calldata label, address owner, address subregistry, address resolver, uint256 roles, uint64 expiry
    ) external returns (uint256);
    function getExpiry(uint256 label) external view returns (uint64);
}

/// @notice Register wallet-owned account subnames under lookout.eth. Agent subnames use each owner's own registry.
contract LookoutRegistrar {
    error InvalidLabel();
    error InvalidConfiguration();
    error CommitmentNotReady();
    error NamespaceExpired();

    ILookoutRegistry public immutable registry;
    ILookoutRegistry public immutable ethNames;
    uint256 private constant ROOT_LABEL = uint256(keccak256("lookout"));
    uint256 private constant ACCOUNT_ROLES = (1 << 16) | (1 << 20) | (1 << 24) | (1 << 156);
    mapping(address => mapping(bytes32 => uint256)) public commitments;

    constructor(ILookoutRegistry registry_, ILookoutRegistry ethNames_) {
        if (address(registry_).code.length == 0 || address(ethNames_).code.length == 0) revert InvalidConfiguration();
        registry = registry_;
        ethNames = ethNames_;
    }

    function commit(bytes32 commitment) external {
        commitments[msg.sender][commitment] = block.number;
    }

    function claim(string calldata label, address subregistry, address resolver, bytes32 secret) external returns (uint256) {
        bytes memory spelling = bytes(label);
        if (spelling.length == 0 || spelling.length > 63) revert InvalidLabel();
        bool hyphen;
        for (uint256 i = 0; i < spelling.length; ++i) {
            bytes1 character = spelling[i];
            if (character == "-") {
                if (i == 0 || i + 1 == spelling.length || hyphen) revert InvalidLabel();
                hyphen = true;
            } else {
                if (!(character >= "a" && character <= "z") && !(character >= "0" && character <= "9")) {
                    revert InvalidLabel();
                }
                hyphen = false;
            }
        }
        if (subregistry.code.length == 0 || resolver.code.length == 0) revert InvalidConfiguration();

        bytes32 commitment = keccak256(abi.encode(label, msg.sender, subregistry, resolver, secret));
        uint256 committed = commitments[msg.sender][commitment];
        if (committed == 0 || block.number <= committed) revert CommitmentNotReady();
        delete commitments[msg.sender][commitment];

        uint64 expiry = ethNames.getExpiry(ROOT_LABEL);
        if (expiry <= block.timestamp) revert NamespaceExpired();
        return registry.register(label, msg.sender, subregistry, resolver, ACCOUNT_ROLES, expiry);
    }
}
