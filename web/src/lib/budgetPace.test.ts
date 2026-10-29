import { describe, expect, it } from "vitest";
import { paceNote } from "./budgetPace";
import type { Budget } from "./api";

const budget = (changes: Partial<Budget> = {}): Budget => ({
  category: "FOOD", label: "Food", monthly_limit: 100, spent: 50, remaining: 50,
  pct: 50, by_person: null, projected_spend: 120, projected_exceed_date: "2026-10-29", ...changes,
});

describe("paceNote", () => {
  it("keeps quiet for no spending and unremarkable projections", () => {
    expect(paceNote(budget({ spent: 0 }))).toBeNull();
    expect(paceNote(budget({ projected_spend: 80, projected_exceed_date: null }))).toBeNull();
  });

  it("does not predict an exceed date after the budget is already over", () => {
    expect(paceNote(budget({ spent: 110, remaining: -10, pct: 110 }))).toBe("On pace for $120.00");
  });

  it("flags a future projected overage", () => {
    expect(paceNote(budget())).toBe("On pace for $120.00 · over by ~Oct 29");
  });
});
