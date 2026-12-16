export type RiskLevel = "CRITICAL" | "HIGH" | "MEDIUM" | "LOW";

export interface CitedIncident {
  id: string;
  date: string;
  title: string;
  match_reason: string;
}

export interface InspectorData {
  signals_extracted: string[];
  recall_latency_ms: number;
  reflect_latency_ms?: number;
  memories_matched: number;
  raw_memories: string[];
}

export interface AnalyzeResponse {
  risk_level: RiskLevel;
  risk_score: number;
  headline: string;
  explanation: string;
  blast_radius?: string[];
  pattern_insight?: string;
  checklist: string[];
  cited_incidents: CitedIncident[];
  inspector: InspectorData;
}

export interface IncidentInput {
  title: string;
  error_log: string;
  diff_summary: string;
  fix: string;
}

export interface IncidentResponse {
  status: string;
  latency_ms: number;
}

export interface SeedResponse {
  seeded: number;
}

export interface MemoryEvent {
  id: string;
  timestamp: string;
  operation: "RECALL" | "RETAIN" | "SEED";
  query_or_title: string;
  latency_ms: number;
  matched_count?: number;
  signals?: string[];
  snippets?: string[];
}

export interface PresetDiff {
  id: string;
  label: string;
  service: string;
  prTitle: string;
  diff: string;
}

export interface RetainedMemoryItem {
  id: string;
  text: string;
  date: string;
  entities: string[];
}

export interface MemoriesResponse {
  total: number;
  memories: RetainedMemoryItem[];
}
