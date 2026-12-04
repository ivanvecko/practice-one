import { Link, NavLink, Route, Routes } from "react-router";
import { ChatPage } from "./chat/ChatPage";

/** The header and the pages. Stage 7 adds the Titles, Characters and People pages. */
export function App() {
  return (
    <>
      <header className="app-header">
        <span className="app-name">MCU Guide</span>
        <nav>
          <NavLink to="/" end>
            Chat
          </NavLink>
        </nav>
      </header>
      <main>
        <Routes>
          <Route path="/" element={<ChatPage />} />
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
