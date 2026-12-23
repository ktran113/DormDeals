import { expect, test } from "vitest";
import { centsToDollars, parseDollars } from "./money";

test.each([
  ["0", 0],
  ["12", 1200],
  ["12.5", 1250],
  ["12.", 1200],
  ["$12.50", 1250],
  ["19.99", 1999],
  [" 4.05 ", 405],
  ["10000", 1_000_000],
])("%s is %i cents", (text, cents) => {
  expect(parseDollars(text)).toBe(cents);
});

test.each(["", "-1", "1.999", "10000.01", "1,000", "1e3", "abc", ".5"])(
  "%s is not a price",
  (text) => {
    expect(parseDollars(text)).toBeNull();
  },
);

test("cents go back to dollars exactly", () => {
  for (const cents of [0, 5, 50, 405, 1999, 1_000_000]) {
    expect(parseDollars(centsToDollars(cents))).toBe(cents);
  }
});
