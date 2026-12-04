import { BACKEND_DOWN } from "./chat";
import type { HealthReport } from "./types";

/** The backend's own report, or why there is none. */
export type HealthResult =
  | { kind: "report"; report: HealthReport }
  | { kind: "unreachable"; message: string };

/** Asks the backend whether everything the chat needs is working. Never throws. */
export async function fetchHealth(): Promise<HealthResult> {
  try {
    const response = await fetch("/api/health");
    // 503 means a check failed; its body is the same report, which says which one.
    if (response.status === 200 || response.status === 503) {
      return { kind: "report", report: (await response.json()) as HealthReport };
    }
  } catch {
    // Nothing answered, or the answer wasn't the backend's report: both mean unreachable.
  }
  return { kind: "unreachable", message: BACKEND_DOWN };
}
