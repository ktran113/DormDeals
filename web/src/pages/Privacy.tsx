/** What this app keeps. Change it whenever what is stored changes. */
export function Privacy() {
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
      <ul>
        <li>Your name, email address and a one-way hash of your password, so you can log in.</li>
        <li>Your verified UMD address, so that only students can post and see contact details.</li>
        <li>Verification codes, hashed.</li>
        <li>
          Your listings and their photos. Photos are re-encoded, which removes the location and
          other details a phone puts in them.
        </li>
        <li>
          For saved searches, a list of numbers describing the photo, not the photo, and your
          maximum price. A record of which match alerts you were owed, to send each only once.
        </li>
        <li>Reports you make about listings.</li>
        <li>
          The last day you used the site while logged in, to count how many people use it. We
          count users, listings, sales and alerts in total.
        </li>
      </ul>

      <h2>Who can see it</h2>
      <p>
        Anyone can see a listing and its photos. Verified UMD students also see the seller's
        name and UMD email address. Admins see reports. Whoever runs the server can read what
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
        addresses. Your network address is held in memory for a short time to limit repeated
        requests.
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
      <p>
        "Delete account" on your account page removes your account, listings, photos, saved
        searches and the records above. Copies in a database backup last until that backup is
        deleted. To ask about your data, contact the maintainer through{" "}
        <a href="https://github.com/ktran113">this GitHub profile</a>. Do not put personal
        details in a public issue.
      </p>
    </div>
  );
}
