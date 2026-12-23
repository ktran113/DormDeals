import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test } from "vitest";
import { fakeApi, json, renderApp } from "../test/render";

const product = {
  id: 1,
  title: "Mesh office chair",
  price: 59.9,
  image_url: null,
  category: "Office_Products",
  score: 0.912,
};
const listing = {
  id: 7,
  title: "<script>alert(1)</script>",
  price_cents: 1500,
  condition: "good",
  area: "north_campus",
  photo: "/listings/7/photos/0",
  score: 0.8,
};
const health = (extra: object = { listings: true }) => () =>
  json({ status: "ok", indexed: 3, ...extra });
const photo = () => new File(["x"], "chair.jpg", { type: "image/jpeg" });

async function searchWith(file: File) {
  const user = userEvent.setup();
  await user.upload(screen.getByLabelText("Photo to search with"), file);
  await user.click(screen.getByRole("button", { name: "Find similar items" }));
}

describe("search", () => {
  test("shows student listings apart from the catalog", async () => {
    const calls = fakeApi({
      "GET /health": health(),
      "POST /search": () => json({ listings: [listing], catalog: [product] }),
    });
    renderApp("/search");
    await searchWith(photo());

    expect(await screen.findByText("Mesh office chair")).toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "For sale by students" })).toBeVisible();
    expect(screen.getByText(/Amazon reference catalog, not items for sale/)).toBeVisible();
    expect(screen.getByText("$59.90")).toBeVisible();
    expect(screen.getByText("$15.00")).toBeVisible();
    // the photo lives on the API, not on this site
    expect(screen.getByRole("img", { name: listing.title })).toHaveAttribute(
      "src",
      "http://api.test/listings/7/photos/0",
    );
    const search = calls.find((call) => call.path === "/search")!;
    expect(new URL(search.request.url).search).toBe("?grouped=true");
    expect(search.request.headers.get("Content-Type")).toMatch(/^multipart\/form-data/);
  });

  test("a title containing a script tag is shown as text", async () => {
    fakeApi({
      "GET /health": health(),
      "POST /search": () => json({ listings: [listing], catalog: [] }),
    });
    const { container } = renderApp("/search");
    await searchWith(photo());

    expect(await screen.findByRole("heading", { name: listing.title })).toBeVisible();
    expect(container.querySelector("script")).toBeNull();
  });

  test("works with a server from before listings", async () => {
    // no `listings` in /health, and /search answers with a bare list
    fakeApi({ "GET /health": health({}), "POST /search": () => json([product]) });
    renderApp("/search");
    await searchWith(photo());

    expect(await screen.findByText("Mesh office chair")).toBeInTheDocument();
    expect(screen.queryByText("For sale by students")).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Sell" })).not.toBeInTheDocument();
  });

  test("does not wait for /health", async () => {
    fakeApi({
      "GET /health": () => new Promise<Response>(() => {}),
      "POST /search": () => json({ listings: [], catalog: [product] }),
    });
    renderApp("/search");
    await searchWith(photo());

    expect(await screen.findByText("Mesh office chair")).toBeInTheDocument();
  });

  test.each([
    [413, { detail: "The file is larger than 15 MB." }, "The file is larger than 15 MB."],
    [429, { detail: "Too many attempts. Try again later." }, "Too many attempts"],
    [502, "bad gateway", "The request failed (HTTP 502)."],
  ])("shows what went wrong on a %i", async (status, body, message) => {
    fakeApi({ "GET /health": health(), "POST /search": () => json(body, status) });
    renderApp("/search");
    await searchWith(photo());

    expect(await screen.findByRole("alert")).toHaveTextContent(message);
    expect(screen.getByRole("button", { name: "Try again" })).toBeEnabled();
  });

  test("refuses a file over 15 MB without uploading it", async () => {
    const calls = fakeApi({ "GET /health": health() });
    renderApp("/search");
    const big = photo();
    Object.defineProperty(big, "size", { value: 15 * 1024 * 1024 + 1 });
    await searchWith(big);

    expect(await screen.findByRole("alert")).toHaveTextContent("larger than 15 MB");
    expect(calls.some((call) => call.path === "/search")).toBe(false);
  });

  test("a sample photo searches in one click", async () => {
    fakeApi({
      "GET /health": health(),
      "GET /samples/chair.jpg": () => new Response("jpeg bytes"),
      "POST /search": () => json({ listings: [], catalog: [product] }),
    });
    renderApp("/search");
    await userEvent.click(screen.getByRole("button", { name: /sample office chair/ }));

    expect(await screen.findByText("Mesh office chair")).toBeInTheDocument();
  });
});
