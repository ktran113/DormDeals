import { QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { vi } from "vitest";
import { App } from "../App";
import { createQueryClient } from "../queryClient";

export interface Call {
  method: string;
  path: string;
  auth: string | null;
  request: Request;
}

type Handler = (call: Call) => Response | Promise<Response>;

export const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });

/** Replace fetch with handlers keyed by "METHOD /path". Returns the calls made. */
export function fakeApi(handlers: Record<string, Handler>) {
  const calls: Call[] = [];
  vi.stubGlobal("fetch", async (input: Request | string, init?: RequestInit) => {
    const request =
      input instanceof Request
        ? input
        : new Request(new URL(input, "http://site.test"), init);
    const path = new URL(request.url).pathname;
    const call = {
      method: request.method,
      path,
      auth: request.headers.get("Authorization"),
      request,
    };
    calls.push(call);
    const handler = handlers[`${request.method} ${path}`];
    return handler ? handler(call) : json({ detail: "Not Found" }, 404);
  });
  return calls;
}

export function renderApp(path: string) {
  return render(
    <QueryClientProvider client={createQueryClient()}>
      <MemoryRouter initialEntries={[path]}>
        <App />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}
