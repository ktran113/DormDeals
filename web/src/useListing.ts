import { useQuery } from "@tanstack/react-query";
import { useParams } from "react-router";
import { api, unwrap } from "./api/client";

/** The listing named in the address, or id null if that is not a listing number. */
export function useListing() {
  const text = useParams().id ?? "";
  const id = /^[1-9]\d{0,8}$/.test(text) ? Number(text) : null;
  const query = useQuery({
    queryKey: ["listing", id],
    queryFn: () =>
      unwrap(api.GET("/listings/{listing_id}", { params: { path: { listing_id: id! } } })),
    enabled: id !== null,
    // ask again every few seconds while the worker has not embedded the photo
    refetchInterval: (q) => (q.state.data?.search_state === "processing" ? 2000 : false),
  });
  return { id, query };
}
