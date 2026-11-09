"use strict";

const WebSocket = require("ws");

const MAX_FRAME_BYTES = 64 * 1024;
const MAX_RECONNECT_DELAY_MS = 60 * 1000;

function createRevocationClient({
  getTicket,
  getLocalAccessToken,
  handoff,
  acknowledge,
  nack = () => {},
  socketFactory = (url, options) => new WebSocket(url, options),
  random = Math.random,
  onState = () => {},
  onError = () => {},
}) {
  let socket = null;
  let reconnectTimer = null;
  let stopped = true;
  let connecting = false;
  let generation = 0;
  let attempts = 0;

  function state(value) {
    onState(value);
  }

  function scheduleReconnect() {
    if (stopped || reconnectTimer || connecting) return;
    const base = Math.min(1000 * 2 ** attempts, MAX_RECONNECT_DELAY_MS);
    attempts += 1;
    const delay = Math.floor(base * (0.75 + random() * 0.5));
    state("RECONNECTING");
    reconnectTimer = setTimeout(() => {
      reconnectTimer = null;
      void connect();
    }, delay);
    reconnectTimer.unref?.();
  }

  async function handleMessage(message, connectionGeneration) {
    if (connectionGeneration !== generation || stopped) return;
    const raw = Buffer.isBuffer(message) ? message : Buffer.from(String(message));
    if (raw.length > MAX_FRAME_BYTES) {
      onError(new Error("Revocation event exceeded the size limit."));
      socket?.close(1009, "message too large");
      return;
    }
    let envelope;
    try {
      envelope = JSON.parse(raw.toString("utf8"));
    } catch (error) {
      onError(new Error("Central sent an invalid revocation envelope.", { cause: error }));
      return;
    }
    if (
      envelope?.protocol_version !== 1 ||
      envelope.type !== "SIGNED_REVOCATION_EVENT" ||
      typeof envelope.event !== "string" ||
      envelope.event.length < 32 ||
      envelope.event.length > MAX_FRAME_BYTES
    ) {
      onError(new Error("Central sent an invalid revocation envelope."));
      return;
    }
    const eventParts = envelope.event.split(".");
    let eventId = null;
    try {
      eventId = JSON.parse(Buffer.from(eventParts[1], "base64url").toString("utf8")).event_id;
    } catch {
      onError(new Error("Local accepted an event with an invalid identity."));
      return;
    }
    if (typeof eventId !== "string") {
      onError(new Error("Local accepted an event without an event id."));
      return;
    }
    let result;
    try {
      result = await handoff(envelope.event, getLocalAccessToken());
    } catch (error) {
      onError(error);
      return;
    }
    if (result?.result !== "APPLIED" && result?.result !== "ALREADY_APPLIED") {
      if (result?.result === "RETRYABLE_ERROR" || result?.result === "REJECTED") {
        nack({
          event_id: eventId,
          code: result.code,
          retryable: result.result === "RETRYABLE_ERROR",
          socket,
        });
      }
      onError(new Error("Local did not persist the revocation event."));
      return;
    }
    acknowledge({ event_id: eventId, result: result.result, socket });
  }

  async function connect() {
    if (stopped || connecting || socket) return;
    connecting = true;
    const connectionGeneration = ++generation;
    try {
      const ticketGrant = await getTicket();
      if (
        stopped ||
        connectionGeneration !== generation ||
        typeof ticketGrant?.ticket !== "string" ||
        typeof ticketGrant.url !== "string"
      ) return;
      socket = socketFactory(ticketGrant.url, {
        headers: { "X-AeroGuard-Revocation-Ticket": ticketGrant.ticket },
        maxPayload: MAX_FRAME_BYTES,
        handshakeTimeout: 10000,
      });
      socket.on("open", () => {
        connecting = false;
        attempts = 0;
        state("CONNECTED");
      });
      socket.on("message", (message) => void handleMessage(message, connectionGeneration));
      socket.on("error", (error) => onError(error));
      socket.on("close", () => {
        if (connectionGeneration !== generation) return;
        socket = null;
        connecting = false;
        if (!stopped) scheduleReconnect();
      });
    } catch (error) {
      connecting = false;
      onError(error);
      scheduleReconnect();
    }
  }

  return {
    start() {
      if (!stopped) return;
      stopped = false;
      attempts = 0;
      void connect();
    },
    stop() {
      stopped = true;
      generation += 1;
      connecting = false;
      if (reconnectTimer) clearTimeout(reconnectTimer);
      reconnectTimer = null;
      const current = socket;
      socket = null;
      current?.removeAllListeners();
      current?.close(1000, "client stopped");
      state("DISCONNECTED");
    },
    getState() {
      return stopped ? "DISCONNECTED" : socket ? "CONNECTED" : "RECONNECTING";
    },
  };
}

module.exports = { createRevocationClient };
