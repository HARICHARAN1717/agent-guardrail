"use client";

import type { AgentPolicyWithSpend } from "@/lib/api";

interface AgentOverviewProps {
  policies: AgentPolicyWithSpend[];
  pendingCount: number;
  busyAgentId: string | null;
  onToggleFreeze: (agentId: string, freeze: boolean) => void;
  onSelectForEdit: (policy: AgentPolicyWithSpend) => void;
}

function formatUsd(value: string | null): string {
  if (value === null || value === "") return "None";
  const num = Number(value);
  if (Number.isNaN(num)) return `$${value}`;
  return `$${num.toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

export function AgentOverview({
  policies,
  pendingCount,
  busyAgentId,
  onToggleFreeze,
  onSelectForEdit,
}: AgentOverviewProps) {
  const frozenCount = policies.filter((p) => p.is_frozen).length;

  return (
    <section className="space-y-4">
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        <div className="rounded-xl border border-zinc-800 bg-zinc-900/70 p-4">
          <p className="text-xs font-medium uppercase tracking-wider text-zinc-400">
            Configured Agents
          </p>
          <p className="mt-1 text-2xl font-semibold text-zinc-100">
            {policies.length}
          </p>
        </div>
        <div className="rounded-xl border border-zinc-800 bg-zinc-900/70 p-4">
          <p className="text-xs font-medium uppercase tracking-wider text-zinc-400">
            Frozen / Kill-Switched
          </p>
          <p className="mt-1 text-2xl font-semibold text-rose-400">
            {frozenCount}
          </p>
        </div>
        <div className="rounded-xl border border-zinc-800 bg-zinc-900/70 p-4">
          <p className="text-xs font-medium uppercase tracking-wider text-zinc-400">
            Pending HITL Approvals
          </p>
          <p className="mt-1 text-2xl font-semibold text-amber-400">
            {pendingCount}
          </p>
        </div>
      </div>

      <div className="rounded-xl border border-zinc-800 bg-zinc-900/70 p-5">
        <div className="mb-4 flex items-center justify-between">
          <div>
            <h2 className="text-lg font-semibold text-zinc-100">
              Active Agents & Emergency Kill-Switch
            </h2>
            <p className="text-xs text-zinc-400">
              24-hour rolling USD spend vs. daily cap with one-click freeze controls
            </p>
          </div>
        </div>

        {policies.length === 0 ? (
          <p className="rounded-lg border border-dashed border-zinc-800 p-6 text-center text-sm text-zinc-500">
            No agent policies configured yet. Create one in the Policy Editor.
          </p>
        ) : (
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            {policies.map((policy) => {
              const spent = Number(policy.daily_spent_usd || 0);
              const dailyCap = Math.max(Number(policy.max_daily_usd || 0), 0.0001);
              const pct = Math.min(100, Math.round((spent / dailyCap) * 100));
              const isBusy = busyAgentId === policy.agent_id;

              return (
                <div
                  key={policy.agent_id}
                  className="flex flex-col justify-between gap-4 rounded-lg border border-zinc-800 bg-zinc-950/70 p-4"
                >
                  <div className="space-y-3">
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <h3 className="font-mono text-sm font-semibold text-zinc-100">
                          {policy.agent_id}
                        </h3>
                        <p className="mt-0.5 text-xs text-zinc-400">
                          Max Tx: {formatUsd(policy.max_tx_usd)} · HITL:{" "}
                          {formatUsd(policy.hitl_threshold_usd)} · Velocity:{" "}
                          {policy.max_tx_per_minute}/min
                        </p>
                      </div>
                      <span
                        className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${
                          policy.is_frozen
                            ? "bg-rose-500/20 text-rose-300 ring-1 ring-rose-500/40"
                            : "bg-emerald-500/15 text-emerald-300 ring-1 ring-emerald-500/30"
                        }`}
                      >
                        {policy.is_frozen ? "FROZEN" : "ACTIVE"}
                      </span>
                    </div>

                    <div>
                      <div className="mb-1 flex justify-between text-xs text-zinc-400">
                        <span>24h Spend</span>
                        <span className="font-mono text-zinc-200">
                          {formatUsd(policy.daily_spent_usd)} /{" "}
                          {formatUsd(policy.max_daily_usd)} ({pct}%)
                        </span>
                      </div>
                      <div className="h-2 w-full overflow-hidden rounded-full bg-zinc-800">
                        <div
                          className={`h-full transition-all ${
                            pct >= 90
                              ? "bg-rose-500"
                              : pct >= 70
                              ? "bg-amber-400"
                              : "bg-emerald-500"
                          }`}
                          style={{ width: `${pct}%` }}
                        />
                      </div>
                    </div>
                  </div>

                  <div className="flex items-center justify-end gap-2 border-t border-zinc-800/80 pt-3">
                    <button
                      type="button"
                      onClick={() => onSelectForEdit(policy)}
                      className="rounded-md border border-zinc-700 px-3 py-1.5 text-xs font-medium text-zinc-200 transition hover:bg-zinc-800"
                    >
                      Edit Policy
                    </button>
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() =>
                        onToggleFreeze(policy.agent_id, !policy.is_frozen)
                      }
                      className={`rounded-md px-3 py-1.5 text-xs font-semibold transition disabled:opacity-50 ${
                        policy.is_frozen
                          ? "bg-emerald-600 text-white hover:bg-emerald-500"
                          : "bg-rose-600 text-white hover:bg-rose-500"
                      }`}
                    >
                      {isBusy
                        ? "Updating..."
                        : policy.is_frozen
                        ? "Unfreeze Agent"
                        : "Emergency Freeze"}
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </section>
  );
}
