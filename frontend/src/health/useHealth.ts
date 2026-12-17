import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { fetchHealth, type HealthResult } from "../api/health";

export interface Health {
  /** The latest check's result; null while the first check runs. */
  result: HealthResult | null;
  /** Checks again. The old result stays on screen until the new one arrives. */
  recheck: () => void;
}

/** Asks the backend whether everything the app needs works: on load, and on request. */
export function useHealth(): Health {
  const [result, setResult] = useState<HealthResult | null>(null);
  const [checkNumber, setCheckNumber] = useState(0);

  // Runs on load, and again whenever `checkNumber` changes, like SwiftUI's
  // `.task(id: checkNumber)`. The cleanup marks the check as outdated, so an older
  // answer that arrives late can't replace a newer one.
  useEffect(() => {
    let outdated = false;
    void fetchHealth().then((next) => {
      if (!outdated) setResult(next);
    });
    return () => {
      outdated = true;
    };
  }, [checkNumber]);

  // While the banner shows a problem, a list page getting an answer from the backend means
  // the problem may be gone (the backend or Postgres was started again), so check again.
  // Without this, a list could recover (TanStack Query asks again by itself when the tab
  // comes back into view, and on Try again) while the banner above it still said the
  // backend can't be reached.
  const queryClient = useQueryClient();
  const problem = result !== null && (result.kind === "unreachable" || !result.report.ok);
  useEffect(() => {
    if (!problem) return;
    // `subscribe` returns the function that unsubscribes, which React calls as the cleanup.
    return queryClient.getQueryCache().subscribe((event) => {
      if (event.type === "updated" && event.action.type === "success") {
        setCheckNumber((number) => number + 1);
      }
    });
  }, [problem, queryClient]);

  return { result, recheck: () => setCheckNumber((number) => number + 1) };
}
