export interface ScoreAssessmentLike {
  risk_score?: number | null;
  risk_level?: string | null;
}

export interface ComputedMemoryImpact {
  hasImpact: boolean;
  scoreDelta: number | null;
  impactLabel: "No impact" | "Increased risk" | "Reduced risk" | "Unknown impact";
  assessmentChange: string;
}

function isValidScore(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

/**
 * Derive memory impact strictly from the numerical difference between
 * final displayed risk scores (`withMemory.risk_score - withoutMemory.risk_score`).
 */
export function computeMemoryImpact(
  withoutMemory?: ScoreAssessmentLike | null,
  withMemory?: ScoreAssessmentLike | null
): ComputedMemoryImpact {
  const baselineScore = withoutMemory?.risk_score;
  const memoryScore = withMemory?.risk_score;

  if (!isValidScore(baselineScore) || !isValidScore(memoryScore)) {
    return {
      hasImpact: false,
      scoreDelta: null,
      impactLabel: "Unknown impact",
      assessmentChange: "Score unavailable",
    };
  }

  const scoreDelta = memoryScore - baselineScore;
  const baselineLevel = withoutMemory?.risk_level;
  const memoryLevel = withMemory?.risk_level;
  const levelTransition =
    baselineLevel && memoryLevel && baselineLevel !== memoryLevel
      ? ` (${baselineLevel} → ${memoryLevel})`
      : "";

  if (scoreDelta === 0) {
    return {
      hasImpact: false,
      scoreDelta: 0,
      impactLabel: "No impact",
      assessmentChange: `Score unchanged (${memoryScore}/100)`,
    };
  }

  if (scoreDelta > 0) {
    return {
      hasImpact: true,
      scoreDelta,
      impactLabel: "Increased risk",
      assessmentChange: `Risk increased by +${scoreDelta} pts${levelTransition}`,
    };
  }

  return {
    hasImpact: true,
    scoreDelta,
    impactLabel: "Reduced risk",
    assessmentChange: `Risk reduced by -${Math.abs(scoreDelta)} pts${levelTransition}`,
  };
}
