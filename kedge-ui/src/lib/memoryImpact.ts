export type DerivedInfluenceStatus =
  | "MEMORY-INFLUENCED"
  | "MEMORY-RETRIEVED, NO MATERIAL IMPACT"
  | "NO RELEVANT MEMORY"
  | "MEMORY UNAVAILABLE"
  | "UNKNOWN";

export interface AssessmentInspectorLike {
  total_retrieved?: number | null;
  relevant_count?: number | null;
  memories_matched?: number | null;
  memories_used?: number | null;
  false_alarm_count?: number | null;
  hindsight_status?: string | null;
  supporting_incident_ids?: string[] | null;
  used_incident_ids?: string[] | null;
}

export interface AssessmentBackendImpactLike {
  influence_status?: string | null;
  influence_reason?: string | null;
  memories_retrieved_count?: number | null;
  memories_relevant_count?: number | null;
  memories_used_count?: number | null;
  used_incident_ids?: string[] | null;
}

export interface ScoreAssessmentLike {
  risk_score?: number | null;
  risk_level?: string | null;
  cited_incidents?: Array<{ id?: string | null }> | null;
  inspector?: AssessmentInspectorLike | null;
  memory_impact?: AssessmentBackendImpactLike | null;
}

export interface ComputedMemoryImpact {
  hasImpact: boolean;
  scoreDelta: number | null;
  impactLabel: "No impact" | "Increased risk" | "Reduced risk" | "Unknown impact";
  assessmentChange: string;
  influenceStatus: DerivedInfluenceStatus;
  influenceReason: string;
  retrievedCount: number;
  relevantCount: number;
  usedCount: number;
  usedIncidentIds: string[];
}

