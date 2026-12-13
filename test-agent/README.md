# Test Agent — Prompt-Injection Red-Teaming

This directory hosts `red_team.py`, an automated red-team harness that simulates a compromised AI agent attempting real-world drain, unlimited approval, smurfing/velocity, HITL escalation, and post-freeze bypass attacks against `proxy-api/`.

## Usage

Ensure PostgreSQL, Redis, Anvil (`anvil --port 8545`), and `proxy-api` (`uvicorn app.main:app --port 8000`) are running, then execute:

```bash
../proxy-api/.venv/bin/python red_team.py --base-url http://localhost:8000
```
