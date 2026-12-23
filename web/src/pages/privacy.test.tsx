import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it } from "vitest";
import { fakeApi, json, renderApp } from "../test/render";

it("can be reached from any page, logged out and with listings off", async () => {
  fakeApi({ "GET /health": () => json({ status: "ok", listings: false, alerts: false }) });
  renderApp("/search");
  await userEvent.click(screen.getByRole("link", { name: "Privacy" }));
  expect(screen.getByRole("heading", { level: 1, name: "Privacy" })).toBeTruthy();
  expect(screen.getByText(/removes your account, listings, photos/)).toBeTruthy();
});
