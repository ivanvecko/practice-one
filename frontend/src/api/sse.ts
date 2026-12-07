/**
 * Reads server-sent events (the `text/event-stream` format) from text as it arrives.
 *
 * The server writes each event as `data: ...` lines followed by a blank line. Text arrives
 * in pieces that can end anywhere, even in the middle of a line, so the parser keeps the
 * unfinished line until the rest of it comes.
 */
export class SseParser {
  private unfinishedLine = "";
  private dataLines: string[] = [];

  /** Adds the next piece of text, and returns the data of every event it completed. */
  push(text: string): string[] {
    // CRLF counts as LF. A piece can end between the two: the CR waits with the
    // unfinished line, and becomes CRLF when the LF arrives.
    const lines = (this.unfinishedLine + text).replaceAll("\r\n", "\n").split("\n");
    this.unfinishedLine = lines.pop() ?? ""; // the last part has no line end yet
    const events: string[] = [];
    for (const line of lines) {
      if (line === "") {
        // A blank line ends an event.
        if (this.dataLines.length > 0) events.push(this.dataLines.join("\n"));
        this.dataLines = [];
      } else if (line.startsWith("data:")) {
        const value = line.slice("data:".length);
        this.dataLines.push(value.startsWith(" ") ? value.slice(1) : value);
      }
      // Any other line is a comment (": ping", the server's keep-alive) or a field the
      // chat doesn't use (event, id, retry).
    }
    return events;
  }
}
