export type Role = "viewer" | "analyst" | "manager" | "admin";
export const RANK: Record<Role, number> = { viewer: 1, analyst: 2, manager: 3, admin: 4 };

export type Me = {
  id: string; email: string; name: string; role: Role; is_super_admin: boolean;
  organization: { id: string; name: string; plan: string; currency: string };
  organizations: { id: string; name: string; role: Role }[];
};

export type Column = {
  name: string; original: string; type: string; missing: number; distinct: number;
  samples: string[]; description: string; min?: string; max?: string;
};

export type Dataset = {
  id: string; name: string; table_name: string; current_version: number; status: string;
  progress: number; error: string | null; row_count: number; health_score: number | null; created_at: string;
  columns?: Column[];
  summary?: { duplicate_rows: number; malformed_rows: number; missing_cells: number;
    primary_key_candidates: string[]; warnings: string[]; encoding: string; delimiter: string };
  versions?: { version: number; status: string; rows: number; filename: string; created_at: string }[];
};

export type Row = Record<string, string | number | boolean | null>;

export type Answer = {
  run_id: string; conversation_id: string; question: string; resolved_question: string; sql: string;
  columns: string[]; rows: Row[]; row_count: number; truncated: boolean; explanation: string;
  grounded: boolean; status: "ok" | "refused" | "failed"; cached: boolean;
  chart: { type: string; x?: string; y?: string; series?: string; data?: Row[] };
  analysis: { kpis: { label: string; value: number }[]; insights: string[]; recommendations: string[];
    anomalies: Row[]; forecast: { value: number; method: string } | null };
  timings: { total_ms: number; llm_ms: number; sql_ms: number };
};
