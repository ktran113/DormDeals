import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router";
import { api, unwrap } from "../api/client";
import { ListingForm, type ListingValues } from "../components/ListingForm";

export function NewListing() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const create = useMutation({
    mutationFn: ({ values, photos }: { values: ListingValues; photos: File[] }) => {
      const form = new FormData();
      for (const [name, value] of Object.entries(values)) form.append(name, String(value));
      for (const photo of photos) form.append("photos", photo);
      return unwrap(
        api.POST("/listings", {
          // the types describe files as strings; the form is what gets sent
          body: { ...values, photos: photos.map((photo) => photo.name) },
          bodySerializer: () => form,
        }),
      );
    },
    onSuccess: (listing) => {
      queryClient.setQueryData(["listing", listing.id], listing);
      void queryClient.invalidateQueries({ queryKey: ["listings"] });
      void navigate(`/listings/${listing.id}`);
    },
  });

  return (
    <div className="form-card card">
      <h1>Sell an item</h1>
      <p className="hint">Do not put your address in the listing or its photos.</p>
      <ListingForm
        withPhotos
        submitLabel="Post listing"
        submitting={create.isPending}
        error={create.error}
        onSubmit={(values, photos) => create.mutate({ values, photos })}
      />
    </div>
  );
}
