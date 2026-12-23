/** Wrappers that decide whether a page may be shown. */
import type { ReactNode } from "react";
import { Link, Navigate, useLocation } from "react-router";
import { useHealth, useListingsStatus } from "../api/health";
import { useSession } from "../auth/session";
import { useAccount } from "../auth/useAccount";
import { ErrorMessage, Loading, Notice } from "./States";

export function RequireListings({ children }: { children: ReactNode }) {
  const health = useHealth();
  const listings = useListingsStatus();
  if (listings === "on") return children;
  if (listings === "off") {
    return (
      <Notice title="Not available yet">
        <p>Student listings are not switched on yet. Visual search works.</p>
        <Link to="/search" className="btn btn-primary">
          Try a search
        </Link>
      </Notice>
    );
  }
  if (health.isError) return <ErrorMessage error={health.error} retry={() => void health.refetch()} />;
  return <Loading what="Connecting to the server..." />;
}

export function RequireLogin({ children }: { children: ReactNode }) {
  const { session } = useSession();
  const location = useLocation();
  if (session) return children;
  return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />;
}

/** Use inside RequireListings and RequireLogin. */
export function RequireVerified({ children }: { children: ReactNode }) {
  const account = useAccount();
  if (account.data?.verified) return children;
  if (account.data) {
    return (
      <Notice title="Verify your email first">
        <p>Only verified UMD students can do this.</p>
        <Link to="/verify" className="btn btn-primary">
          Verify your email
        </Link>
      </Notice>
    );
  }
  if (account.isError) {
    return <ErrorMessage error={account.error} retry={() => void account.refetch()} />;
  }
  return <Loading />;
}
