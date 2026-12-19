export type RiskLevel = "CRITICAL" | "HIGH" | "MEDIUM" | "LOW";

export interface CitedIncident {
  id: string;
  date: string;
  title: string;
  match_reason: string;
}

export type MemoryRelevanceTier = "direct" | "indirect" | "unrelated";

export type MemoryRecordType =
  | "confirmed_incident"
  | "false_alarm"
  | "unverified_assessment"
  | "historical_feedback";

export interface RecalledMemoryDetail {
  memory_id: string;
  incident_id?: string | null;
  text: string;
  entities?: string[];
  record_type?: MemoryRecordType;
  relevance: MemoryRelevanceTier;
  relevance_reason: string;
  score?: number | null;
  scores?: {
    final?: number | null;
    reranker?: number | null;
    semantic?: number | null;
    keyword?: number | null;
  } | null;
  included_in_analysis: boolean;
  included_as_incident_evidence?: boolean;
}

export interface InspectorData {
  signals_extracted: string[];
  recall_latency_ms: number;
  reflect_latency_ms?: number;
  memories_matched: number;
  memories_used?: number;
  raw_memories: string[];
  total_retrieved?: number;
  relevant_count?: number;
  direct_count?: number;
  indirect_count?: number;
  excluded_count?: number;
  false_alarm_count?: number;
  unverified_count?: number;
  feedback_count?: number;
  supporting_incident_ids?: string[];
  used_incident_ids?: string[];
  false_alarm_matches?: RecalledMemoryDetail[];
  recalled_memories?: RecalledMemoryDetail[];
  hindsight_status?: string;
  memory_error?: string | null;
}

export type MemoryInfluenceStatus =
  | "MEMORY-INFLUENCED"
  | "MEMORY-RETRIEVED, NO MATERIAL IMPACT"
  | "NO RELEVANT MEMORY"
  | "MEMORY UNAVAILABLE"
  | "STATELESS"
  | "UNKNOWN";

export interface MemoryImpact {
  has_impact: boolean;
  impact_label: string;
  assessment_change: string;
  influence_status?: MemoryInfluenceStatus | string;
  influence_reason?: string;
  score_delta: number | null;
  baseline_risk_level: RiskLevel | null;
  baseline_risk_score: number | null;
  false_alarm_context_count?: number;
  memories_retrieved_count?: number;
  memories_relevant_count?: number;
  memories_used_count?: number;
  used_incident_ids?: string[];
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
  memory_impact?: MemoryImpact;
  stateless_assessment?: AnalyzeResponse;
  inspector: InspectorData;
}

export interface IncidentInput {
  title: string;
  error_log: string;
  diff_summary: string;
  fix: string;
  record_type?: MemoryRecordType;
}

export interface IncidentResponse {
  status: string;
  incident_id?: string;
  record_type?: MemoryRecordType;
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
