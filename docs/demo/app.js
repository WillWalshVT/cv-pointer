import {connect, INVITE_MS, newInvite} from "./connection.js";
import {startCamera} from "./camera.js";
import {createGridOverlay} from "./grid-overlay.js";

const get = id => document.getElementById(id);
const pairing = get("pairing");
const qrCode = get("pairing-code");
const countdown = get("pairing-countdown");
const RECONNECT_MS = 5_000;
const screen = get("screen");
const phone = get("phone");
const video = get("camera");
const overlay = createGridOverlay(get("grid-overlay"));
const edgeCount = get("edge-count");
const cameraPicker = get("camera-picker");
const cursorSizePicker = get("cursor-size-picker");
const captureRate = get("capture-rate");
const cursorRate = get("cursor-rate");
const processingTime = get("processing-time");
const connectionDelay = get("connection-delay");
const dot = get("dot");
const failure = get("failure");

let room;
let invitationTimer;
let reconnectTimer;
let expiresAt;
let currentRoute;
let pointerTimer;
let cursorRateTimer;
let cursorUpdates = 0;
let stopCamera;
let screenSize;
let generation = 0;
const highResolution = new URLSearchParams(location.search).get("capture") === "4k";

const jitterMode = new URLSearchParams(location.search).get("jitter") === "1";
const jitterButton = jitterMode ? document.createElement("button") : null;
const jitterResult = jitterMode ? document.createElement("div") : null;
let jitterTrial;

if (jitterButton) {
  jitterButton.type = "button";
  jitterButton.textContent = "Measure jitter";
  jitterButton.style.pointerEvents = "auto";
  jitterButton.onclick = startJitterTrial;
  jitterResult.setAttribute("role", "status");
  get("performance").append(jitterButton, jitterResult);
}

function endJitterTrial(message) {
  if (!jitterTrial) return;
  clearTimeout(jitterTrial.timer);
  jitterTrial = undefined;
  jitterButton.disabled = false;
  jitterResult.textContent = message;
}

function startJitterTrial() {
  if (!screenSize) {
    jitterResult.textContent = "Waiting for display size.";
    return;
  }
  const startsAt = performance.now() + 2_000;
  // The pointer is positioned inside #target, inset by 4vmin on each side.
  const inset = 0.04 * Math.min(...screenSize);
  const [width, height] = screenSize.map(size => size - 2 * inset);
  jitterTrial = {
    startsAt,
    endsAt: startsAt + 10_000,
    width,
    height,
    points: [],
    timer: setTimeout(finishJitterTrial, 12_000),
  };
  jitterButton.disabled = true;
  jitterResult.textContent = "measuring 10s jitter";
}

function recordJitterSample(aim) {
  const now = performance.now();
  if (now < jitterTrial.startsAt || now >= jitterTrial.endsAt) return;
  if (aim?.length === 2 && aim.every(value => Number.isFinite(value) && value >= 0 && value <= 1)) {
    jitterTrial.points.push(aim);
  }
}

function finishJitterTrial() {
  const {points, width, height} = jitterTrial;
  const count = points.length;
  if (count < 20) {
    endJitterTrial("Too few samples. Try again.");
    return;
  }
  const medianCoordinate = axis => {
    const values = points.map(point => point[axis]).sort((a, b) => a - b);
    return (values[Math.floor((count - 1) / 2)] + values[Math.floor(count / 2)]) / 2;
  };
  const x = medianCoordinate(0);
  const y = medianCoordinate(1);
  const distances = points.map(aim => Math.hypot((aim[0] - x) * width, (aim[1] - y) * height))
    .sort((a, b) => a - b);
  const p95 = distances[Math.ceil(0.95 * count) - 1];
  endJitterTrial(`Jitter: ${p95.toFixed(2)}px P95`);
}

function showError(message, retry) {
  get("message").textContent = message;
  get("retry").onclick = () => {
    failure.hidden = true;
    retry();
  };
  failure.hidden = false;
}

function cleanup() {
  endJitterTrial("Jitter test cancelled.");
  generation++;
  clearTimeout(invitationTimer);
  clearTimeout(reconnectTimer);
  expiresAt = undefined;
  clearTimeout(pointerTimer);
  clearInterval(cursorRateTimer);
  showConnectionDelay(null);
  showTrackingStatus("Waiting for camera…");
  stopCamera?.();
  stopCamera = undefined;
  room?.close();
  room = undefined;
  dot.hidden = screen.hidden = phone.hidden = pairing.hidden = failure.hidden = true;
}

