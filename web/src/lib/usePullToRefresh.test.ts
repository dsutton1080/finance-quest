import { describe, expect, it } from "vitest";
import { PULL_THRESHOLD, pullDistance, shouldEngagePull } from "./usePullToRefresh";

describe("pull to refresh gesture decisions", () => {
  it("uses resistance and a release threshold", () => {
    expect(pullDistance(140)).toBe(PULL_THRESHOLD);
    expect(pullDistance(-10)).toBe(0);
  });
  it("only engages a clearly downward vertical pull", () => {
    expect(shouldEngagePull(3, 12)).toBe(true);
    expect(shouldEngagePull(20, 12)).toBe(false);
    expect(shouldEngagePull(0, -12)).toBe(false);
  });
});
