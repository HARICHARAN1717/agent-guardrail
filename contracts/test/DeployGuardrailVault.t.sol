// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Test} from "forge-std/Test.sol";
import {DeployGuardrailVault} from "../script/DeployGuardrailVault.s.sol";
import {AgentGuardrailVault} from "../src/AgentGuardrailVault.sol";

contract DeployGuardrailVaultTest is Test {
    function test_DeployScriptConfiguresVaultFromEnv() public {
        address expectedAdmin = address(0xA11CE);
        address expectedAgent = address(0xA9E7);
        address expectedTarget = address(0x1111111111111111111111111111111111111111);

        vm.setEnv("ADMIN_ADDRESS", vm.toString(expectedAdmin));
        vm.setEnv("AGENT_ADDRESS", vm.toString(expectedAgent));
        vm.setEnv("MAX_TX_WEI", "100000000000000000"); // 0.1 ETH
        vm.setEnv("MAX_DAILY_WEI", "500000000000000000"); // 0.5 ETH
        vm.setEnv("ALLOWED_TARGET", vm.toString(expectedTarget));

        DeployGuardrailVault deployer = new DeployGuardrailVault();
        AgentGuardrailVault vault = deployer.run();

        assertEq(vault.admin(), expectedAdmin);
        assertEq(vault.agent(), expectedAgent);
        assertEq(vault.maxTxWei(), 0.1 ether);
        assertEq(vault.maxDailyWei(), 0.5 ether);
        assertTrue(vault.allowedTargets(expectedTarget));
        assertTrue(vault.allowedSelectors(bytes4(0xa9059cbb)));
    }
}
