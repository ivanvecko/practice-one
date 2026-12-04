import type { Ref } from "react";
import type { ChatSource, DoneEvent, StepEvent } from "../api/types";
import type { Turn } from "./chatState";

const RETRY_HINT = "This call didn't work. The agent read why and carried on.";
const WIKIPEDIA_LICENCE = "https://creativecommons.org/licenses/by-sa/4.0/";

/** One question and its answer: progress, steps, the text, sources and stats. */
export function TurnView({ turn, ref }: { turn: Turn; ref?: Ref<HTMLElement> }) {
  const waiting = turn.status === "pending" && turn.answer === "";
  return (
    <article className="turn" ref={ref}>
      <p className="question">{turn.question}</p>
      {waiting && (
        <p className="progress">{turn.steps.length === 0 ? "Thinking…" : "Looking things up…"}</p>
      )}
      {turn.steps.length > 0 && <Steps steps={turn.steps} />}
      {turn.answer !== "" && <AnswerText text={turn.answer} />}
      {turn.status === "failed" && <p className="turn-error">{turn.error}</p>}
      {turn.status === "stopped" && <p className="stopped">Stopped.</p>}
      {turn.done && <Sources sources={turn.done.sources} />}
      {turn.done && <p className="stats">{statsLine(turn.done)}</p>}
    </article>
  );
}

function Steps({ steps }: { steps: StepEvent[] }) {
  // <details> opens and closes by itself, like a SwiftUI DisclosureGroup: no state needed.
  return (
    <details className="steps">
      <summary>{`Steps (${steps.length})`}</summary>
      <ol>
        {steps.map((step, index) => (
          <li key={index} className={step.ok ? "step" : "step retried"}>
            {step.ok ? (
              <span className="mark">✓</span>
            ) : (
              <span className="mark" title={RETRY_HINT}>
                ↻
              </span>
            )}
            <code>{`${step.tool} ${JSON.stringify(step.arguments)}`}</code>
            <span className="step-summary">{step.summary.replace(/^error: /, "")}</span>
            <span className="step-time">{`${step.duration_ms} ms`}</span>
          </li>
        ))}
      </ol>
    </details>
  );
}

/** The answer as plain text, keeping its line breaks, with `**bold**` shown in bold. */
function AnswerText({ text }: { text: string }) {
  // Splitting on a pattern with a group keeps the group's text: every odd part was bold.
  const parts = text.trimStart().split(/\*\*(.+?)\*\*/);
  return (
    <p className="answer">
      {parts.map((part, index) => (index % 2 === 1 ? <strong key={index}>{part}</strong> : part))}
    </p>
  );
}

function Sources({ sources }: { sources: ChatSource[] }) {
  if (sources.length === 0) return null;
  const quotesWikipedia = sources.some((source) => source.ref.startsWith("wiki:"));
  return (
    <section className="sources">
      <h2>Sources</h2>
      <ul>
        {sources.map((source) => (
          <li key={source.ref}>
            {source.url ? (
              <a href={source.url} target="_blank" rel="noreferrer">
                {source.label}
              </a>
            ) : (
              source.label
            )}{" "}
            <code className="ref">{source.ref}</code>
          </li>
        ))}
      </ul>
      {quotesWikipedia && (
        <p className="credit">
          <a href={WIKIPEDIA_LICENCE} target="_blank" rel="noreferrer">
            Plot text from Wikipedia, CC BY-SA 4.0
          </a>
        </p>
      )}
    </section>
  );
}

/** For example "2 tool rounds · 5.1 s · prompt 1,301 tokens". */
function statsLine(done: DoneEvent): string {
  const rounds =
    done.tool_calls === 0
      ? "no tools used"
      : `${done.tool_rounds} tool ${done.tool_rounds === 1 ? "round" : "rounds"}`;
  const parts = [rounds, `${done.duration_s.toFixed(1)} s`];
  if (done.prompt_tokens !== null) {
    parts.push(`prompt ${done.prompt_tokens.toLocaleString("en-US")} tokens`);
  }
  return parts.join(" · ");
}
