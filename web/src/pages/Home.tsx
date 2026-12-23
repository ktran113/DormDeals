import { Link } from "react-router";
import { useHealth } from "../api/health";

export function Home() {
  // only once the server says that alert emails are really delivered
  const alertsLive = useHealth().data?.alerts_live === true;
  return (
    <>
      <section className="hero">
        <span className="hero-eyebrow label">For students at UMD</span>
        <h1 className="hero-headline">
          Find dorm items
          <br />
          from a <em>photo.</em>
        </h1>
        <p className="hero-sub">
          Upload a photo of a dorm item and see the most visually similar products in a catalog of
          14,873 Amazon listings.
        </p>
        {alertsLive && (
          <p className="hero-sub">
            Save a photo search and get an email when a UMD student posts a matching item.
          </p>
        )}
        <Link to="/search" className="btn btn-primary btn-lg">
          Try a search
        </Link>
        <p className="hero-microcopy">No account needed</p>
      </section>
      <section className="why-section">
        <div>
          <h2>1. Snap or upload</h2>
          <p>A photo of something in a friend's room, or a screenshot.</p>
        </div>
        <div>
          <h2>2. Compare by looks</h2>
          <p>An image model compares your photo with every item in the catalog.</p>
        </div>
        <div>
          <h2>3. See the closest</h2>
          <p>Results are ordered by visual similarity, with a price where the listing had one.</p>
        </div>
      </section>
      <footer className="footer">Built by Ken Tran @ UMD</footer>
    </>
  );
}
