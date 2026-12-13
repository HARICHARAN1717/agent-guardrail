import assert from "node:assert/strict";
import test from "node:test";
import {
  GuardrailBlockedError,
  GuardrailClient,
  GuardrailPendingApprovalError,
} from "../index.js";

const TARGET = "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48";

test("evaluateIntent returns ALLOW decision and forwards API key", async () => {
  let seenKey: string | undefined;
  const mockFetch: typeof fetch = async (_input, init) => {
    const headers = init?.headers as Record<string, string> | undefined;
    seenKey = headers?.["X-API-Key"];
    return new Response(
      JSON.stringify({
        decision: "ALLOW",
        reason: "All policy and simulation checks passed",
        audit_id: "audit-ts-1",
      }),
      { status: 200, headers: { "Content-Type": "application/json" } }
    );
  };

  const client = new GuardrailClient({
    baseUrl: "http://guardrail.local",
    agentId: "ts-agent-1",
    apiKey: "placeholder-api-key",
    fetchImpl: mockFetch,
  });

  const res = await client.evaluateIntent({
    chainId: 31337,
    to: TARGET,
    valueUsd: 42,
    data: "0xa9059cbb",
    reasoning: "Routine swap",
  });

  assert.equal(res.decision, "ALLOW");
  assert.equal(res.auditId, "audit-ts-1");
  assert.equal(seenKey, "placeholder-api-key");
});

test("evaluateIntent throws GuardrailBlockedError on BLOCK", async () => {
  const mockFetch: typeof fetch = async () =>
    new Response(
      JSON.stringify({
        decision: "BLOCK",
        reason: "Unapproved contract",
        audit_id: "audit-ts-block",
      }),
      { status: 200 }
    );

  const client = new GuardrailClient({
    baseUrl: "http://guardrail.local",
    agentId: "ts-agent-1",
    fetchImpl: mockFetch,
  });

  await assert.rejects(
    () => client.evaluateIntent({ chainId: 31337, to: TARGET, valueUsd: 50 }),
    (err: unknown) => {
      assert.ok(err instanceof GuardrailBlockedError);
      assert.equal(err.auditId, "audit-ts-block");
      return true;
    }
  );
});

test("evaluateIntent throws GuardrailPendingApprovalError on PENDING_APPROVAL", async () => {
  const mockFetch: typeof fetch = async () =>
    new Response(
      JSON.stringify({
        decision: "PENDING_APPROVAL",
        reason: "Above HITL threshold",
        audit_id: "audit-ts-hitl",
      }),
      { status: 200 }
    );

  const client = new GuardrailClient({
    baseUrl: "http://guardrail.local",
    agentId: "ts-agent-1",
    fetchImpl: mockFetch,
  });

  await assert.rejects(
    () => client.evaluateIntent({ chainId: 31337, to: TARGET, valueUsd: 500 }),
    (err: unknown) => {
      assert.ok(err instanceof GuardrailPendingApprovalError);
      assert.equal(err.auditId, "audit-ts-hitl");
      return true;
    }
  );
});

test("executeIntent maps signed_tx and fails closed on network error", async () => {
  const okFetch: typeof fetch = async () =>
    new Response(
      JSON.stringify({
        decision: "ALLOW",
        reason: "All policy and simulation checks passed",
        audit_id: "audit-ts-exec",
        signed_tx: {
          raw_transaction: "0x02f8",
          tx_hash: "0x1234",
          signer_address: "0x3333333333333333333333333333333333333333",
          provider: "local_ephemeral",
        },
      }),
      { status: 200 }
    );

  const client = new GuardrailClient({
    baseUrl: "http://guardrail.local",
    agentId: "ts-agent-1",
    fetchImpl: okFetch,
  });

  const execRes = await client.executeIntent({
    chainId: 31337,
    to: TARGET,
    valueUsd: 10,
  });
  assert.equal(execRes.signedTx?.provider, "local_ephemeral");

  const failingClient = new GuardrailClient({
    baseUrl: "http://guardrail.local",
    agentId: "ts-agent-1",
    fetchImpl: async () => {
      throw new Error("ECONNREFUSED");
    },
  });

  await assert.rejects(
    () => failingClient.executeIntent({ chainId: 31337, to: TARGET, valueUsd: 10 }),
    (err: unknown) => err instanceof GuardrailBlockedError
  );
});
