import { describe, expect, it } from "vitest";
import { shouldOpenSwipe } from "./TransactionRow";

describe("transaction row swipe decisions", () => {
  it("requires a clearly horizontal left swipe", () => {
    expect(shouldOpenSwipe(-24, 4)).toBe(true);
    expect(shouldOpenSwipe(-9, 0)).toBe(false);
    expect(shouldOpenSwipe(-24, 20)).toBe(false);
    expect(shouldOpenSwipe(24, 1)).toBe(false);
  });
});