function showPointer(aim) {
  clearTimeout(pointerTimer);
  dot.hidden = true;
  if (!Array.isArray(aim) || aim.length !== 2
      || !aim.every(value => Number.isFinite(value) && value >= 0 && value <= 1)) return;
  dot.style.left = aim[0] * 100 + "%";
  dot.style.top = aim[1] * 100 + "%";
  dot.hidden = false;
  cursorUpdates++;
  pointerTimer = setTimeout(() => { dot.hidden = true; }, 250);
}

function showConnectionDelay(delay) {
  connectionDelay.textContent = `Connection delay: ${delay === null ? "—" : Math.round(delay) + " ms"}`;
}

function showTrackingStatus(message) {
  if (edgeCount.textContent !== message) edgeCount.textContent = message;
  overlay.clear();
}

async function showQR(invite) {
  if (!window.qrcode) {
    await new Promise((resolve, reject) => {
      const script = document.createElement("script");
      script.src = "https://cdn.jsdelivr.net/npm/qrcode-generator@1.4.4/qrcode.js";
      script.onload = resolve;
      script.onerror = reject;
      document.head.append(script);
    });
  }
  const url = new URL("./index.html", location.href);
  url.search = location.search;
  url.searchParams.set("phone", "1");
  // Leave the invitation in the fragment so refresh keeps it without sending
  // the pairing password to the web server as part of the URL request.
  url.hash = invite;
  const qr = window.qrcode(0, "M");
  qr.addData(url.href);
  qr.make();
  const image = new Image();
  image.src = qr.createDataURL(5, 20);
  image.alt = "Scan to pair a phone";
  return image;
}

function updateCountdown() {
  clearTimeout(invitationTimer);
  if (expiresAt === undefined) return;
  const remaining = expiresAt - Date.now();
  if (remaining <= 0) {
    pairing.hidden = true;
    void display();
    return;
  }
  const seconds = Math.ceil(remaining / 1000);
  countdown.textContent = Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");
  invitationTimer = setTimeout(updateCountdown, remaining - (seconds - 1) * 1000);
}

async function display() {
  cleanup();
  const run = generation;
  try {
    const invite = newInvite();
    const image = await showQR(invite);
    if (run !== generation) return;
    let pairedBefore = false;
    const connection = await connect(invite, "display", {
      connected() {
        if (run !== generation) return;
        if (!pairedBefore && expiresAt !== undefined && Date.now() >= expiresAt) {
          pairing.hidden = true;
          void display();
          return;
        }
        pairedBefore = true;
        clearTimeout(invitationTimer);
        clearTimeout(reconnectTimer);
        expiresAt = undefined;
        pairing.hidden = true;
        dot.dataset.size = "small";
        screen.hidden = false;
        cursorUpdates = 0;
        let lastReport = performance.now();
        cursorRateTimer = setInterval(() => {
          const now = performance.now();
          const {width, height} = screen.getBoundingClientRect();
          room?.reportCursorRate(cursorUpdates * 1000 / (now - lastReport), [width, height]);
          cursorUpdates = 0;
          lastReport = now;
        }, 1000);
      },
      disconnected() {
        if (run !== generation) return;
        showPointer(null);
        clearInterval(cursorRateTimer);
        // Let a phone reload and rejoin before opening a new invitation.
        reconnectTimer = setTimeout(display, RECONNECT_MS);
      },
      cursorSize(size) {
        if (run === generation) dot.dataset.size = size;
      },
      aim(packet) {
        if (run === generation) showPointer(packet?.aim);
      },
    });
    if (run !== generation) return connection.close();
    room = connection;
    if (!pairedBefore) {
      qrCode.replaceChildren(image);
      expiresAt = Date.now() + INVITE_MS;
      updateCountdown();
      pairing.hidden = false;
    }
  } catch (error) {
    console.error(error);
    if (run === generation) showError("Could not start pairing.", display);
  }
}

