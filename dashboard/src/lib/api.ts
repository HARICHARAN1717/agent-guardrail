export const PROXY_API_URL =
  process.env.NEXT_PUBLIC_PROXY_API_URL ?? "http://localhost:8000";

export interface AgentPolicyWithSpend {
  agent_id: string;
  max_tx_usd: string;
  max_daily_usd: string;
  hitl_threshold_usd: string | null;
  allowed_contracts: string[];
  allowed_selectors: string[];
  max_tx_per_minute: number;
  is_frozen: boolean;
  daily_spent_usd: string;
}

export interface PolicyUpsertPayload {
  agent_id: string;
  max_tx_usd: string;
  max_daily_usd: string;
  hitl_threshold_usd: string | null;
  allowed_contracts: string[];
  allowed_selectors: string[];
  max_tx_per_minute: number;
  is_frozen: boolean;
}

export interface AuditLogItem {
  id: string;
  timestamp: string;
  agent_id: string;
  chain_id: number;
  to_address: string;
  value_usd: string;
  data: string;
  reasoning: string;
  decision: "ALLOW" | "BLOCK" | "PENDING_APPROVAL" | string;
  reason: string;
  simulation_status: string;
  simulation_summary: {
    success?: boolean;
    revert_reason?: string | null;
    gas_used?: number;
  } | null;
}

export interface AuditLogListResponse {
  items: AuditLogItem[];
  total: number;
  limit: number;
  offset: number;
}

export interface PendingApprovalItem {
  audit_id: string;
  agent_id: string;
  status: string;
  created_at: string;
  chain_id: number;
  to_address: string;
  value_usd: string;
  data: string;
  reasoning: string;
  reason: string;
  simulation_status: string;
  simulation_summary: {
    success?: boolean;
    revert_reason?: string | null;
    gas_used?: number;
  } | null;
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${PROXY_API_URL}${path}`, {
    ...init,
    cache: "no-store",
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
  });

  if (!response.ok) {
    let message = `Request failed (${response.status})`;
    try {
      const errorBody = (await response.json()) as { detail?: unknown };
      if (typeof errorBody.detail === "string") {
        message = errorBody.detail;
      } else if (errorBody.detail) {
        message = JSON.stringify(errorBody.detail);
      }
    } catch {
      // Preserve fallback message if body is non-JSON.
    }
    throw new Error(message);
  }

  return (await response.json()) as T;
}

export function fetchPolicies(): Promise<AgentPolicyWithSpend[]> {
  return requestJson<AgentPolicyWithSpend[]>("/v1/policies");
}

export function upsertPolicy(
  payload: PolicyUpsertPayload
): Promise<AgentPolicyWithSpend> {
  return requestJson<AgentPolicyWithSpend>("/v1/policies", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function toggleAgentFreeze(
  agentId: string,
  freeze: boolean
): Promise<{ agent_id: string; is_frozen: boolean }> {
  const action = freeze ? "freeze" : "unfreeze";
  return requestJson<{ agent_id: string; is_frozen: boolean }>(
    `/v1/agents/${encodeURIComponent(agentId)}/${action}`,
    { method: "POST" }
  );
}

export function fetchPendingApprovals(): Promise<PendingApprovalItem[]> {
  return requestJson<PendingApprovalItem[]>("/v1/approvals/pending");
}

export function resolveApproval(
  auditId: string,
  action: "APPROVE" | "REJECT",
  note?: string
): Promise<{ audit_id: string; status: string; decision: string }> {
  return requestJson<{ audit_id: string; status: string; decision: string }>(
    `/v1/approvals/${encodeURIComponent(auditId)}/resolve`,
    {
      method: "POST",
      body: JSON.stringify({ action, note: note || null }),
    }
  );
}

export function fetchAuditLogs(params: {
  agentId?: string;
  decision?: string;
  limit?: number;
  offset?: number;
}): Promise<AuditLogListResponse> {
  const qs = new URLSearchParams();
  if (params.agentId) qs.set("agent_id", params.agentId);
  if (params.decision && params.decision !== "ALL") {
    qs.set("decision", params.decision);
  }
  qs.set("limit", String(params.limit ?? 25));
  qs.set("offset", String(params.offset ?? 0));
  return requestJson<AuditLogListResponse>(`/v1/audit-logs?${qs.toString()}`);
}
