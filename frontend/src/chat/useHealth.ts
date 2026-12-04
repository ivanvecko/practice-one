import { useEffect, useState } from "react";
import { fetchHealth, type HealthResult } from "../api/health";

export interface Health {
  /** The latest check's result; null while the first check runs. */
  result: HealthResult | null;
  /** Checks again. The old result stays on screen until the new one arrives. */
  recheck: () => void;
}

/** Asks the backend whether everything the chat needs works: on load, and on request. */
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

  return { result, recheck: () => setCheckNumber((number) => number + 1) };
}
