import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it } from "vitest";
import { fakeApi, json, renderApp } from "../test/render";

const health = (listings: boolean) => ({
  "GET /health": () => json({ status: "ok", listings, alerts: false }),
});

it("can be reached from any page", async () => {
  fakeApi(health(false));
  renderApp("/search");
  await userEvent.click(screen.getByRole("link", { name: "Privacy" }));
  expect(screen.getByRole("heading", { level: 1, name: "Privacy" })).toBeTruthy();
});

it("promises no delete button where the server has none", async () => {
  fakeApi(health(false));
  renderApp("/privacy");
  expect(await screen.findByText(/There is no delete button/)).toBeTruthy();
  expect(screen.getByText(/lost when it restarts/)).toBeTruthy();
  expect(screen.queryByText(/"Delete account"/)).toBeNull();
});

it("points to the delete button where there is one", async () => {
  fakeApi(health(true));
  renderApp("/privacy");
  expect(await screen.findByText(/"Delete account" on your account page/)).toBeTruthy();
  expect(screen.queryByText(/There is no delete button/)).toBeNull();
});

it("claims neither before the server answers", () => {
  fakeApi({ "GET /health": () => new Promise<Response>(() => {}) });
  renderApp("/privacy");
  expect(screen.getByText(/Waiting for the server/)).toBeTruthy();
  expect(screen.queryByText(/"Delete account"|There is no delete button/)).toBeNull();
});
