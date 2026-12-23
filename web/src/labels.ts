import type { Schemas } from "./api/client";

type Condition = Schemas["Body_create_listings_post"]["condition"];
type Area = Schemas["Body_create_listings_post"]["area"];

// Record<...> makes the type check fail if the API adds or removes a value.
export const CONDITIONS: Record<Condition, string> = {
  new: "New",
  like_new: "Like new",
  good: "Good",
  fair: "Fair",
};

export const AREAS: Record<Area, string> = {
  north_campus: "North Campus",
  south_campus: "South Campus",
  off_campus: "Off campus",
  other: "Other",
};

export const label = (labels: Record<string, string>, value: string) => labels[value] ?? value;
