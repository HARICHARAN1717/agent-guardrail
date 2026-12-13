"use client";

import type { AuditLogItem } from "@/lib/api";

interface AuditLogTableProps {
  items: AuditLogItem[];
  total: number;
  agentFilter: string;
  decisionFilter: string;
  onAgentFilterChange: (value: string) => void;
  onDecisionFilterChange: (value: string) => void;
}

function decisionBadge(decision: string): string {
  switch (decision) {
    case "ALLOW":
      return "bg-emerald-500/15 text-emerald-300 ring-1 ring-emerald-500/30";
    case "BLOCK":
      return "bg-rose-500/20 text-rose-300 ring-1 ring-rose-500/40";
    case "PENDING_APPROVAL":
      return "bg-amber-500/15 text-amber-300 ring-1 ring-amber-500/30";
    default:
      return "bg-zinc-800 text-zinc-300";
  }
}

export function AuditLogTable({
  items,
  total,
  agentFilter,
  decisionFilter,
  onAgentFilterChange,
  onDecisionFilterChange,
}: AuditLogTableProps) {
  return (
    <section className="rounded-xl border border-zinc-800 bg-zinc-900/70 p-5">
      <div className="mb-4 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h2 className="text-lg font-semibold text-zinc-100">
            Live Audit Logs ({total})
          </h2>
          <p className="text-xs text-zinc-400">
            Immutable decision ledger across policy, simulation, and HITL resolutions
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <input
            type="text"
            placeholder="Filter by agent_id..."
            value={agentFilter}
            onChange={(e) => onAgentFilterChange(e.target.value)}
            className="rounded-md border border-zinc-700 bg-zinc-950 px-3 py-1.5 font-mono text-xs text-zinc-100 focus:border-emerald-500 focus:outline-none"
          />
          <select
            value={decisionFilter}
            onChange={(e) => onDecisionFilterChange(e.target.value)}
            className="rounded-md border border-zinc-700 bg-zinc-950 px-3 py-1.5 text-xs text-zinc-100 focus:border-emerald-500 focus:outline-none"
          >
            <option value="ALL">All Decisions</option>
            <option value="ALLOW">ALLOW</option>
            <option value="BLOCK">BLOCK</option>
            <option value="PENDING_APPROVAL">PENDING_APPROVAL</option>
          </select>
        </div>
      </div>

      {items.length === 0 ? (
        <p className="rounded-lg border border-dashed border-zinc-800 p-6 text-center text-sm text-zinc-500">
          No audit log entries match the current filters.
        </p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-zinc-800 text-zinc-400">
                <th className="py-2 pr-4 font-medium">Timestamp</th>
                <th className="py-2 pr-4 font-medium">Agent ID</th>
                <th className="py-2 pr-4 font-medium">Decision</th>
                <th className="py-2 pr-4 font-medium">Value</th>
                <th className="py-2 pr-4 font-medium">Simulation</th>
                <th className="py-2 font-medium">Triggered Rule / Reason</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-800/70">
              {items.map((log) => (
                <tr key={log.id} className="align-top hover:bg-zinc-800/30">
                  <td className="whitespace-nowrap py-2.5 pr-4 font-mono text-zinc-400">
                    {new Date(log.timestamp).toLocaleString()}
                  </td>
                  <td className="whitespace-nowrap py-2.5 pr-4 font-mono text-zinc-200">
                    {log.agent_id}
                  </td>
                  <td className="whitespace-nowrap py-2.5 pr-4">
                    <span
                      className={`inline-block rounded-full px-2 py-0.5 text-[11px] font-semibold ${decisionBadge(
                        log.decision
                      )}`}
                    >
                      {log.decision}
                    </span>
                  </td>
                  <td className="whitespace-nowrap py-2.5 pr-4 font-mono text-zinc-200">
                    ${Number(log.value_usd).toFixed(2)}
                  </td>
                  <td className="whitespace-nowrap py-2.5 pr-4 font-mono text-zinc-400">
                    {log.simulation_status}
                  </td>
                  <td className="py-2.5 text-zinc-300">{log.reason}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
