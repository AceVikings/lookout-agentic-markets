// SPDX-License-Identifier: MPL-2.0
pragma solidity 0.8.35;

import {StorageSlot} from "@openzeppelin/contracts/utils/StorageSlot.sol";
import {StagedAccount} from "./StagedAccount.sol";

contract StagedAccountProxy {
    error InvalidConfiguration();
    error NotProvisioner();
    error AccountNotReady();
    error AlreadyConfigured();

    bytes32 private constant STAGE_SLOT = keccak256("agentic-markets.staged-account.setup-stage");
    uint8 private constant FINAL_STAGE = 3;

    address public immutable implementation;
    address private immutable provisioner;
    address private immutable broadcaster;
    address private immutable recovery;

    constructor(address implementationAddress, address broadcasterAddress, address recoveryAddress) {
        if (implementationAddress.code.length == 0 || broadcasterAddress == address(0) || recoveryAddress == address(0)) {
            revert InvalidConfiguration();
        }
        implementation = implementationAddress;
        provisioner = msg.sender;
        broadcaster = broadcasterAddress;
        recovery = recoveryAddress;
    }

    function setupStage() public view returns (uint8) {
        return uint8(StorageSlot.getUint256Slot(STAGE_SLOT).value);
    }

    function initializeNext() external {
        if (msg.sender != provisioner) revert NotProvisioner();
        uint8 nextStage = setupStage() + 1;
        if (nextStage > FINAL_STAGE) revert AlreadyConfigured();

        (bool success, bytes memory result) = implementation.delegatecall(
            abi.encodeCall(StagedAccount.initializeStage, (nextStage, provisioner, broadcaster, recovery))
        );
        if (!success) {
            assembly ("memory-safe") {
                revert(add(result, 0x20), mload(result))
            }
        }
        StorageSlot.getUint256Slot(STAGE_SLOT).value = nextStage;
    }

    fallback() external payable {
        _forward();
    }

    receive() external payable {
        _forward();
    }

    function _forward() private {
        if (setupStage() != FINAL_STAGE) revert AccountNotReady();
        address target = implementation;
        assembly {
            calldatacopy(0, 0, calldatasize())
            let success := delegatecall(gas(), target, 0, calldatasize(), 0, 0)
            returndatacopy(0, 0, returndatasize())
            switch success
            case 0 { revert(0, returndatasize()) }
            default { return(0, returndatasize()) }
        }
    }
}
