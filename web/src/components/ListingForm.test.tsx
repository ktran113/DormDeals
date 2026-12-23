import { focusManager } from "@tanstack/react-query";
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, test } from "vitest";
import { account, health, listing, logIn } from "../test/fixtures";
import { fakeApi, json, renderApp, type Call } from "../test/render";

beforeEach(logIn);

const image = (name: string, size?: number) => {
  const file = new File(["x"], name, { type: "image/jpeg" });
  if (size) Object.defineProperty(file, "size", { value: size });
  return file;
};

async function openForm(handlers = {}) {
  let sent: FormData | undefined;
  const calls = fakeApi({
    "GET /health": health,
    "GET /account": account(),
    "POST /listings": async ({ request }: Call) => {
      sent = await request.formData();
      return json(listing({ search_state: "processing" }), 201);
    },
    "GET /listings/7": () => json(listing()),
    ...handlers,
  });
  renderApp("/listings/new");
  await screen.findByRole("button", { name: "Post listing" });
  return { calls, sent: () => sent, user: userEvent.setup() };
}

const post = () => userEvent.click(screen.getByRole("button", { name: "Post listing" }));
const posts = (calls: Call[]) => calls.filter((c) => c.method === "POST");

describe("posting a listing", () => {
  test("sends the price in cents, the photos in order, and shows the listing", async () => {
    const { calls, sent, user } = await openForm();
    await user.type(screen.getByLabelText("Title"), "  Desk lamp ");
    await user.type(screen.getByLabelText("Price ($)"), "19.99");
    await user.selectOptions(screen.getByLabelText("Condition"), "Like new");
    await user.selectOptions(screen.getByLabelText("Area"), "South Campus");
    await user.upload(screen.getByLabelText(/^Photos/), [image("a.jpg"), image("b.jpg")]);
    expect(screen.getByRole("img", { name: /Preview of photo 2: b.jpg/ })).toBeInTheDocument();
    await post();

    expect(await screen.findByRole("heading", { name: "Desk lamp" })).toBeVisible();
    const form = sent()!;
    expect(form.get("title")).toBe("Desk lamp");
    expect(form.get("price_cents")).toBe("1999");
    expect(form.get("condition")).toBe("like_new");
    expect(form.get("area")).toBe("south_campus");
    expect(form.getAll("photos")).toHaveLength(2);
    expect(posts(calls)[0]!.auth).toBe("Bearer tok");
  });

  test.each([
    ["", "5", "Give the listing a title."],
    ["Lamp", "1.999", "Enter a price"],
    ["Lamp", "20000", "Enter a price"],
    ["Lamp", "5", "Add at least one photo."],
  ])("refuses title %j and price %j", async (title, price, message) => {
    const { calls, user } = await openForm();
    if (title) await user.type(screen.getByLabelText("Title"), title);
    await user.type(screen.getByLabelText("Price ($)"), price);
    await post();

    expect(screen.getByRole("alert")).toHaveTextContent(message);
    expect(posts(calls)).toHaveLength(0);
  });

  test("takes at most 4 photos of 15 MB, and they can be removed", async () => {
    const { user } = await openForm();
    const input = screen.getByLabelText(/^Photos/);
    await user.upload(input, image("big.jpg", 15 * 1024 * 1024 + 1));
    expect(screen.getByRole("alert")).toHaveTextContent("big.jpg is larger than 15 MB.");

    await user.upload(input, ["a", "b", "c", "d"].map((n) => image(`${n}.jpg`)));
    await user.upload(input, image("e.jpg"));
    expect(screen.getByRole("alert")).toHaveTextContent("at most 4 photos");
    expect(screen.getAllByRole("img")).toHaveLength(4);

    await user.click(screen.getByRole("button", { name: "Remove photo 1" }));
    expect(screen.getAllByRole("img")).toHaveLength(3);
  });

  test("shows the server's reason when it refuses", async () => {
    const { user } = await openForm({
      "POST /listings": () => json({ detail: "Too many attempts. Try again later." }, 429),
    });
    await user.type(screen.getByLabelText("Title"), "Lamp");
    await user.type(screen.getByLabelText("Price ($)"), "5");
    await user.upload(screen.getByLabelText(/^Photos/), image("a.jpg"));
    await post();

    expect(await screen.findByRole("alert")).toHaveTextContent("Too many attempts");
  });
});

test("editing sends the changed fields and no photos", async () => {
  let body: unknown;
  fakeApi({
    "GET /health": health,
    "GET /account": account(),
    "GET /listings/7": () => json(listing()),
    "PATCH /listings/7": async ({ request }) => {
      body = await request.json();
      return json(listing({ price_cents: 500 }));
    },
  });
  renderApp("/listings/7/edit");
  const user = userEvent.setup();
  const price = await screen.findByLabelText("Price ($)");
  expect(price).toHaveValue("19.99");
  expect(screen.queryByLabelText(/^Photos/)).not.toBeInTheDocument();
  await user.clear(price);
  await user.type(price, "5");
  await user.click(screen.getByRole("button", { name: "Save changes" }));

  await waitFor(() => expect(screen.getByText("$5.00")).toBeVisible());
  expect(body).toEqual({
    title: "Desk lamp",
    description: "Works",
    price_cents: 500,
    condition: "good",
    area: "north_campus",
  });
});

test("a failed refetch does not take the edit form away", async () => {
  let asked = 0;
  fakeApi({
    "GET /health": health,
    "GET /account": account(),
    "GET /listings/7": () =>
      ++asked === 1 ? json(listing()) : json({ detail: "Try later." }, 400),
  });
  renderApp("/listings/7/edit");
  const title = await screen.findByLabelText("Title");
  await userEvent.type(title, " XL");

  // coming back to the tab refetches
  focusManager.setFocused(false);
  focusManager.setFocused(true);
  await waitFor(() => expect(asked).toBe(2));
  await new Promise((resolve) => setTimeout(resolve, 50));

  expect(screen.getByLabelText("Title")).toHaveValue("Desk lamp XL");
  focusManager.setFocused(undefined);
});
