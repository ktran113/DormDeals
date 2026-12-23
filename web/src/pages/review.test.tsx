import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";
import { account, health, listing, logIn } from "../test/fixtures";
import { fakeApi, json, renderApp } from "../test/render";

test.each([{ status: "sold" }, { hidden: true }])(
  "says nothing about visual search for a listing that is %j",
  async (state) => {
    logIn();
    fakeApi({
      "GET /health": health,
      "GET /account": account(),
      "GET /listings/7": () => json(listing({ ...state, search_state: "processing" })),
      "GET /listings/7/photos/0": () => new Response("jpeg"),
    });
    renderApp("/listings/7");
    await screen.findByRole("heading", { name: "Desk lamp" });

    expect(screen.queryByText(/visual search|Processing the photo/)).not.toBeInTheDocument();
  },
);

test("student listings show even before /health answers, under their own heading", async () => {
  fakeApi({
    "GET /health": () => new Promise<Response>(() => {}),
    "POST /search": () =>
      json({
        listings: [
          {
            id: 7,
            title: "Desk lamp",
            price_cents: 1500,
            condition: "good",
            area: "other",
            photo: "/listings/7/photos/0",
            score: 0.8,
          },
        ],
        catalog: [
          { id: 1, title: "Mesh chair", price: 5, image_url: null, category: null, score: 0.5 },
        ],
      }),
  });
  renderApp("/search");
  await userEvent.upload(
    screen.getByLabelText("Photo to search with"),
    new File(["x"], "a.jpg", { type: "image/jpeg" }),
  );
  await userEvent.click(screen.getByRole("button", { name: "Find similar items" }));

  const forSale = await screen.findByRole("region", { name: "For sale by students" });
  const catalog = screen.getByRole("region", { name: "Similar products in the catalog" });
  expect(within(forSale).getByText("Desk lamp")).toBeInTheDocument();
  expect(within(forSale).queryByText("Mesh chair")).not.toBeInTheDocument();
  expect(within(catalog).getByText("Mesh chair")).toBeInTheDocument();
  expect(within(catalog).queryByText("Desk lamp")).not.toBeInTheDocument();
});

test("the account page says it is connecting while /health is pending", async () => {
  logIn();
  fakeApi({ "GET /health": () => new Promise<Response>(() => {}) });
  renderApp("/account");

  expect(await screen.findByText(/Connecting to the server/)).toBeVisible();
});

test("the account page offers a retry when /health fails", async () => {
  logIn();
  let working = false;
  fakeApi({
    "GET /health": () => (working ? health() : json({ detail: "Down." }, 400)),
    "GET /account": account(),
  });
  renderApp("/account");
  const retry = await screen.findByRole("button", { name: "Try again" });
  working = true;
  await userEvent.click(retry);

  expect(await screen.findByRole("button", { name: "Delete my account" })).toBeInTheDocument();
});

test("a form error appears next to the submit button", async () => {
  logIn();
  fakeApi({ "GET /health": health, "GET /account": account() });
  renderApp("/listings/new");
  const button = await screen.findByRole("button", { name: "Post listing" });
  await userEvent.click(button);

  await waitFor(() => expect(button.previousElementSibling).toBe(screen.getByRole("alert")));
});
