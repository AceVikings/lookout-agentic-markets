// SPDX-License-Identifier: MPL-2.0
pragma solidity 0.8.35;

import {BasicAccount} from "@bloxchain/contracts/account/BasicAccount.sol";
import {GuardController} from "@bloxchain/contracts/core/execution/GuardController.sol";
import {RuntimeRBAC} from "@bloxchain/contracts/core/access/RuntimeRBAC.sol";
import {SecureOwnable} from "@bloxchain/contracts/core/security/SecureOwnable.sol";

contract StagedAccount is BasicAccount {
    error UseStagedInitialization();
    error InvalidStage();

    function initialize(address, address, address, uint256, address) public pure override {
        revert UseStagedInitialization();
    }

    function initializeStage(uint8 stage, address owner, address broadcaster, address recovery)
        external
        reinitializer(stage)
    {
        // Match Account.initialize order. Upstream component initializers use onlyInitializing.
        if (stage == 1) {
            GuardController.initialize(owner, broadcaster, recovery, 1 days, address(0));
        } else if (stage == 2) {
            RuntimeRBAC.initialize(owner, broadcaster, recovery, 1 days, address(0));
        } else if (stage == 3) {
            SecureOwnable.initialize(owner, broadcaster, recovery, 1 days, address(0));
        } else {
            revert InvalidStage();
        }
    }
}
