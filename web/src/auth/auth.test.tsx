import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test } from "vitest";
import { account, health, logIn } from "../test/fixtures";
import { fakeApi, json, renderApp } from "../test/render";

const token = () => localStorage.getItem("token");

describe("login", () => {
  test("goes back to the page that asked, and stores the old site's keys", async () => {
    fakeApi({
      "GET /health": health,
      "GET /account": account(),
      "POST /login": () =>
        json({ access_token: "new", user_id: 3, email: "ada@umd.edu", name: "Ada" }),
    });
    renderApp("/listings/new");
    await userEvent.type(await screen.findByLabelText("Email"), "ada@umd.edu");
    await userEvent.type(screen.getByLabelText("Password"), "correct horse");
    await userEvent.click(screen.getByRole("button", { name: "Log in" }));

    expect(await screen.findByRole("heading", { name: "Sell an item" })).toBeVisible();
    expect(
      ["token", "userId", "userEmail", "userName"].map((k) => localStorage.getItem(k)),
    ).toEqual(["new", "3", "ada@umd.edu", "Ada"]);
  });

  test("shows a wrong password", async () => {
    fakeApi({
      "GET /health": health,
      "POST /login": () => json({ detail: "Invalid email or password" }, 401),
    });
    renderApp("/login");
    await userEvent.type(screen.getByLabelText("Email"), "ada@umd.edu");
    await userEvent.type(screen.getByLabelText("Password"), "nope");
    await userEvent.click(screen.getByRole("button", { name: "Log in" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid email or password");
  });

  test("an expired token is cleared, even on a public page", async () => {
    logIn();
    fakeApi({
      "GET /health": health,
      "GET /account": () => json({ detail: "Invalid or expired token" }, 401),
    });
    renderApp("/search");

    expect(await screen.findByRole("alert")).toHaveTextContent("Your login expired");
    expect(token()).toBeNull();
  });

  test("an expired token on a private page asks to log in again", async () => {
    logIn();
    fakeApi({
      "GET /health": health,
      "GET /account": () => json({ detail: "Invalid or expired token" }, 401),
    });
    renderApp("/listings/new");

    expect(await screen.findByRole("heading", { name: "Log in" })).toBeVisible();
    expect(token()).toBeNull();
  });

  test("a server without listings is not asked for /account", async () => {
    logIn();
    const calls = fakeApi({ "GET /health": () => json({ status: "ok", indexed: 3 }) });
    renderApp("/account");
    await waitFor(() => expect(calls.length).toBeGreaterThan(0));

    expect(screen.getByText("ada@umd.edu")).toBeVisible();
    expect(screen.queryByText("Delete account")).not.toBeInTheDocument();
    expect(calls.map((c) => c.path)).toEqual(["/health"]);
    expect(token()).toBe("tok");
  });

  test("logging out from a private page goes home", async () => {
    logIn();
    fakeApi({ "GET /health": health, "GET /account": account() });
    renderApp("/account");
    await userEvent.click(screen.getByRole("button", { name: "Log out" }));

    expect(await screen.findByRole("heading", { name: /Find dorm items/ })).toBeVisible();
    expect(token()).toBeNull();
  });
});

test("verification: send a code, enter it", async () => {
  logIn();
  let verified = false;
  let sent: unknown;
  fakeApi({
    "GET /health": health,
    "GET /account": () => json({ name: "Ada", email: "ada@umd.edu", verified }),
    "POST /verify/request": () => json({ verified: false }),
    "POST /verify": async ({ request }) => {
      sent = await request.json();
      verified = true;
      return json({ verified });
    },
  });
  renderApp("/verify");
  await userEvent.click(await screen.findByRole("button", { name: "Email me a code" }));
  expect(await screen.findByRole("button", { name: "Send a new code" })).toBeVisible();
  await userEvent.type(screen.getByLabelText("Verification code"), " abc123 ");
  await userEvent.click(screen.getByRole("button", { name: "Verify" }));

  expect(await screen.findByRole("heading", { name: "You're verified" })).toBeVisible();
  expect(sent).toEqual({ token: "abc123" });
});

test("deleting the account needs the word typed, then logs out", async () => {
  logIn();
  const calls = fakeApi({
    "GET /health": health,
    "GET /account": account(),
    "DELETE /account": () => new Response(null, { status: 204 }),
  });
  renderApp("/account");
  const button = await screen.findByRole("button", { name: "Delete my account" });
  expect(button).toBeDisabled();
  await userEvent.type(screen.getByLabelText('Type "delete" to confirm'), "delete");
  await userEvent.click(button);

  expect(await screen.findByRole("heading", { name: "Account deleted" })).toBeVisible();
  expect(calls.some((c) => c.method === "DELETE")).toBe(true);
  expect(token()).toBeNull();
});
