/** Tests for things that would be wrong without anything looking broken. */
import { act, fireEvent, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";
import { expireSession, getSession, saveSession } from "./auth/session";
import { account, health, listing, logIn } from "./test/fixtures";
import { fakeApi, json, renderApp } from "./test/render";

const someoneElses = () => json(listing({ is_owner: false }));

test("what one login was shown is dropped when the login changes", async () => {
  logIn();
  fakeApi({
    "GET /health": health,
    "GET /account": account(),
    // only the first person may see the seller's address
    "GET /listings/7": ({ auth }) =>
      json(
        listing({
          is_owner: false,
          contact: auth === "Bearer tok" ? { name: "Bob", email: "bob@umd.edu" } : null,
        }),
      ),
  });
  renderApp("/listings/7");
  await screen.findByRole("link", { name: "bob@umd.edu" });

  // someone else logs in, for example in another tab
  act(() => saveSession({ access_token: "eve", user_id: 2, email: "eve@umd.edu", name: "Eve" }));

  await waitFor(() =>
    expect(screen.queryByRole("link", { name: "bob@umd.edu" })).not.toBeInTheDocument(),
  );
});

test("a late refusal of an old token leaves a newer login alone", () => {
  logIn();
  const old = getSession()!.token;
  saveSession({ access_token: "newer", user_id: 1, email: "ada@umd.edu", name: "Ada" });

  expireSession(old);

  expect(getSession()?.token).toBe("newer");
});

test("an unverified account cannot reach the posting form", async () => {
  logIn();
  fakeApi({ "GET /health": health, "GET /account": account(false) });
  renderApp("/listings/new");

  expect(await screen.findByRole("heading", { name: "Verify your email first" })).toBeVisible();
  expect(screen.queryByRole("button", { name: "Post listing" })).not.toBeInTheDocument();
});

test("the edit page refuses someone else's listing", async () => {
  logIn();
  fakeApi({ "GET /health": health, "GET /account": account(), "GET /listings/7": someoneElses });
  renderApp("/listings/7/edit");

  expect(await screen.findByRole("heading", { name: "Not your listing" })).toBeVisible();
  expect(screen.queryByRole("button", { name: "Save changes" })).not.toBeInTheDocument();
});

test("an unverified account is offered verification, not a report button", async () => {
  logIn();
  fakeApi({
    "GET /health": health,
    "GET /account": account(false),
    "GET /listings/7": () => json(listing({ is_owner: false })),
  });
  renderApp("/listings/7");

  expect(await screen.findByRole("link", { name: "Verify your UMD email" })).toBeVisible();
  expect(screen.queryByRole("button", { name: "Report this listing" })).not.toBeInTheDocument();
});

test("stops asking once the listing is searchable", async () => {
  logIn();
  let asked = 0;
  fakeApi({
    "GET /health": health,
    "GET /account": account(),
    "GET /listings/7": () =>
      json(listing({ search_state: ++asked < 2 ? "processing" : "searchable" })),
  });
  renderApp("/listings/7");
  await screen.findByText("Ready for visual search.", {}, { timeout: 4000 });

  // longer than the 2 s between polls
  await new Promise((resolve) => setTimeout(resolve, 2500));

  expect(asked).toBe(2);
}, 10_000);

test("pressing Post twice posts once", async () => {
  logIn();
  const calls = fakeApi({
    "GET /health": health,
    "GET /account": account(),
    "POST /listings": () => new Promise<Response>(() => {}),
  });
  renderApp("/listings/new");
  const user = userEvent.setup();
  await user.type(await screen.findByLabelText("Title"), "Lamp");
  await user.type(screen.getByLabelText("Price ($)"), "5");
  await user.upload(screen.getByLabelText(/^Photos/), new File(["x"], "a.jpg", { type: "image/jpeg" }));
  const button = screen.getByRole("button", { name: "Post listing" });
  await user.click(button);
  await user.click(button);

  expect(calls.filter((call) => call.method === "POST")).toHaveLength(1);
});

test("a dropped image can be searched, and a dropped document is ignored", () => {
  fakeApi({ "GET /health": health });
  renderApp("/search");
  const zone = screen.getByText(/Drop a photo/).parentElement!;
  const drop = (name: string, type: string) =>
    fireEvent.drop(zone, { dataTransfer: { files: [new File(["x"], name, { type })] } });

  drop("notes.pdf", "application/pdf");
  expect(screen.queryByRole("button", { name: "Find similar items" })).not.toBeInTheDocument();
  drop("chair.jpg", "image/jpeg");
  expect(screen.getByRole("button", { name: "Find similar items" })).toBeEnabled();
});

test("preview URLs are freed", async () => {
  let made = 0;
  URL.createObjectURL = () => `blob:${++made}`;
  const revoke = vi.fn();
  URL.revokeObjectURL = revoke;
  fakeApi({ "GET /health": health });
  const view = renderApp("/search");
  const input = screen.getByLabelText("Photo to search with");
  const photo = (name: string) => new File(["x"], name, { type: "image/jpeg" });

  await userEvent.upload(input, photo("a.jpg"));
  await userEvent.upload(input, photo("b.jpg"));
  expect(revoke.mock.calls).toEqual([["blob:1"]]);
  view.unmount();
  expect(revoke.mock.calls).toEqual([["blob:1"], ["blob:2"]]);
});
