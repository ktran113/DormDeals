/**
 * The login, kept in localStorage under the same keys the old site used, so
 * people stay logged in across the switch. All token handling is in this file,
 * so that changing where the token lives means changing only this.
 */
import { useSyncExternalStore } from "react";

export interface Session {
  token: string;
  userId: string;
  email: string;
  name: string;
}

interface State {
  session: Session | null;
  /** the server refused the last token */
  expired: boolean;
}

const KEYS = ["token", "userId", "userEmail", "userName"] as const;
const listeners = new Set<() => void>();
let expired = false;
let state: State = { session: null, expired: false };

function read(): State {
  const token = localStorage.getItem("token");
  // useSyncExternalStore needs the same object back until something changes
  if ((state.session?.token ?? null) !== token || state.expired !== expired) {
    state = {
      expired,
      session: token
        ? {
            token,
            userId: localStorage.getItem("userId") ?? "",
            email: localStorage.getItem("userEmail") ?? "",
            name: localStorage.getItem("userName") ?? "",
          }
        : null,
    };
  }
  return state;
}

const changed = () => listeners.forEach((listener) => listener());

export function subscribe(listener: () => void) {
  listeners.add(listener);
  // logging in or out in another tab
  window.addEventListener("storage", listener);
  return () => {
    listeners.delete(listener);
    window.removeEventListener("storage", listener);
  };
}

export const getSession = () => read().session;

export function saveSession(auth: {
  access_token: string;
  user_id: number;
  email: string;
  name: string;
}) {
  const values = [auth.access_token, String(auth.user_id), auth.email, auth.name];
  KEYS.forEach((key, i) => localStorage.setItem(key, values[i] ?? ""));
  expired = false;
  changed();
}

export function clearSession() {
  KEYS.forEach((key) => localStorage.removeItem(key));
  expired = false;
  changed();
}

/** Log out because the server refused this token. A newer login is left alone. */
export function expireSession(token: string) {
  if (getSession()?.token !== token) return;
  KEYS.forEach((key) => localStorage.removeItem(key));
  expired = true;
  changed();
}

export const useSession = () => useSyncExternalStore(subscribe, read);
