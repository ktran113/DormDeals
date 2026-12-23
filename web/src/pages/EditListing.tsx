import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router";
import { api, unwrap } from "../api/client";
import { ListingForm, type ListingValues } from "../components/ListingForm";
import { ErrorMessage, Loading, Notice } from "../components/States";
import { useListing } from "../useListing";
import { NotFound } from "./NotFound";

export function EditListing() {
  const { id, query } = useListing();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const save = useMutation({
    mutationFn: (values: ListingValues) =>
      unwrap(
        api.PATCH("/listings/{listing_id}", {
          params: { path: { listing_id: id! } },
          body: values,
        }),
      ),
    onSuccess: (listing) => {
      queryClient.setQueryData(["listing", listing.id], listing);
      void queryClient.invalidateQueries({ queryKey: ["listings"] });
      void navigate(`/listings/${listing.id}`);
    },
  });

  if (id === null) return <NotFound />;
  // only when there is nothing to show: a failed refetch must not take the form away
  if (!query.data) {
    if (query.isError) {
      return <ErrorMessage error={query.error} retry={() => void query.refetch()} />;
    }
    return <Loading what="Loading the listing..." />;
  }
  if (!query.data.is_owner) {
    return (
      <Notice title="Not your listing">
        <p>Only the owner can change a listing.</p>
      </Notice>
    );
  }
  return (
    <div className="form-card card">
      <h1>Edit listing</h1>
      <p className="hint">
        Photos cannot be changed. To change them, delete the listing and post it again.
      </p>
      <ListingForm
        // the API types these as plain strings on the way out
        initial={query.data as ListingValues}
        withPhotos={false}
        submitLabel="Save changes"
        submitting={save.isPending}
        error={save.error}
        onSubmit={(values) => save.mutate(values)}
      />
    </div>
  );
}
