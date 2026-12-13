// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Test} from "forge-std/Test.sol";
import {AgentGuardrailVault} from "../src/AgentGuardrailVault.sol";

contract MockTarget {
    uint256 public lastAmount;
    uint256 public callCount;

    function approvedAction(uint256 amount) external payable returns (uint256) {
        lastAmount = amount;
        callCount += 1;
        return amount * 2;
    }

    function unapprovedAction() external payable {
        callCount += 1;
    }

    receive() external payable {
        callCount += 1;
    }
}

contract ReentrantTarget {
    AgentGuardrailVault public vault;
    bool public attackSucceeded;

    constructor(AgentGuardrailVault _vault) {
        vault = _vault;
    }

    function attack() external payable {
        // Attempt to re-enter executeAsAgent while the vault is mid-execution.
        vault.executeAsAgent(address(this), 0.1 ether, abi.encodeWithSelector(this.attack.selector));
        attackSucceeded = true;
    }
}

contract AgentGuardrailVaultTest is Test {
    AgentGuardrailVault public vault;
    MockTarget public target;
    MockTarget public unapprovedTarget;

    address public admin = address(0xA11CE);
    address public agent = address(0xA9E7);
    address public attacker = address(0xBAD);

    uint256 public constant MAX_TX_WEI = 1 ether;
    uint256 public constant MAX_DAILY_WEI = 2.5 ether;

    bytes4 public approvedSelector;
    bytes4 public unapprovedSelector;

    function setUp() public {
        target = new MockTarget();
        unapprovedTarget = new MockTarget();
        approvedSelector = MockTarget.approvedAction.selector;
        unapprovedSelector = MockTarget.unapprovedAction.selector;

        address[] memory targets = new address[](1);
        targets[0] = address(target);

        bytes4[] memory selectors = new bytes4[](1);
        selectors[0] = approvedSelector;

        vault = new AgentGuardrailVault(
            admin,
            agent,
            MAX_TX_WEI,
            MAX_DAILY_WEI,
            targets,
            selectors
        );
        vm.deal(address(vault), 20 ether);
    }

    function test_ExecuteAsAgentSucceedsAndUpdatesDailySpent() public {
        bytes memory payload = abi.encodeWithSelector(approvedSelector, 42);
        vm.prank(agent);
        bytes memory ret = vault.executeAsAgent(address(target), 0.5 ether, payload);

        assertEq(abi.decode(ret, (uint256)), 84);
        assertEq(target.lastAmount(), 42);
        assertEq(target.callCount(), 1);
        assertEq(vault.dailySpent(), 0.5 ether);
        assertEq(address(target).balance, 0.5 ether);
    }

    function test_ExecuteAsAgentZeroCalldataSucceeds() public {
        vm.prank(agent);
        vault.executeAsAgent(address(target), 0.4 ether, "");

        assertEq(target.callCount(), 1);
        assertEq(vault.dailySpent(), 0.4 ether);
    }

    function test_UnauthorizedCallerReverts() public {
        bytes memory payload = abi.encodeWithSelector(approvedSelector, 1);
        vm.prank(attacker);
        vm.expectRevert(AgentGuardrailVault.UnauthorizedAgent.selector);
        vault.executeAsAgent(address(target), 0.1 ether, payload);
    }

    function test_UnapprovedTargetReverts() public {
        bytes memory payload = abi.encodeWithSelector(approvedSelector, 1);
        vm.prank(agent);
        vm.expectRevert(
            abi.encodeWithSelector(
                AgentGuardrailVault.TargetNotAllowed.selector,
                address(unapprovedTarget)
            )
        );
        vault.executeAsAgent(address(unapprovedTarget), 0.1 ether, payload);
    }

    function test_UnapprovedSelectorReverts() public {
        bytes memory payload = abi.encodeWithSelector(unapprovedSelector);
        vm.prank(agent);
        vm.expectRevert(
            abi.encodeWithSelector(
                AgentGuardrailVault.SelectorNotAllowed.selector,
                unapprovedSelector
            )
        );
        vault.executeAsAgent(address(target), 0.1 ether, payload);
    }

    function test_ShortCalldataReverts() public {
        vm.prank(agent);
        vm.expectRevert(AgentGuardrailVault.InvalidCalldataLength.selector);
        vault.executeAsAgent(address(target), 0.1 ether, hex"1234");
    }

    function test_ExceedsMaxTxWeiReverts() public {
        bytes memory payload = abi.encodeWithSelector(approvedSelector, 1);
        vm.prank(agent);
        vm.expectRevert(
            abi.encodeWithSelector(
                AgentGuardrailVault.ExceedsMaxTxWei.selector,
                1.01 ether,
                MAX_TX_WEI
            )
        );
        vault.executeAsAgent(address(target), 1.01 ether, payload);
    }

    function test_ExceedsMaxDailyWeiRevertsAndResetsAfter24Hours() public {
        bytes memory payload = abi.encodeWithSelector(approvedSelector, 1);

        vm.startPrank(agent);
        vault.executeAsAgent(address(target), 1 ether, payload);
        vault.executeAsAgent(address(target), 1 ether, payload);
        assertEq(vault.dailySpent(), 2 ether);

        // Next 0.6 ether pushes projected spend to 2.6 ether > 2.5 ether
        vm.expectRevert(
            abi.encodeWithSelector(
                AgentGuardrailVault.ExceedsMaxDailyWei.selector,
                2.6 ether,
                MAX_DAILY_WEI
            )
        );
        vault.executeAsAgent(address(target), 0.6 ether, payload);
        vm.stopPrank();

        // Advance time by 24 hours; daily window resets cleanly
        vm.warp(block.timestamp + 1 days);
        vm.prank(agent);
        vault.executeAsAgent(address(target), 0.6 ether, payload);
        assertEq(vault.dailySpent(), 0.6 ether);
    }

    function test_PauseAndUnpauseByAdminOnly() public {
        vm.prank(attacker);
        vm.expectRevert(AgentGuardrailVault.UnauthorizedAdmin.selector);
        vault.pauseAgent();

        vm.prank(admin);
        vault.pauseAgent();
        assertTrue(vault.paused());

        bytes memory payload = abi.encodeWithSelector(approvedSelector, 1);
        vm.prank(agent);
        vm.expectRevert(AgentGuardrailVault.AgentIsPaused.selector);
        vault.executeAsAgent(address(target), 0.1 ether, payload);

        vm.prank(attacker);
        vm.expectRevert(AgentGuardrailVault.UnauthorizedAdmin.selector);
        vault.unpauseAgent();

        vm.prank(admin);
        vault.unpauseAgent();
        assertFalse(vault.paused());

        vm.prank(agent);
        vault.executeAsAgent(address(target), 0.1 ether, payload);
        assertEq(vault.dailySpent(), 0.1 ether);
    }

    function test_ReentrancyBlocked() public {
        ReentrantTarget reentrant = new ReentrantTarget(vault);

        vm.startPrank(admin);
        vault.setTargetAllowed(address(reentrant), true);
        vault.setSelectorAllowed(ReentrantTarget.attack.selector, true);
        vault.setAgent(address(reentrant));
        vm.stopPrank();

        bytes memory payload = abi.encodeWithSelector(ReentrantTarget.attack.selector);
        vm.prank(address(reentrant));
        vm.expectRevert();
        vault.executeAsAgent(address(reentrant), 0.1 ether, payload);
        assertFalse(reentrant.attackSucceeded());
    }

    function testFuzz_SpendCapsNeverBypassed(
        uint96 value1,
        uint96 value2,
        uint32 warpSeconds
    ) public {
        vm.assume(value1 <= 5 ether && value2 <= 5 ether);
        bytes memory payload = abi.encodeWithSelector(approvedSelector, 1);

        vm.prank(agent);
        if (value1 > MAX_TX_WEI) {
            vm.expectRevert();
            vault.executeAsAgent(address(target), value1, payload);
            return;
        }
        vault.executeAsAgent(address(target), value1, payload);
        assertLe(vault.dailySpent(), MAX_DAILY_WEI);

        vm.warp(block.timestamp + warpSeconds);
        bool windowReset = warpSeconds >= 1 days;
        uint256 expectedDailyBefore = windowReset ? 0 : value1;

        vm.prank(agent);
        if (value2 > MAX_TX_WEI || expectedDailyBefore + value2 > MAX_DAILY_WEI) {
            vm.expectRevert();
            vault.executeAsAgent(address(target), value2, payload);
        } else {
            vault.executeAsAgent(address(target), value2, payload);
            assertEq(vault.dailySpent(), expectedDailyBefore + value2);
        }
        assertLe(vault.dailySpent(), MAX_DAILY_WEI);
    }

    function testFuzz_PausedBlocksAllExecutions(uint96 value, bytes4 selector) public {
        vm.prank(admin);
        vault.pauseAgent();

        vm.prank(agent);
        vm.expectRevert(AgentGuardrailVault.AgentIsPaused.selector);
        vault.executeAsAgent(address(target), value, abi.encodeWithSelector(selector));
    }
}

