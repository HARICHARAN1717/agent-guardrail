# AI Agent Blockchain Guardrail

**Fail-closed deterministic security middleware for autonomous AI agents interacting with EVM blockchains.**

AI agents are vulnerable to prompt injection, hallucinated calldata, and runaway transaction loops. This guardrail sits between your AI agent and transaction signing—enforcing deterministic spend caps, ABI allowlists, pre-execution EVM simulation, human-in-the-loop (HITL) approvals, and on-chain vault limits so a compromised agent cannot drain your wallet.

---

## 4-Layer Defense-in-Depth Architecture

```text
AI Agent (Python / TypeScript SDK)
   │
   ▼
1. Off-Chain Policy Engine (`proxy-api/`)
   ├── Kill-Switch Check (PostgreSQL + Redis)
   ├── Target Contract & 4-Byte ABI Selector Allowlists
   ├── Per-Tx Cap & 24h Rolling Spend Cap (Redis ZSET)
   └── 60s Velocity Circuit Breaker (Auto-Freeze)
   │
   ▼
2. Pre-Execution EVM Simulation (`proxy-api/app/simulator/`)
   ├── Anvil JSON-RPC (`eth_call`, `debug_traceCall`) or Tenderly
   └── Revert, Unlimited Approval (>= 2^255), & Hidden Drain Detectors
   │
   ▼
3. HITL Escalation & Key-Isolated Signer (`proxy-api/app/signer/`)
   ├── Above `hitl_threshold_usd` → `PENDING_APPROVAL` + Slack/Telegram Alert + Dashboard Queue
   └── Approved → `LocalAnvilSigner` (non-mainnet only) or `KMSSigner` (AWS KMS / Turnkey)
   │
   ▼
4. On-Chain Guardrail Vault (`contracts/src/AgentGuardrailVault.sol`)
   └── Hard on-chain `maxTxWei`, `maxDailyWei`, allowlists, CEI + reentrancy lock, admin-only pause
```

### Repository Layout

| Directory | Purpose |
| --- | --- |
| `proxy-api/` | FastAPI interception proxy, policy engine, simulator, key-isolated signer, and HITL/admin APIs |
| `contracts/` | Foundry Solidity smart contract guardrails (`AgentGuardrailVault.sol`) + unit/fuzz/invariant tests |
| `dashboard/` | Next.js (App Router, TypeScript, Tailwind) operator dashboard for freeze, policies, HITL, & audit logs |
| `sdk-python/` | 5-line fail-closed Python SDK (`agent-guardrail`) + LangChain tool example |
| `sdk-ts/` | Zero-dependency 5-line TypeScript SDK (`@agent-guardrail/sdk`) |
| `test-agent/` | Automated 5-vector prompt-injection red-team harness (`red_team.py`) |
| `demo/` | Color-coded 2-minute live demonstration script (`live_demo.py`) |

---

## 5-Line Quickstart

### Python (`sdk-python/`)

```python
from agent_guardrail import GuardrailClient

guardrail = GuardrailClient(base_url="http://localhost:8000", agent_id="treasury-agent")
decision = guardrail.evaluate_intent(
    chain_id=31337, to="0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48",
    value_usd=50.0, data="0xa9059cbb...", reasoning="Pay approved vendor",
)
```

### TypeScript (`sdk-ts/`)

```ts
import { GuardrailClient } from "@agent-guardrail/sdk";

const guardrail = new GuardrailClient({ baseUrl: "http://localhost:8000", agentId: "treasury-agent" });
const decision = await guardrail.evaluateIntent({
  chainId: 31337, to: "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48",
  valueUsd: 50, data: "0xa9059cbb...", reasoning: "Pay approved vendor",
});
```

Both SDKs **fail closed**: any `BLOCK`, network timeout, or HTTP error raises `GuardrailBlockedError`, and `PENDING_APPROVAL` raises `GuardrailPendingApprovalError`.

---

## Local Setup & Running the Live Demo

1. **Start PostgreSQL 16 & Redis 7**
   ```bash
   cp .env.example .env
   docker compose up -d
   ```

2. **Start a local Anvil EVM node (for Phase 2 simulation)**
   ```bash
   anvil --port 8545 --silent
   ```

3. **Start the Guardrail Proxy (`proxy-api/`)**
   ```bash
   cd proxy-api
   python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
   .venv/bin/uvicorn app.main:app --port 8000
   ```

4. **Start the Admin Dashboard (`dashboard/`)** *(optional UI at http://localhost:3000)*
   ```bash
   cd dashboard
   npm install && npm run dev
   ```

5. **Run the 2-Minute Live Demo or Red-Team Harness**
   ```bash
   # Interactive 5-step demo using sdk-python
   proxy-api/.venv/bin/python demo/live_demo.py

   # Automated 5-vector prompt-injection red-team scorecard
   proxy-api/.venv/bin/python test-agent/red_team.py
   ```

---

## Running All Test Suites

```bash
# Backend policy engine, simulator, signer & HITL tests
cd proxy-api && .venv/bin/pytest -v

# Python SDK tests
cd sdk-python && pytest -v

# TypeScript SDK build & tests
cd sdk-ts && npm install && npm test

# Smart contract unit, fuzz & invariant tests
cd contracts && forge test -vvv

# Admin Dashboard production build & lint
cd dashboard && npm run build && npm run lint
```
