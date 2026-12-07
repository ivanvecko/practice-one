/**
 * Short names for the API's types. `schema.d.ts` is generated from the backend's OpenAPI
 * schema (`make types`), so these follow the backend's pydantic models in `api/schemas.py`.
 */
import type { components, paths } from "./schema";

type Schemas = components["schemas"];

export type ChatRequest = Schemas["ChatRequest"];
export type ChatTurn = Schemas["ChatTurn"];
export type ChatSource = Schemas["ChatSource"];
export type StepEvent = Schemas["StepEvent"];
export type AnswerDeltaEvent = Schemas["AnswerDeltaEvent"];
export type DoneEvent = Schemas["DoneEvent"];
export type ErrorEvent = Schemas["ErrorEvent"];
export type HealthReport = Schemas["HealthReport"];
export type HealthCheck = Schemas["HealthCheck"];
export type ValidationErrors = Schemas["HTTPValidationError"];

/**
 * One event of the chat stream: every generated model whose name ends in "Event" (today
 * StepEvent, AnswerDeltaEvent, DoneEvent and ErrorEvent). `type` tells them apart, like a
 * Swift enum with associated values: after `if (event.type === "step")`, TypeScript knows
 * `event` is a `StepEvent`.
 *
 * Built from the generated schema rather than listed by hand, so an event the backend adds
 * joins it after `make types`, and the chat's reducer stops compiling until it handles it.
 */
export type ChatEvent = Schemas[keyof Schemas & `${string}Event`];

// The list pages (stage 7).

export type TitleKind = Schemas["TitleKind"];
export type TitleItem = Schemas["TitleItem"];
export type TitlePage = Schemas["TitlePage"];
export type CharacterItem = Schemas["CharacterItem"];
export type CharacterPage = Schemas["CharacterPage"];
export type ActorRole = Schemas["ActorRole"];
export type ActorItem = Schemas["ActorItem"];
export type ActorPage = Schemas["ActorPage"];
export type ErrorDetail = Schemas["ErrorDetail"];

// The query parameters each list endpoint takes, as FastAPI declares them.
export type TitleParams = NonNullable<paths["/api/titles"]["get"]["parameters"]["query"]>;
export type CharacterParams = NonNullable<paths["/api/characters"]["get"]["parameters"]["query"]>;
export type ActorParams = NonNullable<paths["/api/actors"]["get"]["parameters"]["query"]>;

/** One page of any list: the shape `TitlePage`, `CharacterPage` and `ActorPage` share. */
export interface ListPage<Item> {
  items: Item[];
  /** How many match, over all pages. */
  total: number;
  offset: number;
  limit: number;
}
