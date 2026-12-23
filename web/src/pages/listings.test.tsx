import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test } from "vitest";
import { account, health, listing, logIn } from "../test/fixtures";
import { fakeApi, json, renderApp } from "../test/render";

describe("a listing", () => {
  test("shows contact details and a report button to another verified user", async () => {
    logIn();
    let reason: unknown;
    fakeApi({
      "GET /health": health,
      "GET /account": account(),
      "GET /listings/7": () =>
        json(listing({ is_owner: false, contact: { name: "Bob", email: "bob@umd.edu" } })),
      "POST /listings/7/report": async ({ request }) => {
        reason = await request.json();
        return new Response(null, { status: 204 });
      },
    });
    renderApp("/listings/7");
    expect(await screen.findByRole("link", { name: "bob@umd.edu" })).toBeVisible();
    await userEvent.click(await screen.findByRole("button", { name: "Report this listing" }));
    await userEvent.type(screen.getByLabelText("What is wrong with this listing?"), "Spam");
    await userEvent.click(screen.getByRole("button", { name: "Send report" }));

    expect(await screen.findByText(/has been reported/)).toBeVisible();
    expect(reason).toEqual({ reason: "Spam" });
    expect(screen.queryByRole("button", { name: "Mark as sold" })).not.toBeInTheDocument();
  });

  test("keeps asking while the photo is processing, then shows it is ready", async () => {
    logIn();
    let asked = 0;
    fakeApi({
      "GET /health": health,
      "GET /account": account(),
      "GET /listings/7": () =>
        json(listing({ search_state: ++asked < 2 ? "processing" : "searchable" })),
    });
    renderApp("/listings/7");
    expect(await screen.findByText(/Processing the photo/)).toBeVisible();
    expect(await screen.findByText("Ready for visual search.", {}, { timeout: 4000 })).toBeVisible();
  });

  test("tells the owner when processing failed", async () => {
    logIn();
    fakeApi({
      "GET /health": health,
      "GET /account": account(),
      "GET /listings/7": () => json(listing({ search_state: "failed" })),
    });
    renderApp("/listings/7");
    expect(await screen.findByRole("alert")).toHaveTextContent("could not be processed");
  });

  test("can be marked sold, and deleted only after confirming", async () => {
    logIn();
    const calls = fakeApi({
      "GET /health": health,
      "GET /account": account(),
      "GET /listings/7": () => json(listing()),
      "POST /listings/7/sold": () => json(listing({ status: "sold" })),
      "DELETE /listings/7": () => new Response(null, { status: 204 }),
      "GET /listings": () => json({ items: [], next_cursor: null }),
    });
    renderApp("/listings/7");
    await userEvent.click(await screen.findByRole("button", { name: "Mark as sold" }));
    expect(await screen.findByText("Sold.")).toBeVisible();

    await userEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(calls.some((c) => c.method === "DELETE")).toBe(false);
    await userEvent.click(screen.getByRole("button", { name: "Yes, delete it" }));
    expect(await screen.findByText("No listings match these filters.")).toBeVisible();
  });

  test("loads the owner's hidden photo with the login", async () => {
    logIn();
    const calls = fakeApi({
      "GET /health": health,
      "GET /account": account(),
      "GET /listings/7": () => json(listing({ hidden: true })),
      "GET /listings/7/photos/0": () => new Response("jpeg"),
    });
    renderApp("/listings/7");
    const photo = await screen.findByRole("img", { name: /photo 1 of 1/ });
    await waitFor(() => expect(photo).toHaveAttribute("src", "blob:test"));
    expect(calls.find((c) => c.path === "/listings/7/photos/0")!.auth).toBe("Bearer tok");
  });
});

test("browsing sends the filters in cents and loads further pages", async () => {
  const queries: string[] = [];
  fakeApi({
    "GET /health": health,
    "GET /listings": ({ request }) => {
      const params = new URL(request.url).searchParams;
      queries.push(params.toString());
      return params.has("cursor")
        ? json({ items: [listing({ id: 8, title: "Chair" })], next_cursor: null })
        : json({ items: [listing()], next_cursor: "abc" });
    },
  });
  renderApp("/listings");
  await screen.findByRole("heading", { name: "Desk lamp" });
  await userEvent.type(screen.getByLabelText("Highest price ($)"), "20.50");
  await userEvent.click(screen.getByRole("button", { name: "Filter" }));
  await userEvent.click(await screen.findByRole("button", { name: "Load more" }));

  expect(await screen.findByRole("heading", { name: "Chair" })).toBeVisible();
  expect(queries.slice(-2)).toEqual([
    "max_price_cents=2050",
    "max_price_cents=2050&cursor=abc",
  ]);
});
