import { expect, test } from "vitest";
import { SseParser } from "./sse";

test("returns each complete event's data", () => {
  expect(new SseParser().push('data: {"a":1}\n\ndata: {"b":2}\n\n')).toEqual(['{"a":1}', '{"b":2}']);
});

test("joins an event split across chunks", () => {
  const parser = new SseParser();
  expect(parser.push('data: {"type":"answer_')).toEqual([]);
  expect(parser.push('delta","text":"Hi"}\n')).toEqual([]);
  expect(parser.push("\n")).toEqual(['{"type":"answer_delta","text":"Hi"}']);
});

test("ignores keep-alive comments and other fields", () => {
  expect(new SseParser().push(": ping\n\nevent: x\nid: 1\ndata: {}\n\n")).toEqual(["{}"]);
});

test("joins multi-line data with newlines", () => {
  expect(new SseParser().push("data: a\ndata: b\n\n")).toEqual(["a\nb"]);
});

test("accepts CRLF line endings, also when a chunk ends between CR and LF", () => {
  expect(new SseParser().push("data: {}\r\n\r\n")).toEqual(["{}"]);
  const parser = new SseParser();
  expect(parser.push("data: {}\r")).toEqual([]);
  expect(parser.push("\n\r\n")).toEqual(["{}"]);
});
