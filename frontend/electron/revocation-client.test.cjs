"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const { EventEmitter } = require("node:events");
const { createRevocationClient } = require("./revocation-client.cjs");

class FakeSocket extends EventEmitter {
  constructor() {
    super();
    this.readyState = 0;
    this.sent = [];
  }
  send(value) {
    this.sent.push(JSON.parse(value));
  }
  close() {
    this.readyState = 3;
    this.emit("close");
  }
}

function flush() {
  return new Promise((resolve) => setImmediate(resolve));
}

test("revocation client obtains fresh tickets, hands off, and ACKs after Local persistence", async () => {
  const sockets = [];
  const acknowledgements = [];
  const handoffs = [];
  let tickets = 0;
  const client = createRevocationClient({
    getTicket: async () => ({
      ticket: `ticket-${++tickets}`,
      url: "wss://central.example.test/api/v1/desktop/revocations/connect",
    }),
    getLocalAccessToken: () => "local-token",
    handoff: async (event, token) => {
      handoffs.push({ event, token });
      return { result: "APPLIED" };
    },
    acknowledge: (message) => {
      acknowledgements.push(message);
      message.socket.send(JSON.stringify({
        protocol_version: 1,
        type: "EVENT_ACK",
        event_id: message.event_id,
        result: message.result,
      }));
    },
    socketFactory: (_url, options) => {
      const socket = new FakeSocket();
      socket.options = options;
      sockets.push(socket);
      return socket;
    },
  });

  client.start();
  await flush();
  sockets[0].readyState = 1;
  sockets[0].emit("open");
  const payload = {
    event_id: "event-1",
    iss: "urn:aeroguard:central-license-authority",
  };
  const encoded = Buffer.from(JSON.stringify(payload)).toString("base64url");
  sockets[0].emit("message", Buffer.from(JSON.stringify({
    protocol_version: 1,
    type: "SIGNED_REVOCATION_EVENT",
    event: `header.${encoded}.signature`,
  })));
  await flush();
  assert.deepEqual(handoffs, [{
    event: `header.${encoded}.signature`,
    token: "local-token",
  }]);
  assert.equal(acknowledgements[0].event_id, "event-1");
  assert.equal(acknowledgements[0].result, "APPLIED");
  client.stop();
});

test("revocation client does not ACK rejected Local events", async () => {
  const sockets = [];
  const acknowledgements = [];
  const nacks = [];
  const client = createRevocationClient({
    getTicket: async () => ({
      ticket: "ticket",
      url: "wss://central.example.test/api/v1/desktop/revocations/connect",
    }),
    getLocalAccessToken: () => "local-token",
    handoff: async () => ({ result: "REJECTED" }),
    acknowledge: (message) => acknowledgements.push(message),
    nack: (message) => nacks.push(message),
    socketFactory: () => {
      const socket = new FakeSocket();
      sockets.push(socket);
      return socket;
    },
  });
  client.start();
  await flush();
  sockets[0].readyState = 1;
  sockets[0].emit("open");
  const encoded = Buffer.from(JSON.stringify({ event_id: "event-2" })).toString("base64url");
  sockets[0].emit("message", JSON.stringify({
    protocol_version: 1,
    type: "SIGNED_REVOCATION_EVENT",
    event: `header.${encoded}.signature`,
  }));
  await flush();
  assert.equal(acknowledgements.length, 0);
  assert.equal(nacks.length, 1);
  assert.equal(nacks[0].event_id, "event-2");
  client.stop();
});
