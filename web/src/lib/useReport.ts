import { useEffect, useState } from "react";
import { liveGuard } from "./api";

/** Match during render, before effects run: old figures never acquire a new label. */
export function useReport<T>(key: string, load: () => Promise<T>) {
  const [revision, setRevision] = useState(0);
  const [result, setResult] = useState<{
    key: string;
    data?: T;
    error?: string;
  }>();
  const requestKey = `${key}:${revision}`;
  useEffect(() => {
    const guard = liveGuard();
    load()
      .then(guard.ok((data) => setResult({ key: requestKey, data })))
      .catch(
        guard.ok((e: Error) =>
          setResult({ key: requestKey, error: e.message }),
        ),
      );
    return guard.stop;
    // Callers express every request parameter in key; callback identity is irrelevant.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [requestKey]);
  const current = result?.key === requestKey ? result : undefined;
  return {
    data: current?.data,
    error: current?.error,
    retry: () => setRevision((n) => n + 1),
  };
}
