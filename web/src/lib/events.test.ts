import { describe, expect, it } from "vitest";
import { BUSINESS } from "./api";
import { eventTransactionRequest } from "./events";

const event = { end_date: "2026-10-12" } as never;

describe("event transaction request", () => {
  it.each([
    ["a person's tab", 1],
    ["Together", null],
    ["Business", BUSINESS],
  ])("scopes Add transactions to %s", (_name, person) => {
    expect(eventTransactionRequest(event, "2026-10-10", person)).toEqual({
      start: "2026-10-10",
      end: "2026-10-12",
      person,
    });
  });
});
