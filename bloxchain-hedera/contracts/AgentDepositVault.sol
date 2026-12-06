// SPDX-License-Identifier: MPL-2.0
pragma solidity 0.8.35;

/// @notice Testnet treasury vault for exercising a bounded, redeemable HBAR deposit.
contract AgentDepositVault {
    error Unauthorized();
    error OutsidePolicy();
    error RedemptionFailed();

    address public immutable account;
    address public immutable beneficiary;
    uint256 public immutable perDepositLimit;
    uint256 public immutable lifetimeLimit;
    uint256 public immutable expiresAt;
    uint256 public totalDeposited;
    uint256 public redeemable;

    event Deposited(address indexed account, uint256 amount, uint256 totalDeposited);
    event Redeemed(address indexed beneficiary, uint256 amount);

    constructor(address accountAddress, address redemptionAddress, uint256 perDeposit, uint256 lifetime) {
        if (block.chainid != 296 && block.chainid != 31337) revert OutsidePolicy();
        if (accountAddress.code.length == 0 || redemptionAddress == address(0) || perDeposit == 0 || perDeposit > lifetime) {
            revert OutsidePolicy();
        }
        account = accountAddress;
        beneficiary = redemptionAddress;
        perDepositLimit = perDeposit;
        lifetimeLimit = lifetime;
        expiresAt = block.timestamp + 7 days;
    }

    function deposit() external payable {
        if (msg.sender != account) revert Unauthorized();
        if (block.timestamp >= expiresAt || msg.value == 0 || msg.value > perDepositLimit ||
            totalDeposited + msg.value > lifetimeLimit) revert OutsidePolicy();
        totalDeposited += msg.value;
        redeemable += msg.value;
        emit Deposited(msg.sender, msg.value, totalDeposited);
    }

    function redeem() external {
        if (msg.sender != beneficiary) revert Unauthorized();
        uint256 amount = redeemable;
        redeemable = 0;
        (bool success,) = beneficiary.call{value: amount}("");
        if (!success) revert RedemptionFailed();
        emit Redeemed(beneficiary, amount);
    }
}
