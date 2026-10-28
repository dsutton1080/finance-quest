import type { EventDetail, PersonScope } from "./api";

/** Build the transaction request used by the event picker for the active tab. */
export function eventTransactionRequest(event: EventDetail, start: string, person: PersonScope) {
  return { start, end: event.end_date, person };
}
