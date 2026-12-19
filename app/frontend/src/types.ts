export type Identity = {
  id: string;
  role: "customer" | "claims_executive" | "claims_manager";
  label: string;
};
export type Evidence = {
  source: string;
  locator: string;
  text: string;
  document_id: string;
};
export type Reply = {
  answer: string;
  value: string | number | null;
  sources: string[];
  refused: boolean;
  mode: string;
  evidence: Evidence[];
  trace_id?: string | null;
};
export type DocumentRecord = {
  id: string;
  name: string;
  size: number;
  status: string;
  message: string;
  created: string;
  blocks?: { text: string; locator: string }[];
};
export type CorpusDocument = {
  path: string;
  name: string;
  size: number;
  access_level: string;
  status: string;
  message: string;
};
export type DataTable = { name: string; columns: string[] };
export type DataSource = "neon" | "sqlite";
export type DataPage = {
  table: string;
  columns: string[];
  rows: Record<string, unknown>[];
  offset: number;
  limit: number;
  total: number;
  has_more: boolean;
  source?: DataSource;
};
export type RetrievalMode = "hybrid_graph" | "vectorless_ml" | "vectorless_llm";
export type ArchitectureSpec = {
  id: RetrievalMode;
  name: string;
  short_label: string;
  llm_calls_per_query: number;
  system1_zero_llm_pct: number;
  official_score: string;
  custom_score: string;
  scaling: string;
  stage1_ms: Record<string, number>;
  routing_tokens_per_query: Record<string, number>;
  ram_footprint: string;
  summary: string;
  best_for: string;
};
export type DashboardSummary = {
  source: DataSource;
  active_retrieval_mode: RetrievalMode;
  rag_configured: boolean;
  portfolio: {
    policies_count: number;
    total_premium: number;
    avg_idv: number;
    garages_count: number;
    avg_garage_rating: number;
  };
  claims: {
    total: number;
    by_status: {
      status: string;
      count: number;
      estimate_sum: number;
      payable_sum: number;
    }[];
    by_mode: { mode: string; count: number }[];
    settled_count: number;
    settled_estimate_sum: number;
    settled_paid_sum: number;
    loss_containment_saved: number;
    loss_containment_pct: number;
    approved_payable_sum: number;
    in_progress_count: number;
    in_progress_estimate_sum: number;
    rejected_count: number;
    rejected_avoided_sum: number;
    referred_count: number;
    referred_estimate_sum: number;
    referred_sample: {
      claim_no: string;
      loss_city: string;
      cause: string;
      estimate_amount: number;
      intimation_date: string;
    }[];
    fraud_count: number;
    fraud_estimate_sum: number;
  };
  grievances: {
    total: number;
    open_count: number;
    resolved_count: number;
  };
  payments: {
    count: number;
    total_paid: number;
  };
  items_breakdown: {
    total_items: number;
    parts_cost_sum: number;
    labour_cost_sum: number;
    by_material: {
      material: string;
      count: number;
      parts_sum: number;
      labour_sum: number;
    }[];
  };
  top_cities: {
    city: string;
    count: number;
    settled_count: number;
    estimate_sum: number;
  }[];
  infrastructure: {
    database: DataSource;
    storage: string;
    corpus: { ready: number; failed: number };
    uploads_count: number;
    conversations_count: number;
  };
  architectures: ArchitectureSpec[];
};

export type HarnessSpan = {
  span_id: string;
  trace_id: string;
  name: string;
  duration_ms: number;
  status: string;
  attributes: Record<string, unknown>;
};

export type HarnessTrace = {
  trace_id: string;
  created_at: number;
  channel: string;
  user_id: string;
  user_role: string;
  conversation_id?: string | null;
  retrieval_mode: string;
  harness_version: number;
  question: string;
  answer: string;
  value: string | number | null;
  sources: string[];
  refused: boolean;
  total_ms: number;
  stage1_ms: number;
  llm_model: string;
  llm_cached: boolean;
  fallback_hops: number;
  est_tokens: number;
  spans: HarnessSpan[];
  online_eval: {
    all_passed?: boolean;
    checks?: Record<string, boolean>;
    top_rerank_prob?: number;
  };
  needs_review: boolean;
};

