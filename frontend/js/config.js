// Where the API lives. The frontend is hosted separately (Vercel) from the
// backend, so this must be absolute in production — a relative URL would
// resolve against the static host, which serves no API.
//
// Only the Vercel site needs an absolute URL. Everywhere else (localhost, a
// phone on your LAN, the backend's own URL) FastAPI serves these files, so
// the empty string means same origin.
const BACKEND_URL = "https://dormdeals.blackriver-6a1c1f8e.northcentralus.azurecontainerapps.io";
const API_URL = location.hostname.endsWith(".vercel.app") ? BACKEND_URL : "";
