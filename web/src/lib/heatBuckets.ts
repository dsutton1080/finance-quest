/**
 * Return a five-step quantile heat scale. Zero and refunds intentionally have
 * no warm bucket; ties share a bucket so equal spending always looks equal.
 */
export function heatBuckets(values: number[]): (value: number) => number {
  const positive = values.filter((value) => value > 0).sort((a, b) => a - b);
  if (!positive.length) return () => 0;

  // The last matching index is the percentile rank. This makes tied values
  // identical and keeps an extreme maximum from flattening ordinary days.
  return (value: number) => {
    if (value <= 0) return 0;
    let last = -1;
    for (let index = 0; index < positive.length; index += 1) {
      if (positive[index] <= value) last = index;
      else break;
    }
    return Math.max(1, Math.min(5, Math.ceil(((last + 1) / positive.length) * 5)));
  };
}
