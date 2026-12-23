import createClient from "openapi-fetch";
import { expireSession, getSession } from "../auth/session";
import { API_URL } from "./config";
import type { components, paths } from "./schema";

export type Schemas = components["schemas"];

/** A failed request. status is 0 when there was no answer at all. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

export const api = createClient<paths>({
  baseUrl: API_URL,
  // looked up on each call, so tests can replace fetch
  fetch: (request) => globalThis.fetch(request),
});

api.use({
  onRequest({ request, schemaPath }) {
    const session = getSession();
    if (session && schemaPath !== "/login" && schemaPath !== "/register") {
      request.headers.set("Authorization", `Bearer ${session.token}`);
    }
    return request;
  },
  onResponse({ request, response }) {
    // 401 to a request that carried a token means the token is no longer good
    const sent = request.headers.get("Authorization");
    if (response.status === 401 && sent) expireSession(sent.slice("Bearer ".length));
  },
});

export function errorMessage(status: number, body: unknown): string {
  const detail = (body as { detail?: unknown } | undefined)?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    // FastAPI's validation errors: say which field
    return (detail as Schemas["ValidationError"][])
      .map((error) => `${String(error.loc.at(-1))}: ${error.msg}`)
      .join(". ");
  }
  if (status === 413) return "That file is too large.";
  if (status === 429) return "Too many attempts. Try again later.";
  return `The request failed (HTTP ${status}).`;
}

const NO_ANSWER =
  "Could not get an answer from the server. Check your connection, or try again in a minute.";

/** The data of an API call, or an ApiError with a message fit to show. */
export async function unwrap<T>(
  call: Promise<{ data?: T; error?: unknown; response: Response }>,
): Promise<T> {
  let result;
  try {
    result = await call;
  } catch (error) {
    console.error(error);
    throw new ApiError(0, NO_ANSWER);
  }
  if (!result.response.ok) {
    throw new ApiError(result.response.status, errorMessage(result.response.status, result.error));
  }
  return result.data as T;
}

/** Options for sending FormData through openapi-fetch, which defaults to JSON. */
export function multipart(form: FormData) {
  return {
    // the generated types describe files as strings
    body: form as never,
    bodySerializer: (body: unknown) => body as FormData,
  };
}
