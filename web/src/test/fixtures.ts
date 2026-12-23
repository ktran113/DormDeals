import { saveSession } from "../auth/session";
import { json } from "./render";

export const logIn = () =>
  saveSession({ access_token: "tok", user_id: 1, email: "ada@umd.edu", name: "Ada" });

export const health = () => json({ status: "ok", indexed: 3, listings: true });
export const account = (verified = true) => () =>
  json({ name: "Ada", email: "ada@umd.edu", verified });

export const listing = (extra: object = {}) => ({
  id: 7,
  title: "Desk lamp",
  description: "Works",
  price_cents: 1999,
  condition: "good",
  area: "north_campus",
  status: "active",
  hidden: false,
  created_at: "2026-12-01T12:00:00Z",
  updated_at: "2026-12-01T12:00:00Z",
  photos: ["/listings/7/photos/0"],
  is_owner: true,
  contact: null,
  search_state: "searchable",
  ...extra,
});
