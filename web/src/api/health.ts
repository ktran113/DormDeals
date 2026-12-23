import { useQuery } from "@tanstack/react-query";
import { api, ApiError, unwrap } from "./client";

export function useHealth() {
  return useQuery({
    queryKey: ["health"],
    queryFn: () => unwrap(api.GET("/health")),
    staleTime: 5 * 60_000,
    // the server may be waking from sleep, but asking again will not change a 4xx
    retry: (count, error) =>
      count < 4 && !(error instanceof ApiError && error.status >= 400 && error.status < 500),
  });
}

/**
 * Whether this server has student listings. "unknown" until /health answers.
 * An older server does not send the field, which counts as off.
 */
export function useListingsStatus(): "on" | "off" | "unknown" {
  const { data } = useHealth();
  if (!data) return "unknown";
  return data.listings === true ? "on" : "off";
}
