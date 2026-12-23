import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test } from "vitest";
import { account, logIn } from "../test/fixtures";
import { fakeApi, json, renderApp } from "../test/render";

const health =
  (alerts: boolean, alerts_live = false) =>
  () =>
    json({ status: "ok", indexed: 3, listings: true, alerts, alerts_live });
const photo = () => new File(["x"], "chair.jpg", { type: "image/jpeg" });
const saved = (active: boolean) => ({
  id: 4,
  name: "Desk chair",
  max_price_cents: 2000,
  active,
  created_at: "2026-12-01T12:00:00Z",
});
const promise = /get an email when a UMD student posts/;

async function choosePhoto() {
  const user = userEvent.setup();
  await user.upload(screen.getByLabelText("Photo to search with"), photo());
  return user;
}

describe("alert text on the landing page", () => {
  test("is absent while alerts are enabled but nothing is delivered", async () => {
    const calls = fakeApi({ "GET /health": health(true, false) });
    renderApp("/");
    // the Browse link appears once /health has answered
    expect(await screen.findByRole("link", { name: "Browse" })).toBeVisible();
    expect(calls.length).toBeGreaterThan(0);
    expect(screen.queryByText(promise)).not.toBeInTheDocument();
  });

  test("appears once alerts are live", async () => {
    fakeApi({ "GET /health": health(true, true) });
    renderApp("/");
    expect(await screen.findByText(promise)).toBeVisible();
  });
});

describe("saving a search", () => {
  test("sends the photo, name and price in cents", async () => {
    logIn();
    const calls = fakeApi({
      "GET /health": health(true),
      "GET /account": account(),
      "POST /saved-searches": () => json(saved(true), 201),
    });
    renderApp("/search");
    const user = await choosePhoto();
    await user.type(await screen.findByLabelText("Name (optional)"), "Desk chair");
    await user.type(screen.getByLabelText("Highest price ($, optional)"), "20");
    await user.click(screen.getByRole("button", { name: "Save this search" }));

    expect(await screen.findByText(/Saved\./)).toBeVisible();
    const post = calls.find((call) => call.path === "/saved-searches")!;
    expect(post.auth).toBe("Bearer tok");
    const body = await post.request.text();
    expect(body).toContain('name="max_price_cents"\r\n\r\n2000');
    expect(body).toContain('name="file"');
  });

  test("asks a visitor to log in, and an unverified user to verify", async () => {
    fakeApi({ "GET /health": health(true) });
    const view = renderApp("/search");
    await choosePhoto();
    expect(await screen.findByText(/to save this search/)).toBeVisible();
    view.unmount();

    logIn();
    fakeApi({ "GET /health": health(true), "GET /account": account(false) });
    renderApp("/search");
    await choosePhoto();
    expect(await screen.findByRole("link", { name: "Verify your UMD email" })).toBeVisible();
  });

  test("is not offered when alerts are off", async () => {
    logIn();
    fakeApi({ "GET /health": health(false), "GET /account": account() });
    renderApp("/search");
    await choosePhoto();
    expect(await screen.findByRole("link", { name: "Browse" })).toBeVisible();
    expect(screen.queryByRole("button", { name: "Save this search" })).not.toBeInTheDocument();
  });
});

describe("wording about email", () => {
  const sent = /email me|be emailed/i;
  const trial = /no email is sent/;
  const api = (live: boolean) =>
    fakeApi({
      "GET /health": health(true, live),
      "GET /account": account(),
      "GET /saved-searches": () => json([saved(true)]),
    });

  test.each([false, true])("on the save form, live: %s", async (live) => {
    logIn();
    api(live);
    renderApp("/search");
    await choosePhoto();
    await screen.findByRole("button", { name: "Save this search" });
    expect(screen.queryByText(sent) !== null).toBe(live);
    expect(screen.queryByText(trial) !== null).toBe(!live);
  });

  test.each([false, true])("to a visitor, live: %s", async (live) => {
    api(live);
    renderApp("/search");
    await choosePhoto();
    expect(await screen.findByText(live ? sent : trial)).toBeVisible();
    expect(screen.queryByText(live ? trial : sent)).not.toBeInTheDocument();
  });

  test.each([false, true])("on the account page, live: %s", async (live) => {
    logIn();
    api(live);
    renderApp("/account");
    expect(await screen.findByText("Desk chair")).toBeVisible();
    expect(screen.queryByText(trial) !== null).toBe(!live);
  });
});

test("the account page switches a saved search back on and deletes it", async () => {
  logIn();
  let rows = [saved(false)];
  const calls = fakeApi({
    "GET /health": health(true),
    "GET /account": account(),
    "GET /saved-searches": () => json(rows),
    "PATCH /saved-searches/4": () => {
      rows = [saved(true)];
      return json(rows[0]);
    },
    "DELETE /saved-searches/4": () => {
      rows = [];
      return new Response(null, { status: 204 });
    },
  });
  renderApp("/account");
  const user = userEvent.setup();

  expect(await screen.findByText(/\(off\)/)).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Turn on Desk chair" }));
  expect(await screen.findByText(/\(on\)/)).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Delete Desk chair" }));
  await waitFor(() => expect(screen.getByText(/None yet/)).toBeVisible());
  const change = calls.find((call) => call.method === "PATCH")!;
  expect(await change.request.json()).toEqual({ active: true });
});
