import {availableCameras, requestCamera, ultraWideCamera, zoomOut} from "./camera-devices.js";
import {makeDetailCapture} from "./camera-detail.js";

const IMAGE_SIZE = 480;
const PREVIEW_SIZE = 720;
const CALLBACK_TIMEOUT = 400;
const RESULT_TIMEOUT = 1000;

export function startCamera(video, {deviceId, highResolution, getLayout, onCameras, onFrame, onMetrics, onStatus, onError}) {
  let active = true;
  let stream;
  let worker;
  let request;
  let watchdog;
  let useVideoCallbacks = typeof video.requestVideoFrameCallback === "function";
  const canvas = document.createElement("canvas");
  const context = canvas.getContext("2d", {willReadFrequently: true});
  const preview = document.createElement("canvas");
  const previewContext = preview.getContext("2d", {alpha: false});
  const captureDetail = highResolution ? makeDetailCapture() : null;
  let ready = false;
  let busy = false;
  let corners;
  let frameStarted;
  let metricsStarted;
  let lastPresented;
  let lastMediaTime;
  let captureFrames = 0;
  let processedFrames = 0;
  let processingMs = 0;
  let lastCallback;
  let lastResult;

  function schedule() {
    request = useVideoCallbacks ? video.requestVideoFrameCallback(sample) : requestAnimationFrame(sample);
  }

  function stop() {
    if (!active) return;
    active = false;
    clearInterval(watchdog);
    if (request !== undefined) {
      if (useVideoCallbacks) video.cancelVideoFrameCallback(request);
      else cancelAnimationFrame(request);
    }
    worker?.terminate();
    stream?.getTracks().forEach(track => track.stop());
    if (video.srcObject === stream) video.srcObject = null;
  }

  function fail(error) {
    if (!active) return;
    stop();
    onError(error);
  }

  function sample(now, metadata) {
    if (!active) return;
    lastCallback = now;
    schedule();
    if (video.readyState < 2 || video.paused || !video.videoWidth) return;
    const presented = metadata?.presentedFrames ?? video.getVideoPlaybackQuality?.().totalVideoFrames;
    if (metadata) {
      captureFrames += presented > lastPresented ? presented - lastPresented : 1;
    } else if (presented > 0) {
      captureFrames += lastPresented > 0 && presented >= lastPresented ? presented - lastPresented : 1;
    } else if (video.currentTime !== lastMediaTime) {
      captureFrames++;
    }
    lastPresented = presented;
    lastMediaTime = video.currentTime;
    if (!ready || busy) return;
    frameStarted = performance.now();
    const scale = Math.min(1, IMAGE_SIZE / Math.max(video.videoWidth, video.videoHeight));
    const width = Math.round(scale * video.videoWidth);
    const height = Math.round(scale * video.videoHeight);
    if (canvas.width !== width || canvas.height !== height) {
      canvas.width = width;
      canvas.height = height;
    }
    const previewScale = Math.min(1, PREVIEW_SIZE / Math.max(video.videoWidth, video.videoHeight));
    const previewWidth = Math.round(previewScale * video.videoWidth);
    const previewHeight = Math.round(previewScale * video.videoHeight);
    if (preview.width !== previewWidth || preview.height !== previewHeight) {
      preview.width = previewWidth;
      preview.height = previewHeight;
    }
    // Snapshot once. The preview and the input to Python share these pixels.
    previewContext.drawImage(video, 0, 0, previewWidth, previewHeight);
    context.drawImage(preview, 0, 0, width, height);
    const {data} = context.getImageData(0, 0, width, height);
    const detail = captureDetail?.(video, corners, width, height);
    const buffers = detail ? [data.buffer, detail.pixels] : [data.buffer];
    busy = true;
    worker.postMessage({pixels: data.buffer, width, height, time: now, detail, size: getLayout()}, buffers);
  }

  async function open() {
    let selectedId = deviceId;
    stream = await requestCamera(deviceId, highResolution);
    if (!active) {
      stream.getTracks().forEach(track => track.stop());
      return;
    }
    // Labels often become available only after the first successful capture.
    let cameras = await availableCameras();
    if (!active) return;
    const wide = !deviceId && ultraWideCamera(cameras);
    if (wide && wide.deviceId !== stream.getVideoTracks()[0].getSettings().deviceId) {
      const requireFast = !highResolution && stream.getVideoTracks()[0].getSettings().frameRate >= 59;
      stream.getTracks().forEach(track => track.stop());
      selectedId = wide.deviceId;
      stream = await requestCamera(selectedId, highResolution, requireFast).catch(() => {
        selectedId = "";
        return active ? requestCamera(selectedId, highResolution) : null;
      });
      if (!active) {
        stream?.getTracks().forEach(track => track.stop());
        return;
      }
      cameras = await availableCameras();
      if (!active) return;
    }
    const track = stream.getVideoTracks()[0];
    await zoomOut(track);
    if (!active) return;
    track.onended = () => fail(new Error("Camera disconnected."));
    onCameras(cameras, track.getSettings().deviceId || selectedId);
    video.srcObject = stream;
    await video.play();
    if (!active) return;

    worker = new Worker(new URL("./tracking-worker.js", import.meta.url));
    worker.onmessage = ({data}) => {
      if (!active) return;
      if (data.error) return fail(new Error(data.error));
      lastResult = performance.now();
      if (data.ready) {
        ready = true;
        onStatus("Waiting for camera frames…");
        return;
      }
      corners = data.corners;
      try {
        onFrame(data, preview);
      } catch (error) {
        return fail(error);
      }
      processedFrames++;
      processingMs += performance.now() - frameStarted;
      busy = false;
    };
    worker.onerror = event => fail(new Error(event.message || "Could not load tracking."));
    onStatus("Loading tracker…");
    worker.postMessage("start");
    lastCallback = metricsStarted = performance.now();
    schedule();
    watchdog = setInterval(() => {
      const now = performance.now();
      if (useVideoCallbacks && now - lastCallback > CALLBACK_TIMEOUT) {
        video.cancelVideoFrameCallback(request);
        useVideoCallbacks = false;
        lastPresented = undefined;
        schedule();
      }
      if (ready && now - lastResult > RESULT_TIMEOUT) {
        onStatus(busy ? "Waiting for tracker results…" : "Waiting for camera frames…");
      }
      const elapsed = now - metricsStarted;
      if (elapsed >= 1000) {
        onMetrics(captureFrames * 1000 / elapsed, video.videoWidth, video.videoHeight,
          processedFrames ? processingMs / processedFrames : null);
        metricsStarted = now;
        captureFrames = processedFrames = processingMs = 0;
      }
    }, 200);
  }

  open().catch(fail);
  return stop;
}
