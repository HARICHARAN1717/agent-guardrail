"use client";

import { useCallback, useEffect, useState } from "react";
import { AgentOverview } from "@/components/AgentOverview";
import { AuditLogTable } from "@/components/AuditLogTable";
import { PendingApprovals } from "@/components/PendingApprovals";
import { PolicyEditor } from "@/components/PolicyEditor";
import {
  type AgentPolicyWithSpend,
  type AuditLogItem,
  type PendingApprovalItem,
  type PolicyUpsertPayload,
  fetchAuditLogs,
  fetchPendingApprovals,
  fetchPolicies,
  resolveApproval,
  toggleAgentFreeze,
  upsertPolicy,
} from "@/lib/api";

export default function Home() {
  const [policies, setPolicies] = useState<AgentPolicyWithSpend[]>([]);
  const [pending, setPending] = useState<PendingApprovalItem[]>([]);
  const [auditLogs, setAuditLogs] = useState<AuditLogItem[]>([]);
  const [auditTotal, setAuditTotal] = useState(0);

  const [selectedPolicy, setSelectedPolicy] =
    useState<AgentPolicyWithSpend | null>(null);
  const [agentFilter, setAgentFilter] = useState("");
  const [decisionFilter, setDecisionFilter] = useState("ALL");
  const [autoRefresh, setAutoRefresh] = useState(true);

  const [loading, setLoading] = useState(true);
  const [savingPolicy, setSavingPolicy] = useState(false);
  const [busyAgentId, setBusyAgentId] = useState<string | null>(null);
  const [resolvingId, setResolvingId] = useState<string | null>(null);
  const [banner, setBanner] = useState<{
    kind: "error" | "success";
    message: string;
  } | null>(null);

  const refreshAll = useCallback(async () => {
    try {
      const [policyList, pendingList, auditData] = await Promise.all([
        fetchPolicies(),
        fetchPendingApprovals(),
        fetchAuditLogs({
          agentId: agentFilter.trim() || undefined,
          decision: decisionFilter,
          limit: 50,
          offset: 0,
        }),
      ]);
      setPolicies(policyList);
      setPending(pendingList);
      setAuditLogs(auditData.items);
      setAuditTotal(auditData.total);
    } catch (err) {
      setBanner({
        kind: "error",
        message:
          err instanceof Error
            ? err.message
            : "Unable to reach proxy-api backend",
      });
    } finally {
      setLoading(false);
    }
  }, [agentFilter, decisionFilter]);

  useEffect(() => {
    let active = true;
    async function loadInitial() {
      try {
        const [policyList, pendingList, auditData] = await Promise.all([
          fetchPolicies(),
          fetchPendingApprovals(),
          fetchAuditLogs({
            agentId: agentFilter.trim() || undefined,
            decision: decisionFilter,
            limit: 50,
            offset: 0,
          }),
        ]);
        if (!active) return;
        setPolicies(policyList);
        setPending(pendingList);
        setAuditLogs(auditData.items);
        setAuditTotal(auditData.total);
      } catch (err) {
        if (!active) return;
        setBanner({
          kind: "error",
          message:
            err instanceof Error
              ? err.message
              : "Unable to reach proxy-api backend",
        });
      } finally {
        if (active) setLoading(false);
      }
    }
    void loadInitial();
    return () => {
      active = false;
    };
  }, [agentFilter, decisionFilter]);

  useEffect(() => {
    if (!autoRefresh) return;
    const timer = setInterval(() => {
      void refreshAll();
    }, 5000);
    return () => clearInterval(timer);
  }, [autoRefresh, refreshAll]);

  async function handleToggleFreeze(agentId: string, freeze: boolean) {
    setBusyAgentId(agentId);
    setBanner(null);
    try {
      await toggleAgentFreeze(agentId, freeze);
      setBanner({
        kind: "success",
        message: `Agent ${agentId} ${freeze ? "frozen" : "unfrozen"} successfully.`,
      });
      await refreshAll();
    } catch (err) {
      setBanner({
        kind: "error",
        message: err instanceof Error ? err.message : "Failed to update freeze state",
      });
    } finally {
      setBusyAgentId(null);
    }
  }

  async function handleSavePolicy(payload: PolicyUpsertPayload) {
    setSavingPolicy(true);
    setBanner(null);
    try {
      await upsertPolicy(payload);
      setBanner({
        kind: "success",
        message: `Saved policy for ${payload.agent_id}.`,
      });
      await refreshAll();
    } catch (err) {
      setBanner({
        kind: "error",
        message: err instanceof Error ? err.message : "Failed to save policy",
      });
    } finally {
      setSavingPolicy(false);
    }
  }

  async function handleResolveApproval(
    auditId: string,
    action: "APPROVE" | "REJECT"
  ) {
    setResolvingId(auditId);
    setBanner(null);
    try {
      await resolveApproval(auditId, action);
      setBanner({
        kind: "success",
        message: `Approval ${auditId} ${
          action === "APPROVE" ? "approved" : "rejected"
        }.`,
      });
      await refreshAll();
    } catch (err) {
      setBanner({
        kind: "error",
        message: err instanceof Error ? err.message : "Failed to resolve approval",
      });
    } finally {
      setResolvingId(null);
    }
  }

  return (
    <div className="min-h-screen bg-zinc-950 text-zinc-100">
      <header className="border-b border-zinc-800 bg-zinc-900/60 backdrop-blur">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4 px-6 py-4">
          <div>
            <h1 className="text-xl font-semibold tracking-tight text-zinc-50">
              AI Agent Guardrail — Admin Dashboard
            </h1>
            <p className="text-xs text-zinc-400">
              Policy enforcement, pre-execution simulation telemetry, HITL approvals & kill-switch
            </p>
          </div>

          <div className="flex items-center gap-3">
            <label className="flex items-center gap-2 text-xs text-zinc-300">
              <input
                type="checkbox"
                checked={autoRefresh}
                onChange={(e) => setAutoRefresh(e.target.checked)}
                className="h-4 w-4 rounded border-zinc-700 bg-zinc-950 accent-emerald-500"
              />
              Auto-refresh (5s)
            </label>
            <button
              type="button"
              onClick={() => void refreshAll()}
              className="rounded-md border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs font-medium text-zinc-200 transition hover:bg-zinc-800"
            >
              {loading ? "Loading..." : "Refresh"}
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-7xl space-y-6 px-6 py-6">
        {banner && (
          <div
            className={`rounded-lg border px-4 py-3 text-xs ${
              banner.kind === "error"
                ? "border-rose-500/40 bg-rose-500/10 text-rose-200"
                : "border-emerald-500/40 bg-emerald-500/10 text-emerald-200"
            }`}
          >
            {banner.message}
          </div>
        )}

        <AgentOverview
          policies={policies}
          pendingCount={pending.length}
          busyAgentId={busyAgentId}
          onToggleFreeze={handleToggleFreeze}
          onSelectForEdit={setSelectedPolicy}
        />

        <div className="grid grid-cols-1 gap-6 xl:grid-cols-2">
          <PolicyEditor
            key={selectedPolicy?.agent_id ?? "default"}
            selectedPolicy={selectedPolicy}
            saving={savingPolicy}
            onSave={handleSavePolicy}
          />
          <PendingApprovals
            items={pending}
            resolvingId={resolvingId}
            onResolve={handleResolveApproval}
          />
        </div>

        <AuditLogTable
          items={auditLogs}
          total={auditTotal}
          agentFilter={agentFilter}
          decisionFilter={decisionFilter}
          onAgentFilterChange={setAgentFilter}
          onDecisionFilterChange={setDecisionFilter}
        />
      </main>
    </div>
  );
}
