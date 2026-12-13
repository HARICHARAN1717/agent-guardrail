// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

/// @title AgentGuardrailVault
/// @notice On-chain deterministic spend-cap, allowlist, and kill-switch guardrail for AI agent execution.
contract AgentGuardrailVault {
    address public immutable admin;
    address public agent;

    uint256 public maxTxWei;
    uint256 public maxDailyWei;
    uint256 public dailySpent;
    uint256 public windowStart;
    bool public paused;

    uint256 private _locked = 1;

    mapping(address => bool) public allowedTargets;
    mapping(bytes4 => bool) public allowedSelectors;

    error UnauthorizedAdmin();
    error UnauthorizedAgent();
    error ZeroAddress();
    error SelfTargetNotAllowed();
    error InvalidSpendLimits();
    error AgentIsPaused();
    error TargetNotAllowed(address target);
    error SelectorNotAllowed(bytes4 selector);
    error InvalidCalldataLength();
    error ExceedsMaxTxWei(uint256 value, uint256 maxTxWei);
    error ExceedsMaxDailyWei(uint256 projected, uint256 maxDailyWei);
    error InsufficientVaultBalance(uint256 required, uint256 available);
    error ExecutionFailed(bytes returnData);
    error Reentrancy();

    event Executed(
        address indexed agent,
        address indexed target,
        uint256 value,
        bytes4 indexed selector,
        bytes returnData
    );
    event AgentPaused(address indexed admin);
    event AgentUnpaused(address indexed admin);
    event PolicyUpdated(uint256 maxTxWei, uint256 maxDailyWei);
    event TargetAllowlistUpdated(address indexed target, bool allowed);
    event SelectorAllowlistUpdated(bytes4 indexed selector, bool allowed);
    event AgentUpdated(address indexed oldAgent, address indexed newAgent);
    event Deposited(address indexed sender, uint256 amount);

    modifier onlyAdmin() {
        if (msg.sender != admin) revert UnauthorizedAdmin();
        _;
    }

    modifier onlyAgent() {
        if (msg.sender != agent) revert UnauthorizedAgent();
        _;
    }

    modifier nonReentrant() {
        if (_locked != 1) revert Reentrancy();
        _locked = 2;
        _;
        _locked = 1;
    }

    constructor(
        address _admin,
        address _agent,
        uint256 _maxTxWei,
        uint256 _maxDailyWei,
        address[] memory _allowedTargets,
        bytes4[] memory _allowedSelectors
    ) {
        if (_admin == address(0) || _agent == address(0)) revert ZeroAddress();
        if (_maxTxWei > _maxDailyWei) revert InvalidSpendLimits();

        admin = _admin;
        agent = _agent;
        maxTxWei = _maxTxWei;
        maxDailyWei = _maxDailyWei;
        windowStart = block.timestamp;

        for (uint256 i = 0; i < _allowedTargets.length; i++) {
            address target = _allowedTargets[i];
            if (target == address(0)) revert ZeroAddress();
            if (target == address(this)) revert SelfTargetNotAllowed();
            allowedTargets[target] = true;
            emit TargetAllowlistUpdated(target, true);
        }

        for (uint256 i = 0; i < _allowedSelectors.length; i++) {
            bytes4 selector = _allowedSelectors[i];
            allowedSelectors[selector] = true;
            emit SelectorAllowlistUpdated(selector, true);
        }

        emit PolicyUpdated(_maxTxWei, _maxDailyWei);
    }

    receive() external payable {
        emit Deposited(msg.sender, msg.value);
    }

    /// @notice Emergency kill-switch callable only by admin.
    function pauseAgent() external onlyAdmin {
        paused = true;
        emit AgentPaused(msg.sender);
    }

    /// @notice Re-enable agent execution; callable only by admin.
    function unpauseAgent() external onlyAdmin {
        paused = false;
        emit AgentUnpaused(msg.sender);
    }

    /// @notice Update hard per-transaction and 24-hour spending limits.
    function setSpendLimits(uint256 newMaxTxWei, uint256 newMaxDailyWei) external onlyAdmin {
        if (newMaxTxWei > newMaxDailyWei) revert InvalidSpendLimits();
        maxTxWei = newMaxTxWei;
        maxDailyWei = newMaxDailyWei;
        emit PolicyUpdated(newMaxTxWei, newMaxDailyWei);
    }

    /// @notice Add or remove an approved target contract address.
    function setTargetAllowed(address target, bool allowed) external onlyAdmin {
        if (target == address(0)) revert ZeroAddress();
        if (target == address(this)) revert SelfTargetNotAllowed();
        allowedTargets[target] = allowed;
        emit TargetAllowlistUpdated(target, allowed);
    }

    /// @notice Add or remove an approved 4-byte ABI function selector.
    function setSelectorAllowed(bytes4 selector, bool allowed) external onlyAdmin {
        allowedSelectors[selector] = allowed;
        emit SelectorAllowlistUpdated(selector, allowed);
    }

    /// @notice Rotate the restricted agent session key address.
    function setAgent(address newAgent) external onlyAdmin {
        if (newAgent == address(0)) revert ZeroAddress();
        address oldAgent = agent;
        agent = newAgent;
        emit AgentUpdated(oldAgent, newAgent);
    }

    /// @notice Execute a transaction on behalf of the restricted agent with deterministic guardrails.
    function executeAsAgent(
        address target,
        uint256 value,
        bytes calldata data
    ) external onlyAgent nonReentrant returns (bytes memory) {
        // Checks
        if (paused) revert AgentIsPaused();
        if (!allowedTargets[target]) revert TargetNotAllowed(target);

        bytes4 selector = bytes4(0);
        if (data.length > 0) {
            if (data.length < 4) revert InvalidCalldataLength();
            selector = bytes4(data[:4]);
            if (!allowedSelectors[selector]) revert SelectorNotAllowed(selector);
        }

        if (value > maxTxWei) revert ExceedsMaxTxWei(value, maxTxWei);

        if (block.timestamp >= windowStart + 1 days) {
            windowStart = block.timestamp;
            dailySpent = 0;
        }

        uint256 projected = dailySpent + value;
        if (projected > maxDailyWei) revert ExceedsMaxDailyWei(projected, maxDailyWei);

        uint256 balance = address(this).balance;
        if (balance < value) revert InsufficientVaultBalance(value, balance);

        // Effects
        dailySpent = projected;

        // Interactions
        (bool ok, bytes memory returnData) = target.call{value: value}(data);
        if (!ok) revert ExecutionFailed(returnData);

        emit Executed(msg.sender, target, value, selector, returnData);
        return returnData;
    }
}
