export async function requestCamera(deviceId, highResolution, requireFast = false) {
  const source = deviceId ? {deviceId: {exact: deviceId}} : {facingMode: {ideal: "environment"}};
  const resize = navigator.mediaDevices.getSupportedConstraints()?.resizeMode ? {resizeMode: {ideal: "none"}} : {};
  const open = video => navigator.mediaDevices.getUserMedia({audio: false, video: {...source, ...video}});
  if (highResolution) {
    return open({...resize, width: {ideal: 3840}, height: {ideal: 2160}, frameRate: {ideal: 60}});
  }
  const size = {width: {ideal: 1280, max: 1280}, height: {ideal: 720, max: 1280}};
  try {
    return await open({...size, frameRate: {min: 59, ideal: 60, max: 60}});
  } catch (error) {
    if (requireFast || error.name !== "OverconstrainedError") throw error;
    return open({width: {ideal: 1280}, height: {ideal: 720}, frameRate: {ideal: 60, max: 60}});
  }
}

export async function availableCameras() {
  try {
    const devices = await navigator.mediaDevices.enumerateDevices();
    return devices.filter(device => device.kind === "videoinput" && device.deviceId);
  } catch {
    return [];
  }
}

export function ultraWideCamera(cameras) {
  return cameras.find(camera => /ultra[\s-]*wide|0[.,]5\s*[x×]/i.test(camera.label)
    && !/\b(front|user|selfie)\b/i.test(camera.label));
}

export async function zoomOut(track) {
  const minimum = track.getCapabilities?.().zoom?.min;
  const current = track.getSettings().zoom;
  if (Number.isFinite(minimum) && (current === undefined || current > minimum)) {
    await track.applyConstraints({...track.getConstraints(), advanced: [{zoom: minimum}]})
      .catch(() => {});
  }
}
