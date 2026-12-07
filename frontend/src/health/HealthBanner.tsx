import type { HealthResult } from "../api/health";

/** Shown above every page, only when something the app needs isn't working. It never
 * blocks anything: the chat can still send, and the lists still ask. */
export function HealthBanner({
  result,
  onRecheck,
}: {
  result: HealthResult | null;
  onRecheck: () => void;
}) {
  const problems = healthProblems(result);
  if (problems.length === 0) return null;
  return (
    <div className="health-banner" role="alert">
      <p>Something the MCU Guide needs isn't working:</p>
      <ul>
        {problems.map((problem) => (
          <li key={problem}>{problem}</li>
        ))}
      </ul>
      <button type="button" onClick={onRecheck}>
        Check again
      </button>
    </div>
  );
}

/** One line per failing check, or the reason the backend can't be reached. */
export function healthProblems(result: HealthResult | null): string[] {
  if (result === null) return []; // the first check is still running
  if (result.kind === "unreachable") return [result.message];
  return result.report.checks
    .filter((check) => !check.ok)
    .map((check) => `${check.name}: ${check.message}`);
}
