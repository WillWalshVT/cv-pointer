// Trystero finds the other browser. Pointer samples go directly over WebRTC.
const LIBRARY = "https://esm.run/trystero@0.25.4";
export const INVITE_MS = 120_000;
const DELAY_INTERVAL_MS = 1_000;
const DELAY_TIMEOUT_MS = 1_500;

function randomHex(length) {
  return Array.from(crypto.getRandomValues(new Uint8Array(length)),
    byte => byte.toString(16).padStart(2, "0")).join("");
}

export function newInvite() {
  return randomHex(12) + "." + randomHex(16);
}

export async function connect(invite, role, callbacks) {
  if (!/^[a-f0-9]{24}\.[a-f0-9]{32}$/.test(invite)) {
    throw new Error("This pairing link is invalid. Scan a new QR code.");
  }
  const {joinRoom} = await import(LIBRARY);
  const [roomId, password] = invite.split(".");
  const expectedRole = role === "display" ? "phone" : "display";
  let claimed;
  let peer;
  const room = joinRoom({
    appId: "cv-pointer-grid-v3",
    password,
    rtcConfig: {iceServers: [{urls: "stun:stun.l.google.com:19302"}]},
  }, roomId, {
    async onPeerHandshake(peerId, send, receive) {
      await send(role);
      const {data} = await receive();
      if (data !== expectedRole || claimed) {
        throw new Error("This invitation is already in use.");
      }
      claimed = peerId;
    },
    onJoinError({peerId}) {
      if (!peer && claimed === peerId) claimed = undefined;
    },
  });
  const pointer = room.makeAction("pointer");
  const cursorSize = room.makeAction("cursor-size");
  const cursorRate = room.makeAction("cursor-rate");
  const layout = room.makeAction("grid-layout");
  const delayProbe = room.makeAction("delay", {kind: "request"});
  let sending = false;
  let delayTimer;
  let delayController;

  if (role === "display") delayProbe.onRequest = () => true;

  async function measureDelay(peerId, signal) {
    const started = performance.now();
    let delay = null;
    try {
      await delayProbe.request(true, {target: peerId, timeoutMs: DELAY_TIMEOUT_MS, signal});
      delay = performance.now() - started;
    } catch {
      // Clear the reading after a failed probe and try again while paired.
    }
    if (signal.aborted) return;
    callbacks.connectionDelay(delay);
    delayTimer = setTimeout(() => measureDelay(peerId, signal), DELAY_INTERVAL_MS);
  }

  function stopMeasuringDelay() {
    clearTimeout(delayTimer);
    delayController?.abort();
  }

  pointer.onMessage = (data, {peerId}) => {
    if (role === "display" && peerId === peer) callbacks.aim(data);
  };
  cursorSize.onMessage = (size, {peerId}) => {
    if (role === "display" && peerId === peer && ["small", "medium", "large"].includes(size)) {
      callbacks.cursorSize(size);
    }
  };
  cursorRate.onMessage = (rate, {peerId}) => {
    if (role === "phone" && peerId === peer && Number.isFinite(rate)) callbacks.cursorRate(rate);
  };
  layout.onMessage = (size, {peerId}) => {
    if (role === "phone" && peerId === peer) callbacks.layout?.(size);
  };
  room.onPeerJoin = (peerId) => {
    peer = peerId;
    callbacks.connected();
    if (role === "phone" && peer === peerId) {
      stopMeasuringDelay();
      delayController = new AbortController();
      void measureDelay(peerId, delayController.signal);
    }
  };
  room.onPeerLeave = (peerId) => {
    if (peer !== peerId) return;
    peer = claimed = undefined;
    stopMeasuringDelay();
    callbacks.disconnected();
  };
  return {
    reportCursorRate(rate, size) {
      if (peer && role === "display") {
        cursorRate.send(rate, {target: peer}).catch(() => {});
        layout.send(size, {target: peer}).catch(() => {});
      }
    },
    setCursorSize(size) {
      if (peer && role === "phone") cursorSize.send(size, {target: peer}).catch(() => {});
    },
    send(aim) {
      if (!peer || role !== "phone" || sending) return;
      sending = true;
      pointer.send({aim}, {target: peer}).catch(() => {}).finally(() => {
        sending = false;
      });
    },
    close() {
      peer = undefined;
      stopMeasuringDelay();
      room.leave();
    },
  };
}
