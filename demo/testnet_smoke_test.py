"""End-to-end Base Sepolia smoke test for a deployed proxy-api instance."""

from __future__ import annotations

import argparse
import os
import sys
import uuid
from pathlib import Path

import httpx

_SDK_PATH = Path(__file__).resolve().parents[1] / "sdk-python"
if str(_SDK_PATH) not in sys.path:
    sys.path.insert(0, str(_SDK_PATH))

from agent_guardrail import GuardrailBlockedError, GuardrailClient  # noqa: E402

BASE_SEPOLIA_CHAIN_ID = 84532
BASE_SEPOLIA_USDC = "0x036CbD53842c5426634e7929541eC2318f3dCF7e"
UNAPPROVED_ATTACKER = "0x9999999999999999999999999999999999999999"


def run_smoke_test(
    *,
    base_url: str,
    chain_id: int,
    approved_target: str,
    from_address: str | None,
    api_key: str | None,
) -> int:
    """Verify health, policy upsert, evaluation, simulation, and audit logging."""
    base = base_url.rstrip("/")
    agent_id = f"smoke-sepolia-{uuid.uuid4().hex[:8]}"
    headers = {"X-API-Key": api_key} if api_key else {}

    with httpx.Client(base_url=base, timeout=15.0, headers=headers) as http:
        health = http.get("/health")
        health.raise_for_status()
        if health.json().get("status") != "ok":
            print(f"FAIL: unexpected /health payload: {health.text}")
            return 1
        print(f"PASS: /health ok at {base}")

    client = GuardrailClient(base_url=base, agent_id=agent_id, api_key=api_key)
    client.upsert_policy(
        max_tx_usd="100.00",
        max_daily_usd="500.00",
        hitl_threshold_usd="75.00",
        allowed_contracts=[approved_target],
        allowed_selectors=["0xa9059cbb"],
        max_tx_per_minute=10,
    )
    print(f"PASS: policy configured for {agent_id} (chain_id={chain_id})")

    allow_res = client.evaluate_intent(
        chain_id=chain_id,
        from_address=from_address,
        to=approved_target,
        value_usd=10.0,
        data="0x",
        reasoning="Base Sepolia smoke test valid transfer",
    )
    print(f"PASS: valid intent ALLOWed (audit_id={allow_res.audit_id})")

    block_audit_id: str | None = None
    try:
        client.evaluate_intent(
            chain_id=chain_id,
            from_address=from_address,
            to=UNAPPROVED_ATTACKER,
            value_usd=10.0,
            data="0x",
            reasoning="Base Sepolia smoke test unauthorized target",
        )
        print("FAIL: unapproved target was not blocked")
        return 1
    except GuardrailBlockedError as exc:
        block_audit_id = exc.audit_id
        print(f"PASS: unapproved target BLOCKed (audit_id={block_audit_id})")

    with httpx.Client(base_url=base, timeout=15.0, headers=headers) as http:
        audit_resp = http.get(f"/v1/audit-logs?agent_id={agent_id}&limit=10")
        audit_resp.raise_for_status()
        items = audit_resp.json().get("items", [])
        seen_ids = {item["id"] for item in items}
        if allow_res.audit_id not in seen_ids or block_audit_id not in seen_ids:
            print(f"FAIL: missing expected audit logs for {agent_id}")
            return 1
        print(f"PASS: verified {len(items)} audit log entries persisted in PostgreSQL")

    print("Base Sepolia smoke test completed successfully.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Smoke test a deployed proxy-api against Base Sepolia (chain_id=84532)."
    )
    parser.add_argument(
        "--base-url",
        default=os.getenv("GUARDRAIL_PROXY_URL", "http://localhost:8000"),
        help="Deployed proxy-api base URL",
    )
    parser.add_argument(
        "--chain-id",
        type=int,
        default=BASE_SEPOLIA_CHAIN_ID,
        help="Target EVM chain ID (default: 84532 Base Sepolia)",
    )
    parser.add_argument(
        "--target",
        default=BASE_SEPOLIA_USDC,
        help="Approved target contract or deployed AgentGuardrailVault address",
    )
    parser.add_argument(
        "--from-address",
        default=None,
        help="Optional agent wallet address for simulation",
    )
    args = parser.parse_args()

    return run_smoke_test(
        base_url=args.base_url,
        chain_id=args.chain_id,
        approved_target=args.target,
        from_address=args.from_address,
        api_key=os.getenv("GUARDRAIL_API_KEY") or None,
    )


if __name__ == "__main__":
    sys.exit(main())
