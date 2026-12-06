// Keep the camera preview and WebRTC responsive while Python processes a frame.
const PYODIDE = "https://cdn.jsdelivr.net/pyodide/v0.29.4/full/";
const modules = ["layout.py", "border.py", "search.py", "alignment.py", "detail.py", "tracker.py"];
let processFrame;

async function loadTracker() {
  importScripts(PYODIDE + "pyodide.js");
  const python = await loadPyodide({indexURL: PYODIDE});
  await python.loadPackage("opencv-python");
  await Promise.all(modules.map(async (name) => {
    const response = await fetch(new URL(name, self.location.href));
    if (!response.ok) throw new Error("Could not load " + name);
    python.FS.writeFile(name, await response.text());
  }));
  return python.runPython("from tracker import process_frame\nprocess_frame");
}

self.onmessage = async ({data}) => {
  try {
    if (data === "start") {
      processFrame = await loadTracker();
      self.postMessage({ready: true});
      return;
    }
    const {pixels, width, height, time, detail, size} = data;
    const frame = new Uint8Array(pixels);
    const layout = size ?? undefined;
    const result = detail
      ? processFrame(frame, width, height, time, layout, new Uint8Array(detail.pixels),
        detail.columns, detail.rows, detail.density, detail.corners)
      : processFrame(frame, width, height, time, layout);
    try {
      const [aim, corners, edgesDetected, features, measuredCorners, grid] = result.toJs();
      self.postMessage({aim, corners, edgesDetected, features, measuredCorners, grid});
    } finally {
      result.destroy();
    }
  } catch (error) {
    self.postMessage({error: String(error)});
  }
};
