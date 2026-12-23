// Where the API lives. The site on Vercel and the API are different origins, so
// production needs an absolute URL. VITE_API_URL overrides it: .env.development
// sets it for `npm run dev`, and the tests set their own.
const BACKEND_URL = "https://dormdeals.blackriver-6a1c1f8e.northcentralus.azurecontainerapps.io";

export const API_URL: string =
  import.meta.env.VITE_API_URL ??
  (location.hostname.endsWith(".vercel.app") ? BACKEND_URL : "");

// Listing photo paths come back relative to the API, not to this site.
export const apiUrl = (path: string) => API_URL + path;

// Same limits as backend/src/uploads.py and models.py.
export const MAX_PHOTO_BYTES = 15 * 1024 * 1024;
export const MAX_PHOTOS = 4;
export const PHOTO_TYPES = "image/jpeg,image/png,image/webp,image/gif";
export const MAX_TITLE = 100;
export const MAX_DESCRIPTION = 2000;
export const MAX_REASON = 500;
