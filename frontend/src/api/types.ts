/**
 * Short names for the API's types. `schema.d.ts` is generated from the backend's OpenAPI
 * schema (`make types`), so these follow the backend's pydantic models in `api/schemas.py`.
 */
import type { components } from "./schema";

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
