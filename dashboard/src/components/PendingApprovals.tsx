"use client";

import type { PendingApprovalItem } from "@/lib/api";

interface PendingApprovalsProps {
  items: PendingApprovalItem[];
  resolvingId: string | null;
  onResolve: (auditId: string, action: "APPROVE" | "REJECT") => void;
}

export function PendingApprovals({
  items,
  resolvingId,
  onResolve,
}: PendingApprovalsProps) {
  return (
    <section className="rounded-xl border border-zinc-800 bg-zinc-900/70 p-5">
      <div className="mb-4 flex items-center justify-between">
        <div>
          <h2 className="text-lg font-semibold text-zinc-100">
            Pending HITL Approvals
          </h2>
          <p className="text-xs text-zinc-400">
            High-value transactions paused above hitl_threshold_usd awaiting operator sign-off
          </p>
        </div>
        <span className="rounded-full bg-amber-500/15 px-2.5 py-0.5 text-xs font-semibold text-amber-300 ring-1 ring-amber-500/30">
          {items.length} queued
        </span>
      </div>

      {items.length === 0 ? (
        <p className="rounded-lg border border-dashed border-zinc-800 p-6 text-center text-sm text-zinc-500">
          No pending approvals in the queue.
        </p>
      ) : (
        <div className="space-y-3">
          {items.map((item) => {
            const busy = resolvingId === item.audit_id;
            return (
              <div
                key={item.audit_id}
                className="rounded-lg border border-amber-500/30 bg-zinc-950/80 p-4"
              >
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="space-y-1">
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-sm font-semibold text-zinc-100">
                        {item.agent_id}
                      </span>
                      <span className="rounded bg-amber-500/20 px-2 py-0.5 font-mono text-xs font-semibold text-amber-300">
                        ${Number(item.value_usd).toFixed(2)}
                      </span>
                      <span className="rounded bg-zinc-800 px-2 py-0.5 font-mono text-[11px] text-zinc-300">
                        Sim: {item.simulation_status}
                        {item.simulation_summary?.gas_used
                          ? ` (${item.simulation_summary.gas_used} gas)`
                          : ""}
                      </span>
                    </div>
                    <p className="font-mono text-xs text-zinc-400">
                      Target: {item.to_address} (Chain {item.chain_id})
                    </p>
                    <p className="text-xs text-zinc-200">
                      <span className="font-medium text-zinc-400">
                        AI Reasoning:{" "}
                      </span>
                      {item.reasoning}
                    </p>
                  </div>

                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => onResolve(item.audit_id, "REJECT")}
                      className="rounded-md border border-rose-500/40 bg-rose-500/15 px-3 py-1.5 text-xs font-semibold text-rose-300 transition hover:bg-rose-500/25 disabled:opacity-50"
                    >
                      Reject
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => onResolve(item.audit_id, "APPROVE")}
                      className="rounded-md bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-emerald-500 disabled:opacity-50"
                    >
                      {busy ? "Processing..." : "Approve"}
                    </button>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}
