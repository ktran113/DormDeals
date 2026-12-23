# My listings: your page to write

Replace the stub in `MyListings.tsx`. These are pointers, not a solution.

## Already done for you

- The route `/my-listings`, its nav link, and the guards in `App.tsx` (listings
  switched on, logged in). You do not need to check either again.
- The typed API client (`api` and `unwrap` in `../api/client.ts`). `unwrap` gives
  you the data or throws an `ApiError` with a message you can show.
- `ListingCard`, `ErrorMessage` and `Loading`, if you want them.

## The endpoint

`GET /listings` with `mine=true`. Look at the `browse` function in
`backend/src/listings.py`, or `src/api/schema.d.ts`, to answer:

- Which listings does `mine=true` return that the public list leaves out?
- What does `next_cursor` mean when it is null, and when it is not?
- Which field is only filled in for the owner, and what are its three values?

## Ideas you will need

- **`useQuery`** takes a key and a function that returns a promise. It gives back
  `data`, `error`, `isPending` and `refetch`. Two components using the same key
  share one cached result.
- **`useInfiniteQuery`** is `useQuery` for pages. You tell it the first page
  parameter and how to find the next one from the last page; it keeps every page.
- **Query keys** decide what is shared and what is refetched. Pages that change a
  listing call `invalidateQueries({ queryKey: ["listings"] })`, which matches
  every key *starting* with `"listings"`. What key should yours be, so that it is
  refreshed too but does not collide with the Browse page's?
- **`useMutation`** is for changes (mark sold, delete), if you put them on this
  page. `ListingDetail.tsx` already does both.

## States to handle

Loading, error with a retry, no listings yet (point to `/listings/new`), more
pages to load, and per listing: sold, hidden by an admin, still processing,
processing failed. If something is processing, think about how the page finds out
that it finished (`useListing.ts` shows one way, and `inSearch` there says
which listings have a search state worth showing).

## Check your work

`npm run typecheck`, `npm test`, then try it in a browser at phone width and with
only the keyboard. Ask for a review when you are done.