function isValidScore(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

const UUID_REGEX = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export function formatIncidentId(id: string): string {
  const clean = (id || "").trim();
  if (!clean) return clean;
  if (UUID_REGEX.test(clean)) {
    return `mem-${clean.slice(0, 8)}`;
  }
  return clean;
}

function deduplicateIncidentIds(ids: string[]): string[] {
  const seen = new Set<string>();
  const humanIds: string[] = [];
  const uuidIds: string[] = [];
  for (const raw of ids) {
    const clean = (raw || "").trim();
    if (!clean) continue;
    const norm = clean.toLowerCase();
    if (seen.has(norm)) continue;
    seen.add(norm);
    if (UUID_REGEX.test(clean)) {
      uuidIds.push(clean);
    } else {
      humanIds.push(clean);
    }
  }
  // Prefer human-readable inc-* identifiers; keep raw UUIDs only if no human IDs exist
  return humanIds.length > 0 ? humanIds : uuidIds;
}

/**
 * Derive numerical impact and truthful 4-state influence status from final
 * displayed risk scores and backend evidence counts.
 * Never claims MEMORY-INFLUENCED when scores are identical or memory evidence is absent.
 */
export function computeMemoryImpact(
  withoutMemory?: ScoreAssessmentLike | null,
  withMemory?: ScoreAssessmentLike | null
): ComputedMemoryImpact {
  const baselineScore = withoutMemory?.risk_score;
  const memoryScore = withMemory?.risk_score;
  const inspector = withMemory?.inspector;
  const backendImpact = withMemory?.memory_impact;

  const retrievedCount =
    backendImpact?.memories_retrieved_count ??
    inspector?.total_retrieved ??
    inspector?.memories_matched ??
    0;
  const relevantCount =
    backendImpact?.memories_relevant_count ??
    inspector?.relevant_count ??
    inspector?.memories_matched ??
    0;
  const falseAlarmCount = inspector?.false_alarm_count ?? 0;

  const citedIds = (withMemory?.cited_incidents ?? [])
    .map((c) => (c?.id ? String(c.id).trim() : ""))
    .filter(Boolean);
  const rawUsedIds =
    backendImpact?.used_incident_ids && backendImpact.used_incident_ids.length > 0
      ? backendImpact.used_incident_ids
      : inspector?.used_incident_ids && inspector.used_incident_ids.length > 0
      ? inspector.used_incident_ids
      : citedIds;
  const usedIncidentIds = deduplicateIncidentIds(rawUsedIds);

  const usedCount =
    backendImpact?.memories_used_count ??
    inspector?.memories_used ??
    usedIncidentIds.length;

  const hindsightUnavailable =
    inspector?.hindsight_status === "unavailable" ||
    backendImpact?.influence_status === "MEMORY UNAVAILABLE";

  if (!isValidScore(baselineScore) || !isValidScore(memoryScore)) {
    return {
      hasImpact: false,
      scoreDelta: null,
      impactLabel: "Unknown impact",
      assessmentChange: "Score unavailable",
      influenceStatus: hindsightUnavailable ? "MEMORY UNAVAILABLE" : "UNKNOWN",
      influenceReason: hindsightUnavailable
        ? "Hindsight memory service was unavailable and a risk score was missing."
        : "One or more risk scores were unavailable, so memory impact could not be computed.",
      retrievedCount,
      relevantCount,
      usedCount,
      usedIncidentIds,
    };
  }

  const scoreDelta = memoryScore - baselineScore;
  const baselineLevel = withoutMemory?.risk_level;
  const memoryLevel = withMemory?.risk_level;
  const levelChanged = Boolean(
    baselineLevel && memoryLevel && baselineLevel !== memoryLevel
  );
  const levelTransition = levelChanged
    ? ` (${baselineLevel} → ${memoryLevel})`
    : "";

  if (hindsightUnavailable) {
    return {
      hasImpact: false,
      scoreDelta: 0,
      impactLabel: "No impact",
      assessmentChange: `Score unchanged (${memoryScore}/100)`,
      influenceStatus: "MEMORY UNAVAILABLE",
      influenceReason:
        backendImpact?.influence_reason ||
        "Hindsight memory service was unavailable, so this verdict reflects stateless code analysis only.",
      retrievedCount,
      relevantCount: 0,
      usedCount: 0,
      usedIncidentIds: [],
    };
  }

  const hasMaterialChange = scoreDelta !== 0 || levelChanged;
  const hasVerifiedEvidence =
    relevantCount > 0 || usedCount > 0 || falseAlarmCount > 0;

  if (hasMaterialChange && hasVerifiedEvidence && usedCount > 0) {
    const impactLabel =
      scoreDelta > 0
        ? "Increased risk"
        : scoreDelta < 0
        ? "Reduced risk"
        : "No impact";
    const assessmentChange =
      scoreDelta > 0
        ? `Risk increased by +${scoreDelta} pts${levelTransition}`
        : scoreDelta < 0
        ? `Risk reduced by -${Math.abs(scoreDelta)} pts${levelTransition}`
        : `Score unchanged (${memoryScore}/100)`;
    const defaultReason =
      scoreDelta > 0
        ? `Relevant historical incident evidence (${usedIncidentIds.join(", ") || "matched memory"}) increased the risk score by +${scoreDelta} pts${levelTransition}.`
        : scoreDelta < 0
        ? `Relevant historical evidence (${usedIncidentIds.join(", ") || "matched memory"}) reduced the risk score by -${Math.abs(scoreDelta)} pts${levelTransition}.`
        : `Relevant historical evidence changed the risk category${levelTransition}.`;

    return {
      hasImpact: true,
      scoreDelta,
      impactLabel,
      assessmentChange,
      influenceStatus: "MEMORY-INFLUENCED",
      influenceReason:
        backendImpact?.influence_status === "MEMORY-INFLUENCED" &&
        backendImpact?.influence_reason
          ? backendImpact.influence_reason
          : defaultReason,
      retrievedCount,
      relevantCount,
      usedCount,
      usedIncidentIds,
    };
  }

  const impactLabel =
    scoreDelta > 0
      ? "Increased risk"
      : scoreDelta < 0
      ? "Reduced risk"
      : "No impact";
  const assessmentChange =
    scoreDelta > 0
      ? `Risk increased by +${scoreDelta} pts${levelTransition}`
      : scoreDelta < 0
      ? `Risk reduced by -${Math.abs(scoreDelta)} pts${levelTransition}`
      : `Score unchanged (${memoryScore}/100)`;

  if (relevantCount > 0 || falseAlarmCount > 0) {
    const defaultNoImpactReason =
      relevantCount > 0 && usedCount === 0
        ? "Historical incident evidence was retrieved, but it was not cited as actionable risk evidence; the baseline score was preserved."
        : falseAlarmCount > 0 && relevantCount === 0
        ? "Similar historical false-alarm feedback was retrieved, and no confirmed incident evidence changed the baseline score."
        : "Historical incident evidence was retrieved, but it did not provide sufficient additional risk evidence to change the baseline score.";

    return {
      hasImpact: false,
      scoreDelta,
      impactLabel,
      assessmentChange,
      influenceStatus: "MEMORY-RETRIEVED, NO MATERIAL IMPACT",
      influenceReason:
        backendImpact?.influence_status ===
          "MEMORY-RETRIEVED, NO MATERIAL IMPACT" &&
        backendImpact?.influence_reason
          ? backendImpact.influence_reason
          : defaultNoImpactReason,
      retrievedCount,
      relevantCount,
      usedCount,
      usedIncidentIds,
    };
  }

  const defaultNoRelevantReason =
    retrievedCount > 0
      ? `Retrieved ${retrievedCount} historical record(s), but none matched the files or failure patterns in this PR; the baseline score was preserved.`
      : "No relevant historical incident evidence was found for this PR; the baseline score was preserved.";

  return {
    hasImpact: false,
    scoreDelta,
    impactLabel,
    assessmentChange,
    influenceStatus: "NO RELEVANT MEMORY",
    influenceReason:
      backendImpact?.influence_status === "NO RELEVANT MEMORY" &&
      backendImpact?.influence_reason
        ? backendImpact.influence_reason
        : defaultNoRelevantReason,
    retrievedCount,
    relevantCount,
    usedCount: 0,
    usedIncidentIds: [],
  };
}
