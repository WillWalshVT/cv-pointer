// Present a camera snapshot and its grid together, in one canvas draw.
export function createGridOverlay(canvas) {
  const context = canvas.getContext("2d");
  let viewport;

  function measure(image) {
    const width = canvas.clientWidth, height = canvas.clientHeight;
    if (!width || !height) return null;
    const density = Math.min(2, window.devicePixelRatio || 1);
    const pixelWidth = Math.round(width * density), pixelHeight = Math.round(height * density);
    if (canvas.width !== pixelWidth || canvas.height !== pixelHeight) {
      canvas.width = pixelWidth;
      canvas.height = pixelHeight;
    }
    context.setTransform(density, 0, 0, density, 0, 0);
    const scale = Math.min(width / image.width, height / image.height);
    const imageWidth = image.width * scale, imageHeight = image.height * scale;
    return {width, height, imageWidth, imageHeight, left: (width - imageWidth) / 2,
      top: (height - imageHeight) / 2, sourceWidth: image.width, sourceHeight: image.height};
  }

  function draw(current, image) {
    if (!viewport || image.width !== viewport.sourceWidth || image.height !== viewport.sourceHeight) {
      viewport = measure(image);
    }
    if (!viewport) return;
    const {width, height, imageWidth, imageHeight, left, top} = viewport;
    context.clearRect(0, 0, width, height);
    context.drawImage(image, left, top, imageWidth, imageHeight);
    if (current.corners.length !== 4) return;
    const {corners, features, measuredCorners, grid} = current;
    const toCanvas = ([x, y]) => [left + x * imageWidth, top + y * imageHeight];
    const isVisible = ([x, y]) => x >= 0 && x <= 1 && y >= 0 && y <= 1;

    context.save();
    context.beginPath();
    context.rect(left, top, imageWidth, imageHeight);
    context.clip();

    const segments = [], estimated = [], ticks = [];
    for (const [a, b, seenA, seenB] of grid) {
      if (isVisible(a)) ticks.push([a, seenA]);
      if (isVisible(b)) ticks.push([b, seenB]);
      (seenA && seenB ? segments : estimated).push([a, b]);
    }

    function stroke(lines, color, dash) {
      context.beginPath();
      for (const [a, b] of lines) {
        context.moveTo(...toCanvas(a));
        context.lineTo(...toCanvas(b));
      }
      context.strokeStyle = color;
      context.lineWidth = 1.4;
      context.setLineDash(dash);
      context.stroke();
    }

    function dots(points, radius, color, outline = false) {
      context.beginPath();
      for (const point of points) {
        if (!isVisible(point)) continue;
        const [x, y] = toCanvas(point);
        context.moveTo(x + radius, y);
        context.arc(x, y, radius, 0, 2 * Math.PI);
      }
      context.fillStyle = color;
      context.fill();
      if (outline) {
        context.strokeStyle = "#111";
        context.lineWidth = 1;
        context.setLineDash([]);
        context.stroke();
      }
    }

    stroke(estimated, "#67e7f1aa", [5, 4]);
    stroke(segments, "#67e7f1d9", []);
    dots(features.map(point => point.slice(2)), 1.6, "#67e7f1");
    dots(ticks.filter(([, seen]) => !seen).map(([point]) => point), 2.3, "#67e7f170");
    dots(ticks.filter(([, seen]) => seen).map(([point]) => point), 3, "#67e7f1", true);
    dots(corners.filter((_, i) => !measuredCorners[i]), 4, "#ffd077", true);
    dots(corners.filter((_, i) => measuredCorners[i]), 4, "#78ff95", true);

    context.restore();
  }

  new ResizeObserver(() => { viewport = null; }).observe(canvas);

  return {
    draw,
    clear() {
      context.clearRect(0, 0, canvas.width, canvas.height);
      viewport = null;
    },
  };
}
