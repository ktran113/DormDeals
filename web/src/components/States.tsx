import type { ReactNode } from "react";
import { useEffect, useState } from "react";

/** True once `active` has been true for this long. */
export function useSlow(active: boolean, ms = 4000) {
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    if (!active) return;
    const timer = setTimeout(() => setSlow(true), ms);
    return () => {
      clearTimeout(timer);
      setSlow(false);
    };
  }, [active, ms]);
  return active && slow;
}

export function Loading({ what = "Loading..." }: { what?: string }) {
  const slow = useSlow(true);
  return (
    <p className="state" role="status">
      {what}
      {slow && " The server sleeps when idle, so the first request takes longer."}
    </p>
  );
}

export function ErrorMessage({ error, retry }: { error: Error | null; retry?: () => void }) {
  if (!error) return null;
  return (
    <div className="alert alert-error" role="alert">
      {error.message}{" "}
      {retry && (
        <button type="button" className="btn btn-ghost btn-sm" onClick={retry}>
          Try again
        </button>
      )}
    </div>
  );
}

export function Notice({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="notice card">
      <h1>{title}</h1>
      {children}
    </div>
  );
}