export type WorkbenchOverview = {
  active_retrieval_mode: RetrievalMode;
  observability: {
    total_traces: number;
    p50_ms: number;
    p95_ms: number;
    stage1_p50_ms: number;
    zero_llm_pct: number;
    cache_hit_pct: number;
    total_est_tokens: number;
    fallback_rate_pct: number;
    refusal_count: number;
    not_found_count: number;
    invariant_pass_pct: number;
    needs_review_count: number;
    by_channel: Record<string, number>;
    by_mode: Record<string, number>;
    drift_alerts: { severity: string; code: string; message: string }[];
  };
  traces: HarnessTrace[];
  memory: {
    current_harness_version: number;
    current_corpus_fingerprint: string;
    stale_rules_detected: number;
    episodic_sessions: {
      conversation_id: string;
      user_id: string;
      user_role: string;
      claim_ids: string[];
      policy_ids: string[];
      garage_ids: string[];
      last_question: string;
      turn_count: number;
      updated_at: number;
    }[];
    entity_memories: {
      entity_type: string;
      entity_id: string;
      owner_user_id: string;
      min_role: string;
      facts: Record<string, unknown>;
      updated_at: number;
    }[];
    procedural_rules: {
      rule_id: string;
      version_added: number;
      rule_kind: string;
      trigger_pattern: string;
      expansion_or_hint: string;
      pinned_sources: string[];
      corpus_fingerprint: string;
      status: string;
      created_by: string;
      created_at: number;
    }[];
    versions: {
      version: number;
      created_at: number;
      promoted_by: string;
      summary: string;
      active_rules: string[];
      gate_score: string;
      is_current: boolean;
    }[];
  };
  eval_runs: {
    run_id: string;
    created_at: number;
    suite_name: string;
    retrieval_mode: string;
    harness_version: number;
    points_earned: number;
    points_total: number;
    scenarios_passed: number;
    scenarios_total: number;
    median_ms: number;
    root_causes: Record<string, number>;
    details: {
      failures?: {
        scenario: string;
        title: string;
        reason: string;
        root_cause: string;
      }[];
    };
  }[];
  feedback: {
    feedback_id: string;
    trace_id?: string | null;
    created_at: number;
    submitted_by: string;
    submitted_role: string;
    rating: string;
    failure_tag: string;
    question: string;
    original_value: string | number | null;
    expected_value: string | number | null;
    expected_source?: string | null;
    manager_note: string;
    status: string;
    proposed_patch?: {
      rule_id: string;
      rule_kind: string;
      trigger_pattern: string;
      expansion_or_hint: string;
      pinned_sources: string[];
    } | null;
  }[];
};
// Demo customers: the ones the official scenarios ask as (see scenarios/questions.jsonl).
const demoCustomers: [string, string][] = [
  ["CU-11738", "Bengaluru"],
  ["CU-10004", "Pune"],
  ["CU-10006", "Satara"],
  ["CU-10011", "Mumbai"],
  ["CU-10020", "Coimbatore"],
  ["CU-10031", "Hyderabad"],
  ["CU-10625", "Nashik"],
  ["CU-10967", "Nashik"],
  ["CU-11971", "Coimbatore"],
  ["CU-12225", "Delhi"],
  ["CU-12350", "Bengaluru"],
  ["CU-12354", "Pune"],
];

export const identities: Identity[] = [
  ...demoCustomers.map(([id, city]): Identity => ({
    id,
    role: "customer",
    label: `Customer · ${id} · ${city}`,
  })),
  {
    id: "ST-003",
    role: "claims_executive",
    label: "Claims executive · ST-003",
  },
  { id: "ST-031", role: "claims_manager", label: "Claims manager · ST-031" },
];
