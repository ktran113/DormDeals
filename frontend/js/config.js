// Where the API lives. The frontend is hosted separately (Vercel) from the
// backend, so this must be absolute in production — a relative URL would
// resolve against the static host, which serves no API.
//
// Only the Vercel site needs an absolute URL. Everywhere else (localhost, a
// phone on your LAN, the backend's own URL) FastAPI serves these files, so
// the empty string means same origin.
const BACKEND_URL = ""; // the https:// URL printed by deploy/deploy.sh
const API_URL = location.hostname.endsWith(".vercel.app") ? BACKEND_URL : "";
