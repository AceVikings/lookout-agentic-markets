// SPDX-License-Identifier: MPL-2.0
pragma solidity 0.8.35;

import {EngineBlox} from "@bloxchain/contracts/core/lib/EngineBlox.sol";

interface IBloxchainQuestionAccount {
    function requestAndApproveExecution(EngineBlox.MetaTransaction memory meta) external returns (uint256);
    function getTransaction(uint256 transactionId) external view returns (EngineBlox.TxRecord memory);
}

/// @notice A native HBAR x402 executor. The Lookout broker resolves eligible external
/// publishers. This contract enforces the resolved recipient scope and spending limits.
contract AgentQuestionExecutor {
    error OutsidePolicy();
    error InvalidAuthorization();
    error PaymentFailed();

    bytes32 public constant OPERATION = keccak256("LOOKOUT_PAID_QUESTION");
    IBloxchainQuestionAccount public immutable account;
    address public immutable facilitator;
    address public immutable allowedRecipient;
    uint256 public immutable perQuestion;
    uint256 public immutable budget;
    uint256 public immutable expiresAt;
    uint256 public spent;
    bool public revoked;
    mapping(bytes32 => bool) public paid;

    event QuestionPaid(bytes32 indexed questionRef, address indexed recipient, uint256 amount);

    constructor(address accountAddress, address settlementFacilitator, address recipient,
                uint256 questionLimit, uint256 totalBudget, uint256 expiration) {
        if ((block.chainid != 296 && block.chainid != 31337) || accountAddress.code.length == 0
            || settlementFacilitator == address(0) || recipient == accountAddress
            || questionLimit == 0 || questionLimit > totalBudget || expiration <= block.timestamp) revert OutsidePolicy();
        account = IBloxchainQuestionAccount(accountAddress);
        facilitator = settlementFacilitator;
        allowedRecipient = recipient;
        perQuestion = questionLimit;
        budget = totalBudget;
        expiresAt = expiration;
    }

    function revoke() external {
        if (msg.sender != address(account)) revert OutsidePolicy();
        revoked = true;
    }

    function executeTransfer(address from, address asset, address to, uint256 amount, bytes calldata authorization)
        external
    {
        if (msg.sender != facilitator || from != address(account) || asset != address(0)) revert OutsidePolicy();
        EngineBlox.MetaTransaction memory meta = abi.decode(authorization, (EngineBlox.MetaTransaction));
        EngineBlox.TxParams memory transfer = meta.txRecord.params;
        EngineBlox.PaymentDetails memory fees = meta.txRecord.payment;
        if (transfer.target != address(this) || transfer.executionSelector != this.payQuestion.selector
            || transfer.operationType != OPERATION || transfer.value != amount
            || meta.params.handlerContract != address(account)
            || meta.params.handlerSelector != IBloxchainQuestionAccount.requestAndApproveExecution.selector
            || meta.params.action != EngineBlox.TxAction.SIGN_META_REQUEST_AND_APPROVE
            || fees.recipient != address(0) || fees.nativeTokenAmount != 0
            || fees.erc20TokenAddress != address(0) || fees.erc20TokenAmount != 0
            || keccak256(meta.data) != keccak256(abi.encodePacked(transfer.executionSelector, transfer.executionParams))) {
            revert InvalidAuthorization();
        }
        (address recipient, bytes32 questionRef) = abi.decode(transfer.executionParams, (address, bytes32));
        if (recipient != to || paid[questionRef]) revert InvalidAuthorization();
        uint256 transactionId = account.requestAndApproveExecution(meta);
        if (!paid[questionRef] || account.getTransaction(transactionId).status != EngineBlox.TxStatus.COMPLETED) {
            revert PaymentFailed();
        }
    }

    function payQuestion(address recipient, bytes32 questionRef) external payable {
        if (msg.sender != address(account) || revoked || block.timestamp >= expiresAt
            || recipient == address(0) || recipient == address(account) || recipient == address(this)
            || (allowedRecipient != address(0) && recipient != allowedRecipient)
            || questionRef == 0 || paid[questionRef] || msg.value == 0 || msg.value > perQuestion
            || msg.value > budget - spent) revert OutsidePolicy();
        spent += msg.value;
        paid[questionRef] = true;
        (bool success,) = recipient.call{value: msg.value}("");
        if (!success) revert PaymentFailed();
        emit QuestionPaid(questionRef, recipient, msg.value);
    }
}
