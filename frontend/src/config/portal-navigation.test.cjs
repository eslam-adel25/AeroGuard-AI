"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const { isCentralPortalAvailable } = require("./portal-navigation.cjs");

test("Central portal navigation is available in a browser", () => {
  assert.equal(isCentralPortalAvailable(undefined), true);
});

test("Central portal navigation is unavailable in Desktop", () => {
  assert.equal(isCentralPortalAvailable({ isDesktop: true }), false);
});
