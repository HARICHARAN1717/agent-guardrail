# Base Sepolia Deployment Guide (`AgentGuardrailVault`)

Never store raw deployer private keys in `.env` or source files. Use Foundry's encrypted keystore (`cast wallet import`) or `--interactive`.

## 1. Import Your Deployer Key into Foundry's Encrypted Keystore

```bash
cast wallet import base-sepolia-deployer --interactive
```

You will be prompted to paste your testnet deployer key and choose an encryption password.

## 2. Export Deployment Parameters (Non-Secret)

```bash
export BASE_SEPOLIA_RPC_URL="https://sepolia.base.org"
export BASESCAN_API_KEY="your_basescan_api_key"

export ADMIN_ADDRESS="0xYourAdminMultisigOrOwner"
export AGENT_ADDRESS="0xYourRestrictedAgentAddress"
export MAX_TX_WEI="100000000000000000"      # 0.1 ETH
export MAX_DAILY_WEI="500000000000000000"   # 0.5 ETH

# Optional initial allowlist entry (defaults to ERC-20 transfer selector 0xa9059cbb)
export ALLOWED_TARGET="0xYourApprovedTargetContract"
```

## 3. Deploy and Verify on Base Sepolia (Chain ID `84532`)

```bash
cd contracts
forge script script/DeployGuardrailVault.s.sol:DeployGuardrailVault \
  --rpc-url "$BASE_SEPOLIA_RPC_URL" \
  --account base-sepolia-deployer \
  --broadcast \
  --verify
```

Alternatively, to enter the deployer key interactively for a single run without importing a keystore:

```bash
cd contracts
forge script script/DeployGuardrailVault.s.sol:DeployGuardrailVault \
  --rpc-url "$BASE_SEPOLIA_RPC_URL" \
  --interactive \
  --broadcast \
  --verify
```
