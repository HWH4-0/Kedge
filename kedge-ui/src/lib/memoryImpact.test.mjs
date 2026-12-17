import assert from "node:assert/strict";
import test from "node:test";
import { computeMemoryImpact } from "./memoryImpact.ts";

test("10/100 vs 10/100 reports No impact and Score unchanged (10/100)", () => {
  const result = computeMemoryImpact(
    { risk_level: "LOW", risk_score: 10 },
    { risk_level: "LOW", risk_score: 10 }
  );
  assert.equal(result.hasImpact, false);
  assert.equal(result.scoreDelta, 0);
  assert.equal(result.impactLabel, "No impact");
  assert.equal(result.assessmentChange, "Score unchanged (10/100)");
});

test("10/100 vs 15/100 reports Increased risk (+5)", () => {
  const result = computeMemoryImpact(
    { risk_level: "LOW", risk_score: 10 },
    { risk_level: "LOW", risk_score: 15 }
  );
  assert.equal(result.hasImpact, true);
  assert.equal(result.scoreDelta, 5);
  assert.equal(result.impactLabel, "Increased risk");
  assert.equal(result.assessmentChange, "Risk increased by +5 pts");
});

test("45/100 vs 15/100 reports Reduced risk (-30)", () => {
  const result = computeMemoryImpact(
    { risk_level: "MEDIUM", risk_score: 45 },
    { risk_level: "LOW", risk_score: 15 }
  );
  assert.equal(result.hasImpact, true);
  assert.equal(result.scoreDelta, -30);
  assert.equal(result.impactLabel, "Reduced risk");
  assert.equal(result.assessmentChange, "Risk reduced by -30 pts (MEDIUM → LOW)");
});

test("retrieved and cited memories with identical scores still report No impact", () => {
  const withoutMemory = {
    risk_level: "LOW",
    risk_score: 10,
    cited_incidents: [],
    inspector: { total_retrieved: 0, relevant_count: 0 },
  };
  const withMemory = {
    risk_level: "LOW",
    risk_score: 10,
    cited_incidents: [
      {
        id: "inc-1797535346",
        date: "2 days ago",
        title: "FastAPI encoder check",
        match_reason: "fastapi/encoders.py",
      },
    ],
    memory_impact: {
      has_impact: true,
      impact_label: "Memory-influenced",
      assessment_change: "Cited inc-1797535346",
      score_delta: 0,
    },
    inspector: { total_retrieved: 10, relevant_count: 1 },
  };

  const result = computeMemoryImpact(withoutMemory, withMemory);
  assert.equal(result.hasImpact, false);
  assert.equal(result.scoreDelta, 0);
  assert.equal(result.impactLabel, "No impact");
  assert.equal(result.assessmentChange, "Score unchanged (10/100)");
});

test("zero relevant memories and identical scores reports No impact", () => {
  const withoutMemory = { risk_level: "LOW", risk_score: 10 };
  const withMemory = {
    risk_level: "LOW",
    risk_score: 10,
    cited_incidents: [],
    inspector: { total_retrieved: 10, relevant_count: 0, excluded_count: 10 },
  };

  const result = computeMemoryImpact(withoutMemory, withMemory);
  assert.equal(result.hasImpact, false);
  assert.equal(result.scoreDelta, 0);
  assert.equal(result.impactLabel, "No impact");
  assert.equal(result.assessmentChange, "Score unchanged (10/100)");
});

test("missing or invalid scores report Unknown impact, never No impact", () => {
  const badCases = [
    [{ risk_score: undefined }, { risk_score: 10 }],
    [{ risk_score: 10 }, { risk_score: null }],
    [{ risk_score: Number.NaN }, { risk_score: 10 }],
    [{ risk_score: 10 }, { risk_score: Number.POSITIVE_INFINITY }],
    [{ risk_score: "10" }, { risk_score: 10 }],
    [null, { risk_score: 10 }],
  ];

  for (const [a, b] of badCases) {
    const result = computeMemoryImpact(a, b);
    assert.equal(result.hasImpact, false);
    assert.equal(result.scoreDelta, null);
    assert.equal(result.impactLabel, "Unknown impact");
    assert.notEqual(result.impactLabel, "No impact");
  }
});
