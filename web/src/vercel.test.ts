import { expect, test } from "vitest";
import config from "../vercel.json";

// The Vercel project was set up to serve plain files. Changing its Root
// Directory keeps that preset, so this file has to say how to build.
test("vercel.json overrides the project's build settings", () => {
  expect(config).toMatchObject({
    framework: "vite",
    installCommand: "npm ci",
    buildCommand: "npm run build",
    outputDirectory: "dist",
  });
});
