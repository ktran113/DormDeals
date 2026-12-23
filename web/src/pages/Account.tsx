import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { api, unwrap } from "../api/client";
import { useHealth, useListingsStatus } from "../api/health";
import { useSession } from "../auth/session";
import { useAccount } from "../auth/useAccount";
import { SavedSearches } from "../components/SavedSearches";
import { ErrorMessage, Loading, Notice } from "../components/States";

export function Account() {
  const { session } = useSession();
  const listings = useListingsStatus();
  const health = useHealth();
  const account = useAccount();
  const navigate = useNavigate();
  const [typed, setTyped] = useState("");

  const remove = useMutation({
    mutationFn: () => unwrap(api.DELETE("/account")),
    // the layout clears the session once we have left this page
    onSuccess: () => navigate("/account-deleted", { replace: true, state: { logout: true } }),
  });

  if (!session) return null;
  return (
    <div className="form-card card">
      <h1>Account</h1>
      <p>{session.name}</p>
      <p className="hint">{session.email}</p>
      {listings === "unknown" &&
        (health.isError ? (
          <ErrorMessage error={health.error} retry={() => void health.refetch()} />
        ) : (
          <Loading what="Connecting to the server..." />
        ))}
      {listings === "on" && (
        <>
          <ErrorMessage error={account.error} retry={() => void account.refetch()} />
          {account.data &&
            (account.data.verified ? (
              <p>Your UMD email is verified.</p>
            ) : (
              <p>
                Not verified.{" "}
                <Link className="text-link" to="/verify">
                  Verify your UMD email
                </Link>
              </p>
            ))}
          {health.data?.alerts && account.data?.verified && (
            <SavedSearches live={health.data.alerts_live === true} />
          )}
          <h2>Delete account</h2>
          <p>This removes your account, your listings and their photos. There is no undo.</p>
          <ErrorMessage error={remove.error} />
          <form
            onSubmit={(event) => {
              event.preventDefault();
              if (typed === "delete") remove.mutate();
            }}
          >
            <div className="field">
              <label htmlFor="confirm">Type "delete" to confirm</label>
              <input
                id="confirm"
                autoComplete="off"
                value={typed}
                onChange={(event) => setTyped(event.target.value)}
              />
            </div>
            <button
              type="submit"
              className="btn btn-danger"
              disabled={typed !== "delete" || remove.isPending}
            >
              Delete my account
            </button>
          </form>
        </>
      )}
    </div>
  );
}

export function AccountDeleted() {
  return (
    <Notice title="Account deleted">
      <p>Your account, listings and photos are gone.</p>
    </Notice>
  );
}
