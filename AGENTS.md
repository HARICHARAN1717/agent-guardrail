# AGENTS.md
## Architecture
- proxy-api/: Python (FastAPI) or TypeScript (Fastify) policy engine
- contracts/: Solidity (Foundry) smart contract guardrails
- dashboard/: Next.js admin UI
- test-agent/: Dummy AI agent for prompt-injection red-teaming

## Security Rules
- Never hardcode private keys, API keys, or commit .env files.
- Always validate ABI function selectors and spend caps deterministically.
- Every policy change must include passing unit tests before finishing.