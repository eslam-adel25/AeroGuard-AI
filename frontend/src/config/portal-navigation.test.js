import assert from "node:assert/strict";
import test from "node:test";
import {
  getApplicationMode,
  isCentralPortalAvailable,
} from "./portal-navigation.js";

test("Central portal navigation is available in a browser", () => {
  assert.equal(isCentralPortalAvailable(undefined), true);
});

test("Central portal navigation is unavailable in Desktop", () => {
  assert.equal(isCentralPortalAvailable({ isDesktop: true }), false);
});

test("the Electron bridge takes precedence when selecting application mode", () => {
  assert.equal(getApplicationMode({ isDesktop: true }, "website"), "desktop");
  assert.equal(getApplicationMode(undefined, "desktop"), "desktop");
  assert.equal(getApplicationMode(undefined, "website"), "website");
  assert.equal(getApplicationMode(undefined, undefined), "website");
});
