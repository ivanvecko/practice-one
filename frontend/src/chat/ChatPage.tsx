import { type KeyboardEvent, useEffect, useRef, useState } from "react";
import type { HealthResult } from "../api/health";
import { TurnView } from "./TurnView";
import { useChat } from "./useChat";
import { useHealth } from "./useHealth";

const EXAMPLES = [
  "What should I watch before Endgame, in story order?",
  "What happens to Wanda across her appearances?",
  "Who plays Loki, and what else is he in?",
];
const MAX_QUESTION_CHARS = 2_000; // the backend refuses longer questions

export function ChatPage() {
  const chat = useChat();
  const health = useHealth();
  const [draft, setDraft] = useState("");
  const lastTurn = useRef<HTMLElement>(null);

  // Scroll a new turn into view when it's asked. The effect runs when the number of
  // turns changes, not while the answer streams, so reading further up isn't interrupted.
  const turnCount = chat.turns.length;
  useEffect(() => {
    lastTurn.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [turnCount]);

  function send(text: string) {
    const question = text.trim();
    if (question === "" || chat.pending) return;
    setDraft("");
    // Whether the banner shows a problem now, as the question goes out.
    const bannerShown = healthProblems(health.result).length > 0;
    void chat.ask(question).then((ending) => {
      // A failed answer may mean something stopped working: the banner then says what.
      // A finished one while the banner shows a problem means it may be fixed now (for
      // example, Ollama was started): checking again clears the banner if so.
      if (ending === "failed" || (ending === "done" && bannerShown)) health.recheck();
    });
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    // Enter sends; Shift+Enter adds a line. Not while an input method is composing a
    // character (Japanese, for example), where Enter picks the character.
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      send(draft);
    }
  }

  return (
    <div className="chat">
      <div className="top-bar">
        <button type="button" onClick={chat.newChat}>
          New chat
        </button>
        {health.result?.kind === "report" && (
          <span className="model">{health.result.report.chat_model}</span>
        )}
      </div>

      <HealthBanner result={health.result} onRecheck={health.recheck} />

      {chat.turns.length === 0 ? (
        <div className="examples">
          <p>Ask anything about the MCU, or try one of these:</p>
          {EXAMPLES.map((example) => (
            <button type="button" key={example} onClick={() => send(example)}>
              {example}
            </button>
          ))}
        </div>
      ) : (
        chat.turns.map((turn, index) => (
          <TurnView
            key={turn.id}
            turn={turn}
            ref={index === chat.turns.length - 1 ? lastTurn : undefined}
          />
        ))
      )}

      <form
        className="composer"
        onSubmit={(event) => {
          event.preventDefault();
          send(draft);
        }}
      >
        <textarea
          aria-label="Question"
          placeholder="Ask about Marvel movies and shows…"
          maxLength={MAX_QUESTION_CHARS}
          rows={2}
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={onKeyDown}
        />
        {chat.pending ? (
          <button type="button" onClick={chat.stop}>
            Stop
          </button>
        ) : (
          <button type="submit">Send</button>
        )}
      </form>
    </div>
  );
}

/** Shown only when something the chat needs isn't working. It never blocks sending. */
function HealthBanner({ result, onRecheck }: { result: HealthResult | null; onRecheck: () => void }) {
  const problems = healthProblems(result);
  if (problems.length === 0) return null;
  return (
    <div className="health-banner" role="alert">
      <p>Something the chat needs isn't working:</p>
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

function healthProblems(result: HealthResult | null): string[] {
  if (result === null) return []; // the first check is still running
  if (result.kind === "unreachable") return [result.message];
  return result.report.checks
    .filter((check) => !check.ok)
    .map((check) => `${check.name}: ${check.message}`);
}
