// SPDX-License-Identifier: MPL-2.0
pragma solidity 0.8.35;

interface SaucerSwapV1Router {
    function swapExactETHForTokens(uint256 minimumOut, address[] calldata path, address recipient, uint256 deadline)
        external payable returns (uint256[] memory);
}

/// @notice One 1 HBAR SaucerSwap V1 swap from the governed account to its owner's associated SAUCE wallet.
contract AgentTestnetSwap {
    error OutsidePolicy();
    error Unauthorized();

    address public constant ROUTER = address(19264);
    address public constant WHBAR = address(15058);
    address public constant SAUCE = address(1183558);
    uint256 public constant INPUT_TINYBAR = 100_000_000;
    address public immutable account;
    address public immutable recipient;
    uint256 public immutable minimumSauce;
    uint256 public immutable expiresAt;
    bool public spent;

    event Swapped(address indexed recipient, uint256 inputTinybar, uint256 outputSauce);

    constructor(address governedAccount, address ownerWallet, uint256 minimumOutput) {
        if (block.chainid != 296 || governedAccount.code.length == 0 || ownerWallet == address(0) || minimumOutput == 0) {
            revert OutsidePolicy();
        }
        account = governedAccount;
        recipient = ownerWallet;
        minimumSauce = minimumOutput;
        expiresAt = block.timestamp + 7 days;
    }

    function swap(uint256 minimumOut, uint256 deadline) external payable {
        if (msg.sender != account) revert Unauthorized();
        if (spent || msg.value != INPUT_TINYBAR || minimumOut < minimumSauce ||
            block.timestamp >= expiresAt || deadline < block.timestamp || deadline > block.timestamp + 120) {
            revert OutsidePolicy();
        }
        spent = true;
        address[] memory path = new address[](2);
        path[0] = WHBAR;
        path[1] = SAUCE;
        uint256[] memory amounts = SaucerSwapV1Router(ROUTER).swapExactETHForTokens{value: msg.value}(
            minimumOut, path, recipient, deadline
        );
        if (amounts.length != 2 || amounts[0] != msg.value || amounts[1] < minimumOut) revert OutsidePolicy();
        emit Swapped(recipient, amounts[0], amounts[1]);
    }
}
