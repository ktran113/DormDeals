import { useQuery } from "@tanstack/react-query";
import { api, unwrap } from "../api/client";
import { useListingsStatus } from "../api/health";
import { useSession } from "./session";

/**
 * Who the server says is logged in. Also how an expired login is noticed on
 * public pages, which quietly treat a bad token as logged out.
 */
export function useAccount() {
  const { session } = useSession();
  const listings = useListingsStatus();
  return useQuery({
    queryKey: ["account"],
    queryFn: () => unwrap(api.GET("/account")),
    // a server without listings has no /account
    enabled: session !== null && listings === "on",
  });
}
