export class GuardrailError extends Error {
  public readonly reason: string;
  public readonly auditId?: string;
  public readonly decision?: string;

  constructor(
    message: string,
    opts?: { reason?: string; auditId?: string; decision?: string }
  ) {
    super(message);
    this.name = new.target.name;
    this.reason = opts?.reason ?? message;
    this.auditId = opts?.auditId;
    this.decision = opts?.decision;
  }
}

export class GuardrailBlockedError extends GuardrailError {}

export class GuardrailPendingApprovalError extends GuardrailError {}

export interface GuardrailClientOptions {
  baseUrl: string;
  agentId: string;
  apiKey?: string;
  timeoutMs?: number;
  fetchImpl?: typeof fetch;
}

export interface EvaluateIntentParams {
  chainId: number;
  to: string;
  valueUsd: number | string;
  data?: string;
  reasoning?: string;
  fromAddress?: string;
}

export interface ExecuteIntentParams extends EvaluateIntentParams {
  vaultAddress?: string;
  valueWei?: number | string;
  nonce?: number;
  gasLimit?: number;
  maxFeePerGasWei?: number | string;
  maxPriorityFeePerGasWei?: number | string;
}

export interface IntentDecision {
  decision: "ALLOW";
  reason: string;
  auditId: string;
}

export interface SignedTransaction {
  rawTransaction: string;
  txHash: string;
  signerAddress: string;
  provider: string;
}

export interface ExecuteResult extends IntentDecision {
  signedTx: SignedTransaction | null;
}

interface RawProxyResponse {
  decision?: string;
  reason?: string;
  audit_id?: string;
  signed_tx?: {
    raw_transaction: string;
    tx_hash: string;
    signer_address: string;
    provider: string;
  } | null;
}

export class GuardrailClient {
  private readonly baseUrl: string;
  private readonly agentId: string;
  private readonly apiKey?: string;
  private readonly timeoutMs: number;
  private readonly fetchImpl: typeof fetch;

  constructor(options: GuardrailClientOptions) {
    this.baseUrl = options.baseUrl.replace(/\/+$/, "");
    this.agentId = options.agentId;
    this.apiKey = options.apiKey;
    this.timeoutMs = options.timeoutMs ?? 10_000;
    this.fetchImpl = options.fetchImpl ?? fetch;
  }

  private async postJson(
    path: string,
    payload: Record<string, unknown>
  ): Promise<RawProxyResponse> {
    const headers: Record<string, string> = {
      "Content-Type": "application/json",
    };
    if (this.apiKey) {
      headers["X-API-Key"] = this.apiKey;
    }

    let response: Response;
    try {
      response = await this.fetchImpl(`${this.baseUrl}${path}`, {
        method: "POST",
        headers,
        body: JSON.stringify(payload),
        signal: AbortSignal.timeout(this.timeoutMs),
      });
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      throw new GuardrailBlockedError(
        `Guardrail proxy unavailable or timed out: ${msg}`,
        { reason: `PROXY_UNAVAILABLE: ${msg}`, decision: "BLOCK" }
      );
    }

    if (!response.ok) {
      throw new GuardrailBlockedError(
        `Guardrail proxy returned HTTP ${response.status}`,
        { reason: `HTTP_${response.status}`, decision: "BLOCK" }
      );
    }

    try {
      return (await response.json()) as RawProxyResponse;
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      throw new GuardrailBlockedError(
        `Invalid JSON from guardrail proxy: ${msg}`,
        { reason: "INVALID_PROXY_RESPONSE", decision: "BLOCK" }
      );
    }
  }

  private assertAllowed(body: RawProxyResponse): IntentDecision {
    const decision = body.decision ?? "BLOCK";
    const reason = body.reason ?? "Blocked by guardrail";
    const auditId = body.audit_id ?? "";

    if (decision === "ALLOW") {
      return { decision: "ALLOW", reason, auditId };
    }
    if (decision === "PENDING_APPROVAL") {
      throw new GuardrailPendingApprovalError(
        `Guardrail HITL approval required: ${reason}`,
        { reason, auditId, decision }
      );
    }
    throw new GuardrailBlockedError(`Guardrail blocked transaction: ${reason}`, {
      reason,
      auditId,
      decision,
    });
  }

  async evaluateIntent(params: EvaluateIntentParams): Promise<IntentDecision> {
    const body = await this.postJson("/v1/evaluate-intent", {
      agent_id: this.agentId,
      chain_id: params.chainId,
      from_address: params.fromAddress ?? null,
      to: params.to,
      value_usd: params.valueUsd,
      data: params.data ?? "0x",
      reasoning: params.reasoning ?? "",
    });
    return this.assertAllowed(body);
  }

  async executeIntent(params: ExecuteIntentParams): Promise<ExecuteResult> {
    const body = await this.postJson("/v1/execute-intent", {
      agent_id: this.agentId,
      chain_id: params.chainId,
      from_address: params.fromAddress ?? null,
      vault_address: params.vaultAddress ?? null,
      to: params.to,
      value_usd: params.valueUsd,
      value_wei: params.valueWei ?? 0,
      data: params.data ?? "0x",
      reasoning: params.reasoning ?? "",
      nonce: params.nonce ?? 0,
      gas_limit: params.gasLimit ?? 210_000,
      max_fee_per_gas_wei: params.maxFeePerGasWei ?? 1_000_000_000,
      max_priority_fee_per_gas_wei: params.maxPriorityFeePerGasWei ?? 100_000_000,
    });
    const base = this.assertAllowed(body);
    return {
      ...base,
      signedTx: body.signed_tx
        ? {
            rawTransaction: body.signed_tx.raw_transaction,
            txHash: body.signed_tx.tx_hash,
            signerAddress: body.signed_tx.signer_address,
            provider: body.signed_tx.provider,
          }
        : null,
    };
  }
}
