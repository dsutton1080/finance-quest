import { describe, expect, it } from "vitest";
import { heatBuckets } from "./heatBuckets";

describe("heatBuckets", () => {
  it("keeps all-zero data uncolored", () => {
    const bucket = heatBuckets([0, 0]);
    expect(bucket(0)).toBe(0);
    expect(bucket(-10)).toBe(0);
  });

  it("makes a single positive day visible", () => {
    const bucket = heatBuckets([42]);
    expect(bucket(42)).toBe(5);
  });

  it("uses quantiles so an extreme outlier does not flatten ordinary days", () => {
    const bucket = heatBuckets([10, 20, 30, 40, 100000]);
    expect([10, 20, 30, 40, 100000].map(bucket)).toEqual([1, 2, 3, 4, 5]);
  });

  it("keeps tied values in one bucket", () => {
    const bucket = heatBuckets([10, 10, 10, 100, 100]);
    expect(bucket(10)).toBe(3);
    expect(bucket(100)).toBe(5);
  });

  it("does not turn refunds into warm cells", () => {
    const bucket = heatBuckets([-20, 0, 25]);
    expect(bucket(-20)).toBe(0);
    expect(bucket(25)).toBe(5);
  });
});
