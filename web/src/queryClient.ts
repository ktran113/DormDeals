import { QueryClient } from "@tanstack/react-query";
import { ApiError } from "./api/client";
import { getSession, subscribe } from "./auth/session";

export function createQueryClient() {
  const client = new QueryClient({
    defaultOptions: {
      queries: {
        // asking again will not change a 4xx
        retry: (count, error) =>
          count < 2 && !(error instanceof ApiError && error.status >= 400 && error.status < 500),
      },
    },
  });

  // what one person was shown (contact details, "your listing") must not be
  // shown to the next, so drop it all when the login changes
  let token = getSession()?.token;
  subscribe(() => {
    const next = getSession()?.token;
    if (next === token) return;
    token = next;
    void client.resetQueries({ predicate: (query) => query.queryKey[0] !== "health" });
  });
  return client;
}
