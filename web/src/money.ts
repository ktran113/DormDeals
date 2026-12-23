// Prices are whole cents everywhere. These two never use floating point
// arithmetic on money: 19.99 * 100 is 1998.9999999999998.

export const MAX_PRICE_CENTS = 1_000_000;

/** "12", "12.5", "$12.50" as cents, or null if it is not a price we accept. */
export function parseDollars(text: string): number | null {
  const match = /^\$?(\d{1,7})(?:\.(\d{0,2}))?$/.exec(text.trim());
  if (!match) return null;
  const cents = Number(match[1]) * 100 + Number((match[2] ?? "").padEnd(2, "0"));
  return cents <= MAX_PRICE_CENTS ? cents : null;
}

/** 1250 as "12.50", for filling in a form. */
export function centsToDollars(cents: number): string {
  const rest = cents % 100;
  return `${(cents - rest) / 100}.${String(rest).padStart(2, "0")}`;
}

export const formatPrice = (cents: number) => `$${centsToDollars(cents)}`;
