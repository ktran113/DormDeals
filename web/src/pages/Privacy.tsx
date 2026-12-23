import { useListingsStatus } from "../api/health";

/** What this app keeps. Change it whenever what is stored changes. */
export function Privacy() {
  // the account can only be deleted on a server with listings on
  const listings = useListingsStatus();
  return (
    <div className="privacy">
      <h1>Privacy</h1>
      <p>DormDeals is a student project. This is what it keeps, why, and who else sees it.</p>

      <h2>Searching</h2>
      <p>
        No account is needed. A search photo is used to find similar items and then discarded.
        While it uploads, the server may hold it in a temporary file.
      </p>

      <h2>What we store, and why</h2>
      {listings === "off" && (
        <p>
          Student listings are not switched on here, so of this list only your name, email
          address and password hash are stored.
        </p>
      )}
      <ul>
        <li>Your name, email address and a one-way hash of your password, so you can log in.</li>
        <li>Your verified UMD address, so that only students can post and see contact details.</li>
        <li>Verification codes, hashed, with the address each was made for.</li>
        <li>
          Your listings and their photos. Photos are re-encoded, which removes the location and
          other details a phone puts in them.
        </li>
        <li>
          For saved searches, a list of numbers describing the photo, not the photo, the name
          you give it and your maximum price. A record of which match alerts you were owed, to send each only once.
        </li>
        <li>Reports you make about listings.</li>
        <li>
          When you last used the site while logged in, updated at most once a day, to count how
          many people use it. We count users, listings, sales and alerts in total.
        </li>
      </ul>

      <h2>Who can see it</h2>
      <p>
        Anyone can see a listing and its photos. Verified UMD students also see the seller's
        name and UMD email address. Admins see reports and which account made each. Whoever runs the server can read what
        is stored.
      </p>

      <h2>In your browser</h2>
      <p>
        Your name, email address, user number and a login token that lasts 30 days, until you
        log out. We set no cookies, and there are no analytics or advertising scripts.
      </p>

      <h2>Server logs</h2>
      <p>
        For each request: which part of the site was used, whether it worked, how long it took
        and a random request number. No names, email addresses, photos, tokens or network
        addresses. To limit repeated requests, the server also holds your network address in
        memory, where it can stay until the server restarts.
      </p>

      <h2>Other companies involved</h2>
      <ul>
        <li>
          Vercel hosts these pages and Microsoft Azure runs the server. Each can see your network
          address and may keep its own records.
        </li>
        <li>Catalog pictures load from Amazon's image servers, and fonts from Google Fonts.</li>
        <li>
          No email, database or photo storage provider has been chosen yet. They will be named
          here before they hold anything of yours.
        </li>
      </ul>

      <h2>Deleting your data</h2>
      {listings === "on" && (
        <p>
          "Delete account" on your account page removes your account, listings, photos, saved
          searches and the records above. Copies in a database backup last until that backup is
          deleted.
        </p>
      )}
      {listings === "off" && (
        <p>
          There is no delete button here yet. Accounts are kept on the server's temporary disk
          and are lost when it restarts, but we cannot promise when that is.
        </p>
      )}
      {listings === "unknown" && (
        <p>Waiting for the server, to say how an account can be deleted here.</p>
      )}
      <p>
        To ask about your data, contact the maintainer through{" "}
        <a href="https://github.com/ktran113">this GitHub profile</a>. Do not put personal
        details in a public issue.
      </p>
    </div>
  );
}
