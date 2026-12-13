// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Script} from "forge-std/Script.sol";
import {AgentGuardrailVault} from "../src/AgentGuardrailVault.sol";

/// @title DeployGuardrailVault
/// @notice Deploys AgentGuardrailVault from environment parameters without raw private keys.
contract DeployGuardrailVault is Script {
    function run() external returns (AgentGuardrailVault vault) {
        address admin = vm.envAddress("ADMIN_ADDRESS");
        address agent = vm.envAddress("AGENT_ADDRESS");
        uint256 maxTxWei = vm.envUint("MAX_TX_WEI");
        uint256 maxDailyWei = vm.envUint("MAX_DAILY_WEI");

        address initialTarget = vm.envOr("ALLOWED_TARGET", address(0));
        bytes4 initialSelector = bytes4(vm.envOr("ALLOWED_SELECTOR", bytes32(bytes4(0xa9059cbb))));

        address[] memory targets;
        if (initialTarget != address(0)) {
            targets = new address[](1);
            targets[0] = initialTarget;
        } else {
            targets = new address[](0);
        }

        bytes4[] memory selectors;
        if (initialSelector != bytes4(0)) {
            selectors = new bytes4[](1);
            selectors[0] = initialSelector;
        } else {
            selectors = new bytes4[](0);
        }

        // Uses Foundry's --account (encrypted keystore) or --interactive CLI signer.
        vm.startBroadcast();
        vault = new AgentGuardrailVault(
            admin,
            agent,
            maxTxWei,
            maxDailyWei,
            targets,
            selectors
        );
        vm.stopBroadcast();
    }
}
