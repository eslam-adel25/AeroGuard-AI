"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const test = require("node:test");

test("preload exposes fixed Desktop IPC operations and removable update subscriptions", () => {
  const invoked = [];
  const listeners = new Map();
  let exposedApi;
  const ipcRenderer = {
    invoke: async (channel, ...args) => {
      invoked.push({ channel, args });
      return { state: "IDLE" };
    },
    on: (channel, listener) => listeners.set(channel, listener),
    removeListener: (channel, listener) => {
      if (listeners.get(channel) === listener) listeners.delete(channel);
    },
  };
  const source = fs.readFileSync(path.join(__dirname, "preload.cjs"), "utf8");
  vm.runInNewContext(source, {
    require: (name) => {
      assert.equal(name, "electron");
      return {
        contextBridge: {
          exposeInMainWorld: (name, api) => {
            assert.equal(name, "aeroguardDesktop");
            exposedApi = api;
          },
        },
        ipcRenderer,
      };
    },
  });

  assert.equal(typeof exposedApi.checkForUpdate, "function");
  assert.equal(typeof exposedApi.downloadUpdate, "function");
  assert.equal(typeof exposedApi.installUpdate, "function");
  assert.equal(typeof exposedApi.connectAccount, "function");
  assert.equal("execute" in exposedApi, false);

  exposedApi.connectAccount();
  exposedApi.checkForUpdate();
  exposedApi.downloadUpdate();
  assert.deepEqual(invoked, [
    { channel: "aeroguard:connect-account", args: [] },
    { channel: "aeroguard:update-check", args: [] },
    { channel: "aeroguard:update-download", args: [] },
  ]);

  let progress;
  const unsubscribe = exposedApi.onUpdateProgress((value) => { progress = value; });
  const listener = listeners.get("aeroguard:update-progress");
  listener({}, { percent: 42 });
  assert.equal(progress.percent, 42);
  unsubscribe();
  assert.equal(listeners.has("aeroguard:update-progress"), false);

  let updateStatus;
  const unsubscribeStatus = exposedApi.onUpdateStatus((value) => { updateStatus = value; });
  listeners.get("aeroguard:update-status")({}, { state: "UPDATE_AVAILABLE" });
  assert.equal(updateStatus.state, "UPDATE_AVAILABLE");
  unsubscribeStatus();
  assert.equal(listeners.has("aeroguard:update-status"), false);
});
