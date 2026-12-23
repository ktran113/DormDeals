import { Link } from "react-router";
import type { Schemas } from "../api/client";
import { AREAS, CONDITIONS, label } from "../labels";
import { formatPrice } from "../money";
import { ListingPhoto } from "./Photo";

/** One listing in a grid. Put it inside <ul className="results-grid">. */
export function ListingCard({ listing }: { listing: Schemas["ListingOut"] }) {
  const cover = listing.photos[0];
  return (
    <li className="result-card card">
      <Link to={`/listings/${listing.id}`}>
        {cover && <ListingPhoto path={cover} alt={listing.title} hidden={listing.hidden} />}
        <div className="result-info">
          <h3>{listing.title}</h3>
          <div className="result-price">{formatPrice(listing.price_cents)}</div>
          <div className="result-source">
            {label(CONDITIONS, listing.condition)} · {label(AREAS, listing.area)}
          </div>
        </div>
      </Link>
    </li>
  );
}
