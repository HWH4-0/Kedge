import assert from "node:assert/strict";
import test from "node:test";
import { computeMemoryImpact, formatIncidentId } from "./memoryImpact.ts";

test("TEST 1: No relevant memories and identical scores reports NO RELEVANT MEMORY and No impact", () => {
  const result = computeMemoryImpact(
    { risk_level: "LOW", risk_score: 10 },
    {
      risk_level: "LOW",
      risk_score: 10,
      cited_incidents: [],
      inspector: {
        total_retrieved: 5,
        relevant_count: 0,
        memories_used: 0,
        hindsight_status: "ok",
      },
      memory_impact: {
        influence_status: "NO RELEVANT MEMORY",
        influence_reason:
          "Retrieved 5 historical record(s), but none matched the files or failure patterns in this PR; the baseline score was preserved.",
      },
    }
  );
  assert.equal(result.hasImpact, false);
  assert.equal(result.scoreDelta, 0);
  assert.equal(result.impactLabel, "No impact");
  assert.equal(result.assessmentChange, "Score unchanged (10/100)");
  assert.equal(result.influenceStatus, "NO RELEVANT MEMORY");
  assert.equal(result.retrievedCount, 5);
  assert.equal(result.relevantCount, 0);
  assert.equal(result.usedCount, 0);
});

test("TEST 2 & 7: Relevant memories retrieved with identical 10/100 scores is NEVER MEMORY-INFLUENCED", () => {
  const result = computeMemoryImpact(
    { risk_level: "LOW", risk_score: 10 },
    {
      risk_level: "LOW",
      risk_score: 10,
      cited_incidents: [
        { id: "inc-1797535346" },
      ],
      inspector: {
        total_retrieved: 10,
        relevant_count: 1,
        memories_used: 1,
        used_incident_ids: ["inc-1797535346"],
        hindsight_status: "ok",
      },
    }
  );
  assert.equal(result.hasImpact, false);
  assert.equal(result.scoreDelta, 0);
  assert.equal(result.impactLabel, "No impact");
  assert.equal(result.assessmentChange, "Score unchanged (10/100)");
  assert.equal(result.influenceStatus, "MEMORY-RETRIEVED, NO MATERIAL IMPACT");
  assert.notEqual(result.influenceStatus, "MEMORY-INFLUENCED");
  assert.match(result.influenceReason, /did not provide sufficient additional risk evidence/i);
});

test("TEST 3: Relevant historical incident increases risk and marks MEMORY-INFLUENCED", () => {
  const result = computeMemoryImpact(
    { risk_level: "LOW", risk_score: 10 },
    {
      risk_level: "LOW",
      risk_score: 15,
      cited_incidents: [{ id: "inc-01" }],
      inspector: {
        total_retrieved: 3,
        relevant_count: 1,
        memories_used: 1,
        used_incident_ids: ["inc-01"],
        hindsight_status: "ok",
      },
    }
  );
  assert.equal(result.hasImpact, true);
  assert.equal(result.scoreDelta, 5);
  assert.equal(result.impactLabel, "Increased risk");
  assert.equal(result.assessmentChange, "Risk increased by +5 pts");
  assert.equal(result.influenceStatus, "MEMORY-INFLUENCED");
  assert.deepEqual(result.usedIncidentIds, ["inc-01"]);
});

test("TEST 4: Relevant historical evidence reduces risk (45/100 -> 15/100) and marks MEMORY-INFLUENCED", () => {
  const result = computeMemoryImpact(
    { risk_level: "MEDIUM", risk_score: 45 },
    {
      risk_level: "LOW",
      risk_score: 15,
      cited_incidents: [{ id: "inc-302" }],
      inspector: {
        total_retrieved: 2,
        relevant_count: 1,
        memories_used: 1,
        used_incident_ids: ["inc-302"],
        hindsight_status: "ok",
      },
    }
  );
  assert.equal(result.hasImpact, true);
  assert.equal(result.scoreDelta, -30);
  assert.equal(result.impactLabel, "Reduced risk");
  assert.equal(result.assessmentChange, "Risk reduced by -30 pts (MEDIUM → LOW)");
  assert.equal(result.influenceStatus, "MEMORY-INFLUENCED");
});

test("TEST 5: Memories retrieved but 0 memories used prevents false MEMORY-INFLUENCED", () => {
  const result = computeMemoryImpact(
    { risk_level: "LOW", risk_score: 10 },
    {
      risk_level: "LOW",
      risk_score: 12,
      cited_incidents: [],
      inspector: {
        total_retrieved: 4,
        relevant_count: 1,
        memories_used: 0,
        used_incident_ids: [],
        hindsight_status: "ok",
      },
    }
  );
  assert.equal(result.hasImpact, false);
  assert.equal(result.influenceStatus, "MEMORY-RETRIEVED, NO MATERIAL IMPACT");
  assert.notEqual(result.influenceStatus, "MEMORY-INFLUENCED");
});

test("TEST 6: Hindsight unavailable returns MEMORY UNAVAILABLE", () => {
  const result = computeMemoryImpact(
    { risk_level: "LOW", risk_score: 14 },
    {
      risk_level: "LOW",
      risk_score: 14,
      cited_incidents: [],
      inspector: {
        total_retrieved: 0,
        relevant_count: 0,
        memories_used: 0,
        hindsight_status: "unavailable",
      },
    }
  );
  assert.equal(result.hasImpact, false);
  assert.equal(result.scoreDelta, 0);
  assert.equal(result.influenceStatus, "MEMORY UNAVAILABLE");
});

test("Missing or invalid scores report Unknown impact, never No impact", () => {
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
    assert.equal(result.influenceStatus, "UNKNOWN");
  }
});

test("formatIncidentId and UUID deduplication prefer human-readable inc-* IDs", () => {
  assert.equal(formatIncidentId("inc-02"), "inc-02");
  assert.equal(
    formatIncidentId("8d54e6cd-277c-4bb3-a5a1-eca6f8ba223d"),
    "mem-8d54e6cd"
  );

  const result = computeMemoryImpact(
    { risk_level: "MEDIUM", risk_score: 42 },
    {
      risk_level: "HIGH",
      risk_score: 78,
      cited_incidents: [
        { id: "inc-02" },
        { id: "8d54e6cd-277c-4bb3-a5a1-eca6f8ba223d" },
      ],
      inspector: {
        total_retrieved: 10,
        relevant_count: 2,
        memories_used: 1,
        used_incident_ids: ["inc-02", "8d54e6cd-277c-4bb3-a5a1-eca6f8ba223d"],
        hindsight_status: "ok",
      },
    }
  );
  assert.deepEqual(result.usedIncidentIds, ["inc-02"]);
  assert.equal(result.influenceStatus, "MEMORY-INFLUENCED");
});
