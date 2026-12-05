const COLUMNS = 128;
const RADIUS = 9;

// Copy four narrow strips. Across each edge, retain the camera's pixel density.
export function makeDetailCapture() {
  const canvas = document.createElement("canvas");
  const context = canvas.getContext("2d", {willReadFrequently: true});

  return (video, corners, width, height) => {
    const sx = width / video.videoWidth;
    const sy = height / video.videoHeight;
    const density = 1 / Math.max(sx, sy);
    if (corners?.length !== 4 || density < 1.75) return null;

    const rows = 2 * Math.ceil(RADIUS * density) + 1;
    if (canvas.width !== COLUMNS || canvas.height !== 4 * rows) {
      canvas.width = COLUMNS;
      canvas.height = 4 * rows;
    }
    context.clearRect(0, 0, COLUMNS, canvas.height);
    for (let i = 0; i < 4; i++) {
      const [x, y] = corners[i];
      const [endX, endY] = corners[(i + 1) % 4];
      const dx = (endX - x) * width;
      const dy = (endY - y) * height;
      const length = Math.hypot(dx, dy);
      if (length < 12) continue;
      const u = dx * COLUMNS / length ** 2;
      const v = dy * COLUMNS / length ** 2;
      const nx = -dy * density / length;
      const ny = dx * density / length;
      context.save();
      context.beginPath();
      context.rect(0, i * rows, COLUMNS, rows);
      context.clip();
      context.setTransform(u * sx, nx * sx, v * sy, ny * sy,
        -u * x * width - v * y * height, i * rows + rows / 2 - nx * x * width - ny * y * height);
      context.drawImage(video, 0, 0);
      context.restore();
    }
    const pixels = context.getImageData(0, 0, COLUMNS, canvas.height).data.buffer;
    return {pixels, columns: COLUMNS, rows, density, corners};
  };
}
