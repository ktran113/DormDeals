import type { ReactNode } from "react";
import { Route, Routes } from "react-router";
import { RequireListings, RequireLogin, RequireVerified } from "./components/Guards";
import { Layout } from "./components/Layout";
import { Account, AccountDeleted } from "./pages/Account";
import { Browse } from "./pages/Browse";
import { EditListing } from "./pages/EditListing";
import { Home } from "./pages/Home";
import { ListingDetail } from "./pages/ListingDetail";
import { Login } from "./pages/Login";
import { MyListings } from "./pages/MyListings";
import { NewListing } from "./pages/NewListing";
import { NotFound } from "./pages/NotFound";
import { Privacy } from "./pages/Privacy";
import { Search } from "./pages/Search";
import { Verify } from "./pages/Verify";

const listings = (page: ReactNode) => <RequireListings>{page}</RequireListings>;
const loggedIn = (page: ReactNode) => <RequireLogin>{page}</RequireLogin>;
const verified = (page: ReactNode) =>
  listings(loggedIn(<RequireVerified>{page}</RequireVerified>));

export function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<Home />} />
        <Route path="search" element={<Search />} />
        {/* the keys give each page its own form state */}
        <Route path="login" element={<Login key="login" />} />
        <Route path="register" element={<Login key="register" register />} />
        <Route path="account" element={loggedIn(<Account />)} />
        <Route path="account-deleted" element={<AccountDeleted />} />
        <Route path="verify" element={listings(loggedIn(<Verify />))} />
        <Route path="listings" element={listings(<Browse />)} />
        <Route path="listings/new" element={verified(<NewListing />)} />
        <Route path="listings/:id" element={listings(<ListingDetail />)} />
        <Route path="listings/:id/edit" element={verified(<EditListing />)} />
        <Route path="my-listings" element={listings(loggedIn(<MyListings />))} />
        <Route path="privacy" element={<Privacy />} />
        <Route path="*" element={<NotFound />} />
      </Route>
    </Routes>
  );
}
