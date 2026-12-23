import { useInfiniteQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useSearchParams } from "react-router";
import { api, unwrap } from "../api/client";
import { ListingCard } from "../components/ListingCard";
import { ErrorMessage, Loading } from "../components/States";
import { AREAS, CONDITIONS } from "../labels";
import { centsToDollars, parseDollars } from "../money";

/** The API's filters, from the page's address: ?area=other&max_price_cents=2000 */
function readFilters(params: URLSearchParams) {
  const price = (name: string) => {
    const value = params.get(name);
    return value && /^\d+$/.test(value) ? Number(value) : undefined;
  };
  const oneOf = <T extends string>(name: string, allowed: Record<T, string>) => {
    const value = params.get(name);
    return value && value in allowed ? (value as T) : undefined;
  };
  return {
    area: oneOf("area", AREAS),
    condition: oneOf("condition", CONDITIONS),
    min_price_cents: price("min_price_cents"),
    max_price_cents: price("max_price_cents"),
  };
}

export function Browse() {
  const [params, setParams] = useSearchParams();
  const [priceError, setPriceError] = useState<Error | null>(null);
  const filters = readFilters(params);

  const listings = useInfiniteQuery({
    queryKey: ["listings", filters],
    queryFn: ({ pageParam }) =>
      unwrap(api.GET("/listings", { params: { query: { ...filters, cursor: pageParam } } })),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (page) => page.next_cursor ?? undefined,
  });
  const items = listings.data?.pages.flatMap((page) => page.items) ?? [];

  function apply(form: FormData) {
    const next = new URLSearchParams();
    for (const name of ["area", "condition"]) {
      const value = form.get(name) as string;
      if (value) next.set(name, value);
    }
    for (const name of ["min_price_cents", "max_price_cents"]) {
      const text = (form.get(name) as string).trim();
      if (!text) continue;
      const cents = parseDollars(text);
      if (cents === null) {
        setPriceError(new Error("Enter prices in dollars, up to 10000, such as 15 or 15.50."));
        return;
      }
      next.set(name, String(cents));
    }
    setPriceError(null);
    setParams(next);
  }

  const dollars = (cents: number | undefined) =>
    cents === undefined ? "" : centsToDollars(cents);

  return (
    <>
      <h1>Listings</h1>
      <form
        // remounted when the address changes, so the fields show the filters in use
        key={params.toString()}
        className="filters card"
        onSubmit={(event) => {
          event.preventDefault();
          apply(new FormData(event.currentTarget));
        }}
      >
        <div className="field">
          <label htmlFor="area">Area</label>
          <select id="area" name="area" defaultValue={filters.area ?? ""}>
            <option value="">Any area</option>
            {Object.entries(AREAS).map(([value, text]) => (
              <option key={value} value={value}>
                {text}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor="condition">Condition</label>
          <select id="condition" name="condition" defaultValue={filters.condition ?? ""}>
            <option value="">Any condition</option>
            {Object.entries(CONDITIONS).map(([value, text]) => (
              <option key={value} value={value}>
                {text}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor="min">Lowest price ($)</label>
          <input
            id="min"
            name="min_price_cents"
            inputMode="decimal"
            defaultValue={dollars(filters.min_price_cents)}
          />
        </div>
        <div className="field">
          <label htmlFor="max">Highest price ($)</label>
          <input
            id="max"
            name="max_price_cents"
            inputMode="decimal"
            defaultValue={dollars(filters.max_price_cents)}
          />
        </div>
        <button type="submit" className="btn btn-primary">
          Filter
        </button>
      </form>
      <ErrorMessage error={priceError} />
      <ErrorMessage error={listings.error} retry={() => void listings.refetch()} />
      {listings.isPending && <Loading what="Loading listings..." />}
      {listings.isSuccess && items.length === 0 && (
        <p className="state">No listings match these filters.</p>
      )}
      <ul className="results-grid">
        {items.map((listing) => (
          <ListingCard key={listing.id} listing={listing} />
        ))}
      </ul>
      {listings.hasNextPage && (
        <button
          type="button"
          className="btn btn-secondary"
          disabled={listings.isFetchingNextPage}
          onClick={() => void listings.fetchNextPage()}
        >
          {listings.isFetchingNextPage ? "Loading..." : "Load more"}
        </button>
      )}
    </>
  );
}
