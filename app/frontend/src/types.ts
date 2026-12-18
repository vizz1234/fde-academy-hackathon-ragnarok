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
export const identities: Identity[] = [
  { id: "CU-11738", role: "customer", label: "Customer · CU-11738" },
  {
    id: "ST-003",
    role: "claims_executive",
    label: "Claims executive · ST-003",
  },
  { id: "ST-031", role: "claims_manager", label: "Claims manager · ST-031" },
];
