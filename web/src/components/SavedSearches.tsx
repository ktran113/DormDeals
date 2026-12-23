/** The saved searches on the account page: switch one off or on, or delete it. */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, unwrap } from "../api/client";
import { formatPrice } from "../money";
import { ErrorMessage, Loading } from "./States";

export function SavedSearches({ live }: { live: boolean }) {
  const queries = useQueryClient();
  const refresh = () => queries.invalidateQueries({ queryKey: ["saved-searches"] });
  const list = useQuery({
    queryKey: ["saved-searches"],
    queryFn: () => unwrap(api.GET("/saved-searches")),
  });
  const change = useMutation({
    mutationFn: ({ id, active }: { id: number; active: boolean }) =>
      unwrap(
        api.PATCH("/saved-searches/{search_id}", {
          params: { path: { search_id: id } },
          body: { active },
        }),
      ),
    onSuccess: refresh,
  });
  const remove = useMutation({
    mutationFn: (id: number) =>
      unwrap(api.DELETE("/saved-searches/{search_id}", { params: { path: { search_id: id } } })),
    onSuccess: refresh,
  });
  const busy = change.isPending || remove.isPending;

  return (
    <section aria-labelledby="saved-searches">
      <h2 id="saved-searches">Saved searches</h2>
      {!live && <p className="hint">This is a trial: no email is sent.</p>}
      {list.isPending && <Loading />}
      <ErrorMessage error={list.error} retry={() => void list.refetch()} />
      <ErrorMessage error={change.error ?? remove.error} />
      {list.data?.length === 0 && <p>None yet. Save one from the search page.</p>}
      <ul>
        {list.data?.map((search) => (
          <li key={search.id}>
            <p>
              <strong>{search.name}</strong>
              {search.max_price_cents !== null && `, up to ${formatPrice(search.max_price_cents)}`}
              {search.active ? " (on)" : " (off)"}
            </p>
            <div className="actions">
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                disabled={busy}
                aria-label={`${search.active ? "Turn off" : "Turn on"} ${search.name}`}
                onClick={() => change.mutate({ id: search.id, active: !search.active })}
              >
                {search.active ? "Turn off" : "Turn on"}
              </button>
              <button
                type="button"
                className="btn btn-danger btn-sm"
                disabled={busy}
                aria-label={`Delete ${search.name}`}
                onClick={() => remove.mutate(search.id)}
              >
                Delete
              </button>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}
