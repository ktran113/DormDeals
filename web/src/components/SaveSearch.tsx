/** Saving the chosen photo, to be emailed when a matching item is posted. */
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";
import { api, unwrap } from "../api/client";
import { useSession } from "../auth/session";
import { useAccount } from "../auth/useAccount";
import { parseDollars } from "../money";
import { ErrorMessage } from "./States";

interface Values {
  name: string;
  max_price_cents: number | null;
}

/** `live` is whether alert emails are really delivered. Without it, promise none. */
export function SaveSearch({ photo, live }: { photo: File; live: boolean }) {
  const { session } = useSession();
  const account = useAccount();
  const queries = useQueryClient();
  const [problem, setProblem] = useState<Error | null>(null);

  const save = useMutation({
    mutationFn: ({ name, max_price_cents }: Values) => {
      const form = new FormData();
      form.append("file", photo);
      form.append("name", name);
      if (max_price_cents !== null) form.append("max_price_cents", String(max_price_cents));
      return unwrap(
        api.POST("/saved-searches", {
          // the types describe a file as a string; the form is what gets sent
          body: { file: photo.name, name },
          bodySerializer: () => form,
        }),
      );
    },
    onSuccess: () => queries.invalidateQueries({ queryKey: ["saved-searches"] }),
  });

  function submit(form: FormData) {
    const price = (form.get("max-price") as string).trim();
    const cents = price ? parseDollars(price) : null;
    if (price && cents === null) {
      setProblem(new Error("Enter a price from 0 to 10000, or leave it empty."));
      return;
    }
    setProblem(null);
    save.mutate({ name: (form.get("search-name") as string).trim(), max_price_cents: cents });
  }

  const purpose = live
    ? "to be emailed when a student posts an item like this."
    : "to save this search. This is a trial: no email is sent.";

  if (!session) {
    return (
      <p className="hint">
        <Link className="text-link" to="/login">
          Log in
        </Link>{" "}
        {purpose}
      </p>
    );
  }
  if (!account.data) return <ErrorMessage error={account.error} />;
  if (!account.data.verified) {
    return (
      <p className="hint">
        <Link className="text-link" to="/verify">
          Verify your UMD email
        </Link>{" "}
        {purpose}
      </p>
    );
  }
  if (save.isSuccess) {
    return (
      <p className="alert alert-success" role="status">
        Saved. Manage your saved searches on your{" "}
        <Link className="text-link" to="/account">
          account page
        </Link>
        .
      </p>
    );
  }
  return (
    <form
      aria-label="Save this search"
      noValidate
      onSubmit={(event) => {
        event.preventDefault();
        submit(new FormData(event.currentTarget));
      }}
    >
      <h2>{live ? "Email me when one is posted" : "Save this search"}</h2>
      {!live && <p className="hint">This is a trial: no email is sent.</p>}
      <div className="field">
        <label htmlFor="search-name">Name (optional)</label>
        <input id="search-name" name="search-name" maxLength={100} />
      </div>
      <div className="field">
        <label htmlFor="max-price">Highest price ($, optional)</label>
        <input id="max-price" name="max-price" inputMode="decimal" />
      </div>
      <ErrorMessage error={problem ?? save.error} />
      <button type="submit" className="btn btn-primary" disabled={save.isPending}>
        {save.isPending ? "Saving..." : "Save this search"}
      </button>
    </form>
  );
}
