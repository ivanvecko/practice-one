import { Link, NavLink, Route, Routes } from "react-router";
import { ChatPage } from "./chat/ChatPage";
import { useChat } from "./chat/useChat";
import { HealthBanner } from "./health/HealthBanner";
import { useHealth } from "./health/useHealth";
import { ActorsPage } from "./lists/ActorsPage";
import { CharactersPage } from "./lists/CharactersPage";
import { TitlesPage } from "./lists/TitlesPage";

/** The header, the health banner and the pages. */
export function App() {
  // The chat and the health check live here, not in the chat page: the routes come and go
  // as you move between pages, but the App stays. So the conversation, the question being
  // typed and an answer on its way all survive a visit to a list page, like state owned by
  // a SwiftUI `App` rather than by one screen.
  const chat = useChat();
  const health = useHealth();

  return (
    <>
      <header className="app-header">
        <span className="app-name">MCU Guide</span>
        <nav>
          <NavLink to="/" end>
            Chat
            {chat.pending && (
              <span className="busy" title="An answer is being written">
                ●
              </span>
            )}
          </NavLink>
          <NavLink to="/titles">Movies &amp; shows</NavLink>
          <NavLink to="/characters">Characters</NavLink>
          <NavLink to="/actors">Actors</NavLink>
        </nav>
      </header>
      <main>
        <HealthBanner result={health.result} onRecheck={health.recheck} />
        <Routes>
          <Route path="/" element={<ChatPage chat={chat} health={health} />} />
          <Route path="/titles" element={<TitlesPage />} />
          <Route path="/characters" element={<CharactersPage />} />
          <Route path="/actors" element={<ActorsPage />} />
          <Route path="*" element={<NotFound />} />
        </Routes>
      </main>
    </>
  );
}

function NotFound() {
  return (
    <div className="not-found">
      <h1>Page not found</h1>
      <p>
        <Link to="/">Go to the chat</Link>
      </p>
    </div>
  );
}
