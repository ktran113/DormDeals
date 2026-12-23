import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useLocation, useNavigate } from "react-router";
import { api, unwrap, type Schemas } from "../api/client";
import { MAX_REASON } from "../api/config";
import { useSession } from "../auth/session";
import { useAccount } from "../auth/useAccount";
import { ListingPhoto } from "../components/Photo";
import { ErrorMessage, Loading, Notice } from "../components/States";
import { AREAS, CONDITIONS, label } from "../labels";
import { formatPrice } from "../money";
import { inSearch, useListing } from "../useListing";
import { NotFound } from "./NotFound";

export function ListingDetail() {
  const { id, query } = useListing();
  if (id === null) return <NotFound />;
  if (query.data) return <Listing key={query.data.id} listing={query.data} />;
  if (query.isError) {
    if ((query.error as { status?: number }).status === 404) {
      return (
        <Notice title="No such listing">
          <p>It may have been removed.</p>
          <Link to="/listings" className="btn btn-primary">
            Browse listings
          </Link>
        </Notice>
      );
    }
    return <ErrorMessage error={query.error} retry={() => void query.refetch()} />;
  }
  return <Loading what="Loading the listing..." />;
}

function Listing({ listing }: { listing: Schemas["ListingOut"] }) {
  return (
    <article>
      <h1>{listing.title}</h1>
      <p className="result-price">{formatPrice(listing.price_cents)}</p>
      {listing.status === "sold" && <p className="alert alert-success">Sold.</p>}
      {listing.hidden && (
        <p className="alert alert-error">
          An admin hid this listing after a report. Only you can see it.
        </p>
      )}
      {inSearch(listing) && <SearchState state={listing.search_state} />}
      <div className="photos">
        {listing.photos.map((path, n) => (
          <ListingPhoto
            key={path}
            path={path}
            hidden={listing.hidden}
            alt={`${listing.title}, photo ${n + 1} of ${listing.photos.length}`}
          />
        ))}
      </div>
      <p>
        {label(CONDITIONS, listing.condition)} · {label(AREAS, listing.area)} · posted{" "}
        {new Date(listing.created_at).toLocaleDateString()}
      </p>
      <p className="description">{listing.description}</p>
      {listing.is_owner ? <OwnerActions listing={listing} /> : <Buyer listing={listing} />}
    </article>
  );
}

/** Where the worker has got to with the photo. Only the owner is told. */
function SearchState({ state }: { state: Schemas["ListingOut"]["search_state"] }) {
  if (state === "processing") {
    return (
      <p className="state" role="status">
        Processing the photo. The listing will appear in visual search soon.
      </p>
    );
  }
  if (state === "searchable") {
    return (
      <p className="state" role="status">
        Ready for visual search.
      </p>
    );
  }
  if (state === "failed") {
    return (
      <p className="alert alert-error" role="alert">
        The photo could not be processed, so visual search will not find this listing. Delete it
        and post it again.
      </p>
    );
  }
  return null;
}

function OwnerActions({ listing }: { listing: Schemas["ListingOut"] }) {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [confirming, setConfirming] = useState(false);
  const params = { path: { listing_id: listing.id } };
  const refreshLists = () => queryClient.invalidateQueries({ queryKey: ["listings"] });

  const sold = useMutation({
    mutationFn: () => unwrap(api.POST("/listings/{listing_id}/sold", { params })),
    onSuccess: (updated) => {
      queryClient.setQueryData(["listing", listing.id], updated);
      void refreshLists();
    },
  });
  const remove = useMutation({
    mutationFn: () => unwrap(api.DELETE("/listings/{listing_id}", { params })),
    onSuccess: () => {
      queryClient.removeQueries({ queryKey: ["listing", listing.id] });
      void refreshLists();
      void navigate("/listings", { replace: true });
    },
  });

  return (
    <>
      <ErrorMessage error={sold.error ?? remove.error} />
      <div className="actions">
        {listing.status === "active" && (
          <button
            type="button"
            className="btn btn-primary"
            disabled={sold.isPending}
            onClick={() => sold.mutate()}
          >
            Mark as sold
          </button>
        )}
        <Link to={`/listings/${listing.id}/edit`} className="btn btn-secondary">
          Edit
        </Link>
        {confirming ? (
          <>
            <button
              type="button"
              className="btn btn-danger"
              disabled={remove.isPending}
              onClick={() => remove.mutate()}
              autoFocus
            >
              Yes, delete it
            </button>
            <button type="button" className="btn btn-ghost" onClick={() => setConfirming(false)}>
              Keep it
            </button>
          </>
        ) : (
          <button type="button" className="btn btn-ghost" onClick={() => setConfirming(true)}>
            Delete
          </button>
        )}
      </div>
    </>
  );
}

function Buyer({ listing }: { listing: Schemas["ListingOut"] }) {
  const { session } = useSession();
  const account = useAccount();
  const location = useLocation();

  if (!session) {
    return (
      <p>
        <Link className="text-link" to="/login" state={{ from: location.pathname }}>
          Log in
        </Link>{" "}
        with a verified UMD account to see how to contact the seller.
      </p>
    );
  }
  return (
    <>
      {listing.contact ? (
        <p>
          Contact {listing.contact.name} at{" "}
          <a className="text-link" href={`mailto:${listing.contact.email}`}>
            {listing.contact.email}
          </a>
        </p>
      ) : (
        account.data &&
        !account.data.verified && (
          <p>
            <Link className="text-link" to="/verify">
              Verify your UMD email
            </Link>{" "}
            to see how to contact the seller.
          </p>
        )
      )}
      {account.data?.verified && <Report id={listing.id} />}
    </>
  );
}

function Report({ id }: { id: number }) {
  const [open, setOpen] = useState(false);
  const report = useMutation({
    mutationFn: (reason: string) =>
      unwrap(
        api.POST("/listings/{listing_id}/report", {
          params: { path: { listing_id: id } },
          body: { reason },
        }),
      ),
  });

  if (report.isSuccess) {
    return (
      <p className="alert alert-success" role="status">
        Thanks. The listing has been reported.
      </p>
    );
  }
  if (!open) {
    return (
      <button type="button" className="btn btn-ghost btn-sm" onClick={() => setOpen(true)}>
        Report this listing
      </button>
    );
  }
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        report.mutate(new FormData(event.currentTarget).get("reason") as string);
      }}
    >
      <ErrorMessage error={report.error} />
      <div className="field">
        <label htmlFor="reason">What is wrong with this listing?</label>
        <textarea id="reason" name="reason" rows={3} maxLength={MAX_REASON} required autoFocus />
      </div>
      <button type="submit" className="btn btn-secondary" disabled={report.isPending}>
        Send report
      </button>
    </form>
  );
}
