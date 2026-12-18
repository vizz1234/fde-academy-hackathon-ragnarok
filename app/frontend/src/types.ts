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
export const identities: Identity[] = [
  { id: "CU-11738", role: "customer", label: "Customer · CU-11738" },
  {
    id: "ST-003",
    role: "claims_executive",
    label: "Claims executive · ST-003",
  },
  { id: "ST-031", role: "claims_manager", label: "Claims manager · ST-031" },
];
