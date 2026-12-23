import { useMutation } from "@tanstack/react-query";
import { Link, useLocation, useNavigate } from "react-router";
import { api, unwrap } from "../api/client";
import { saveSession, useSession } from "../auth/session";
import { ErrorMessage } from "../components/States";

/** Log in, or register with `register`. */
export function Login({ register = false }: { register?: boolean }) {
  const navigate = useNavigate();
  const location = useLocation();
  const { expired } = useSession();
  // the page that sent us here
  const from = (location.state as { from?: string } | null)?.from;

  const submit = useMutation({
    mutationFn: ({ name, email, password }: Record<string, string>) =>
      unwrap(
        register
          ? api.POST("/register", { body: { name: name!, email: email!, password: password! } })
          : api.POST("/login", { body: { email: email!, password: password! } }),
      ),
    onSuccess: (auth) => {
      saveSession(auth);
      void navigate(from ?? "/search", { replace: true });
    },
  });

  return (
    <div className="form-card card">
      <h1>{register ? "Create account" : "Log in"}</h1>
      <p className="hint">Search works without an account.</p>
      {expired && !submit.error && (
        <p className="alert alert-error">Your login expired. Log in again.</p>
      )}
      <ErrorMessage error={submit.error} />
      <form
        onSubmit={(event) => {
          event.preventDefault();
          submit.mutate(
            Object.fromEntries(new FormData(event.currentTarget)) as Record<string, string>,
          );
        }}
      >
        {register && (
          <div className="field">
            <label htmlFor="name">Full name</label>
            <input id="name" name="name" autoComplete="name" required />
          </div>
        )}
        <div className="field">
          <label htmlFor="email">Email</label>
          <input id="email" name="email" type="email" autoComplete="email" required />
        </div>
        <div className="field">
          <label htmlFor="password">Password</label>
          <input
            id="password"
            name="password"
            type="password"
            autoComplete={register ? "new-password" : "current-password"}
            minLength={register ? 6 : undefined}
            required
          />
        </div>
        <button type="submit" className="btn btn-primary" disabled={submit.isPending}>
          {submit.isPending ? "Please wait..." : register ? "Create account" : "Log in"}
        </button>
      </form>
      <p>
        {register ? "Already have an account? " : "No account? "}
        <Link className="text-link" to={register ? "/login" : "/register"} state={location.state}>
          {register ? "Log in" : "Sign up"}
        </Link>
      </p>
    </div>
  );
}
