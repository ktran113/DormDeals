import { useEffect } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router";
import { useListingsStatus } from "../api/health";
import { clearSession, useSession } from "../auth/session";
import { useAccount } from "../auth/useAccount";

export function Layout() {
  const { session, expired } = useSession();
  const listings = useListingsStatus();
  const navigate = useNavigate();
  const location = useLocation();

  // Log out after leaving the page, not before: clearing the session on a page
  // that needs a login would send its guard to the login page first.
  useEffect(() => {
    if (!(location.state as { logout?: boolean } | null)?.logout) return;
    clearSession();
    // forget the flag, so that going back here later does not log out again
    void navigate(location.pathname, { replace: true });
  }, [location, navigate]);
  // checked on every page, so that an expired login is noticed
  useAccount();

  return (
    <>
      <a href="#main" className="skip-link">
        Skip to content
      </a>
      <header className="nav">
        <Link to="/" className="logo">
          DormDeals
        </Link>
        <nav aria-label="Main">
          <NavLink to="/search" className="nav-link">
            Search
          </NavLink>
          {listings === "on" && (
            <>
              <NavLink to="/listings" end className="nav-link">
                Browse
              </NavLink>
              <NavLink to="/listings/new" className="nav-link">
                Sell
              </NavLink>
              {session && (
                <NavLink to="/my-listings" className="nav-link">
                  My listings
                </NavLink>
              )}
            </>
          )}
          {session ? (
            <>
              <NavLink to="/account" className="nav-link">
                Account
              </NavLink>
              <button
                type="button"
                className="nav-link"
                onClick={() => void navigate("/", { state: { logout: true } })}
              >
                Log out
              </button>
            </>
          ) : (
            <>
              <NavLink to="/login" className="nav-link">
                Log in
              </NavLink>
              <NavLink to="/register" className="nav-link">
                Sign up
              </NavLink>
            </>
          )}
        </nav>
      </header>
      {expired && (
        <p className="banner" role="alert">
          Your login expired. <Link to="/login">Log in again</Link>.
        </p>
      )}
      <main id="main" className="page">
        <Outlet />
      </main>
      <footer className="site-footer">
        <Link to="/privacy">Privacy</Link>
      </footer>
    </>
  );
}
