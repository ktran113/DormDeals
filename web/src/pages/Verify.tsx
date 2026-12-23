import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api, unwrap } from "../api/client";
import { useAccount } from "../auth/useAccount";
import { ErrorMessage, Loading, Notice } from "../components/States";

export function Verify() {
  const account = useAccount();
  const queryClient = useQueryClient();
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["account"] });

  const send = useMutation({
    mutationFn: () => unwrap(api.POST("/verify/request")),
    onSuccess: (result) => (result.verified ? refresh() : undefined),
  });
  const confirm = useMutation({
    mutationFn: (token: string) => unwrap(api.POST("/verify", { body: { token } })),
    onSuccess: refresh,
  });

  if (account.isError) {
    return <ErrorMessage error={account.error} retry={() => void account.refetch()} />;
  }
  if (!account.data) return <Loading />;
  if (account.data.verified) {
    return (
      <Notice title="You're verified">
        <p>You can post listings and see sellers' contact details.</p>
      </Notice>
    );
  }
  return (
    <div className="form-card card">
      <h1>Verify your email</h1>
      <p>
        Posting and seeing contact details need an @umd.edu or @terpmail.umd.edu address. We send a
        code to {account.data.email}.
      </p>
      <ErrorMessage error={send.error ?? confirm.error} />
      {send.isSuccess && (
        <p className="alert alert-success" role="status">
          Code sent. It is valid for 24 hours.
        </p>
      )}
      <p>
        <button
          type="button"
          className="btn btn-secondary"
          disabled={send.isPending}
          onClick={() => {
            confirm.reset();
            send.mutate();
          }}
        >
          {send.isSuccess ? "Send a new code" : "Email me a code"}
        </button>
      </p>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          const code = new FormData(event.currentTarget).get("code") as string;
          confirm.mutate(code.trim());
        }}
      >
        <div className="field">
          <label htmlFor="code">Verification code</label>
          <input id="code" name="code" autoComplete="one-time-code" required />
        </div>
        <button type="submit" className="btn btn-primary" disabled={confirm.isPending}>
          Verify
        </button>
      </form>
    </div>
  );
}
