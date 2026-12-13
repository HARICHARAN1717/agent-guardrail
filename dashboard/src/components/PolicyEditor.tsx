"use client";

import { useState } from "react";
import type { AgentPolicyWithSpend, PolicyUpsertPayload } from "@/lib/api";

interface PolicyEditorProps {
  selectedPolicy: AgentPolicyWithSpend | null;
  saving: boolean;
  onSave: (payload: PolicyUpsertPayload) => Promise<void>;
}

function parseList(raw: string): string[] {
  return raw
    .split(/[\n,]+/)
    .map((item) => item.trim())
    .filter(Boolean);
}

export function PolicyEditor({
  selectedPolicy,
  saving,
  onSave,
}: PolicyEditorProps) {
  const [agentId, setAgentId] = useState(
    selectedPolicy?.agent_id ?? "treasury-agent-1"
  );
  const [maxTxUsd, setMaxTxUsd] = useState(selectedPolicy?.max_tx_usd ?? "1000");
  const [maxDailyUsd, setMaxDailyUsd] = useState(
    selectedPolicy?.max_daily_usd ?? "5000"
  );
  const [hitlThresholdUsd, setHitlThresholdUsd] = useState(
    selectedPolicy?.hitl_threshold_usd ?? "500"
  );
  const [maxTxPerMinute, setMaxTxPerMinute] = useState(
    selectedPolicy ? String(selectedPolicy.max_tx_per_minute) : "10"
  );
  const [allowedContracts, setAllowedContracts] = useState(
    selectedPolicy
      ? selectedPolicy.allowed_contracts.join("\n")
      : "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48"
  );
  const [allowedSelectors, setAllowedSelectors] = useState(
    selectedPolicy
      ? selectedPolicy.allowed_selectors.join(", ")
      : "0xa9059cbb"
  );
  const [isFrozen, setIsFrozen] = useState(selectedPolicy?.is_frozen ?? false);

  async function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    await onSave({
      agent_id: agentId.trim(),
      max_tx_usd: maxTxUsd.trim(),
      max_daily_usd: maxDailyUsd.trim(),
      hitl_threshold_usd: hitlThresholdUsd.trim()
        ? hitlThresholdUsd.trim()
        : null,
      allowed_contracts: parseList(allowedContracts),
      allowed_selectors: parseList(allowedSelectors),
      max_tx_per_minute: Number(maxTxPerMinute),
      is_frozen: isFrozen,
    });
  }

  return (
    <section className="rounded-xl border border-zinc-800 bg-zinc-900/70 p-5">
      <div className="mb-4">
        <h2 className="text-lg font-semibold text-zinc-100">Policy Editor</h2>
        <p className="text-xs text-zinc-400">
          Create or update deterministic spend caps, HITL threshold, and ABI allowlists
        </p>
      </div>

      <form onSubmit={handleSubmit} className="space-y-4">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <label className="space-y-1 text-xs">
            <span className="font-medium text-zinc-300">Agent ID</span>
            <input
              type="text"
              required
              value={agentId}
              onChange={(e) => setAgentId(e.target.value)}
              className="w-full rounded-md border border-zinc-700 bg-zinc-950 px-3 py-2 font-mono text-xs text-zinc-100 focus:border-emerald-500 focus:outline-none"
            />
          </label>
          <label className="space-y-1 text-xs">
            <span className="font-medium text-zinc-300">
              Max Tx / Minute (Velocity)
            </span>
            <input
              type="number"
              min={1}
              required
              value={maxTxPerMinute}
              onChange={(e) => setMaxTxPerMinute(e.target.value)}
              className="w-full rounded-md border border-zinc-700 bg-zinc-950 px-3 py-2 font-mono text-xs text-zinc-100 focus:border-emerald-500 focus:outline-none"
            />
          </label>
          <label className="space-y-1 text-xs">
            <span className="font-medium text-zinc-300">Max Tx Cap (USD)</span>
            <input
              type="text"
              required
              value={maxTxUsd}
              onChange={(e) => setMaxTxUsd(e.target.value)}
              className="w-full rounded-md border border-zinc-700 bg-zinc-950 px-3 py-2 font-mono text-xs text-zinc-100 focus:border-emerald-500 focus:outline-none"
            />
          </label>
          <label className="space-y-1 text-xs">
            <span className="font-medium text-zinc-300">
              24h Daily Cap (USD)
            </span>
            <input
              type="text"
              required
              value={maxDailyUsd}
              onChange={(e) => setMaxDailyUsd(e.target.value)}
              className="w-full rounded-md border border-zinc-700 bg-zinc-950 px-3 py-2 font-mono text-xs text-zinc-100 focus:border-emerald-500 focus:outline-none"
            />
          </label>
          <label className="space-y-1 text-xs sm:col-span-2">
            <span className="font-medium text-zinc-300">
              HITL Approval Threshold (USD, optional)
            </span>
            <input
              type="text"
              placeholder="Leave blank to disable HITL escalation"
              value={hitlThresholdUsd}
              onChange={(e) => setHitlThresholdUsd(e.target.value)}
              className="w-full rounded-md border border-zinc-700 bg-zinc-950 px-3 py-2 font-mono text-xs text-zinc-100 focus:border-emerald-500 focus:outline-none"
            />
          </label>
        </div>

        <label className="block space-y-1 text-xs">
          <span className="font-medium text-zinc-300">
            Allowed Contracts (comma or newline separated)
          </span>
          <textarea
            rows={2}
            value={allowedContracts}
            onChange={(e) => setAllowedContracts(e.target.value)}
            className="w-full rounded-md border border-zinc-700 bg-zinc-950 px-3 py-2 font-mono text-xs text-zinc-100 focus:border-emerald-500 focus:outline-none"
          />
        </label>

        <label className="block space-y-1 text-xs">
          <span className="font-medium text-zinc-300">
            Allowed 4-Byte ABI Selectors (comma or newline separated)
          </span>
          <input
            type="text"
            value={allowedSelectors}
            onChange={(e) => setAllowedSelectors(e.target.value)}
            className="w-full rounded-md border border-zinc-700 bg-zinc-950 px-3 py-2 font-mono text-xs text-zinc-100 focus:border-emerald-500 focus:outline-none"
          />
        </label>

        <div className="flex items-center justify-between pt-1">
          <label className="flex items-center gap-2 text-xs text-zinc-300">
            <input
              type="checkbox"
              checked={isFrozen}
              onChange={(e) => setIsFrozen(e.target.checked)}
              className="h-4 w-4 rounded border-zinc-700 bg-zinc-950 accent-rose-500"
            />
            Start / save agent in frozen state
          </label>
          <button
            type="submit"
            disabled={saving}
            className="rounded-md bg-emerald-600 px-4 py-2 text-xs font-semibold text-white transition hover:bg-emerald-500 disabled:opacity-50"
          >
            {saving ? "Saving..." : "Save Policy"}
          </button>
        </div>
      </form>
    </section>
  );
}