function openPhoneCamera(deviceId = "") {
  endJitterTrial("Jitter test cancelled. Camera changed.");
  const run = generation;
  stopCamera?.();
  phone.hidden = false;
  captureRate.textContent = "Image capture FPS: —";
  processingTime.textContent = "Processing time: —";
  showTrackingStatus("Waiting for camera…");
  cameraPicker.disabled = true;
  room?.send(null);
  stopCamera = startCamera(video, {
    deviceId,
    highResolution,
    getLayout: () => screenSize ?? null,
    onCameras(cameras, currentId) {
      const options = cameras.map((camera, index) =>
        new Option(camera.label || `Camera ${index + 1}`, camera.deviceId));
      cameraPicker.replaceChildren(new Option("Automatic rear camera", ""), ...options);
      cameraPicker.value = cameras.some(camera => camera.deviceId === currentId) ? currentId : "";
      cameraPicker.hidden = cameras.length < 2;
      cameraPicker.disabled = false;
    },
    onFrame(frame, preview) {
      const {aim, edgesDetected} = frame;
      const label = `Edges detected: ${edgesDetected}/4`;
      if (edgeCount.textContent !== label) edgeCount.textContent = label;
      overlay.draw(frame, preview);
      room?.send(aim);
      if (jitterTrial) recordJitterSample(aim);
    },
    onMetrics(fps, width, height, time) {
      const resolution = width && height ? ` (${width} × ${height})` : "";
      captureRate.textContent = `Image capture FPS: ${fps.toFixed(1)}${resolution}`;
      processingTime.textContent = `Processing time: ${time === null ? "—" : time.toFixed(1) + " ms"}`;
    },
    onStatus: showTrackingStatus,
    onError(error) {
      if (run !== generation) return;
      console.error(error);
      endJitterTrial("Jitter test cancelled. Camera error.");
      room?.send(null);
      showTrackingStatus("Waiting for camera…");
      phone.hidden = true;
      showError("Could not start the camera or tracker.", openPhoneCamera);
    },
  });
}

cameraPicker.onchange = () => openPhoneCamera(cameraPicker.value);
cursorSizePicker.onchange = () => room?.setCursorSize(cursorSizePicker.value);

async function join(invitation) {
  cleanup();
  screenSize = undefined;
  const retry = () => join(invitation);
  const run = generation;
  let paired = false;
  cursorRate.textContent = "Cursor update FPS: —";
  try {
    const connection = await connect(invitation, "phone", {
      cursorRate(rate) {
        if (run === generation) cursorRate.textContent = `Cursor update FPS: ${rate.toFixed(1)}`;
      },
      connectionDelay(delay) {
        if (run === generation) showConnectionDelay(delay);
      },
      layout(size) {
        if (run !== generation || !Array.isArray(size) || size.length !== 2
            || !size.every(value => Number.isFinite(value) && value >= 30)) return;
        if (jitterTrial && (size[0] !== screenSize[0] || size[1] !== screenSize[1])) {
          endJitterTrial("Jitter test cancelled. Display resized.");
        }
        screenSize = size;
      },
      connected() {
        if (run !== generation) return;
        paired = true;
        clearTimeout(invitationTimer);
        room?.setCursorSize(cursorSizePicker.value);
        openPhoneCamera();
      },
      disconnected() {
        if (run !== generation) return;
        cleanup();
        showError("Disconnected. Scan the current QR code.", retry);
      },
    });
    if (run !== generation) return connection.close();
    room = connection;
    if (paired) {
      room.setCursorSize(cursorSizePicker.value);
    } else {
      invitationTimer = setTimeout(() => {
        cleanup();
        showError("Could not pair. Scan the current QR code.", retry);
      }, 30_000);
    }
  } catch (error) {
    console.error(error);
    if (run === generation) showError(error.message || "Could not connect.", retry);
  }
}

function openCurrentRoute(force = false) {
  const invitation = location.hash.slice(1);
  const phoneRoute = new URLSearchParams(location.search).has("phone") || !!invitation;
  const route = phoneRoute ? "phone:" + invitation : "display";
  if (!force && route === currentRoute) return;
  currentRoute = route;

  if (!window.isSecureContext) {
    showError("Open the HTTPS address to use the camera.", () => location.reload());
  } else if (invitation) {
    void join(invitation);
  } else if (phoneRoute) {
    cleanup();
    showError("Scan the QR code on the computer to connect.", () => location.reload());
  } else {
    void display();
  }
}

window.addEventListener("hashchange", () => openCurrentRoute());
window.addEventListener("pagehide", cleanup);
window.addEventListener("pageshow", event => {
  if (event.persisted) openCurrentRoute(true);
  else updateCountdown();
});
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) updateCountdown();
});

openCurrentRoute();