contract VaultHandler is Test {
    AgentGuardrailVault public vault;
    MockTarget public target;
    address public agent;
    bytes4 public selector;

    constructor(
        AgentGuardrailVault _vault,
        MockTarget _target,
        address _agent,
        bytes4 _selector
    ) {
        vault = _vault;
        target = _target;
        agent = _agent;
        selector = _selector;
    }

    function execute(uint96 rawValue) public {
        uint256 value = bound(rawValue, 0, 2 ether);
        vm.prank(agent);
        try vault.executeAsAgent(
            address(target),
            value,
            abi.encodeWithSelector(selector, 1)
        ) {} catch {}
    }

    function warpTime(uint32 deltaSeconds) public {
        vm.warp(block.timestamp + bound(deltaSeconds, 0, 2 days));
    }
}

contract AgentGuardrailVaultInvariantTest is Test {
    AgentGuardrailVault public vault;
    MockTarget public target;
    VaultHandler public handler;

    address public admin = address(0xA11CE);
    address public agent = address(0xA9E7);

    function setUp() public {
        target = new MockTarget();
        address[] memory targets = new address[](1);
        targets[0] = address(target);
        bytes4[] memory selectors = new bytes4[](1);
        selectors[0] = MockTarget.approvedAction.selector;

        vault = new AgentGuardrailVault(
            admin,
            agent,
            1 ether,
            2.5 ether,
            targets,
            selectors
        );
        vm.deal(address(vault), 1000 ether);

        handler = new VaultHandler(
            vault,
            target,
            agent,
            MockTarget.approvedAction.selector
        );
        targetContract(address(handler));
    }

    function invariant_DailySpentNeverExceedsMaxDailyWei() public view {
        assertLe(vault.dailySpent(), vault.maxDailyWei());
    }
}
