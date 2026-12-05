"""Measure the outer edge of the white border and the ticks attached to it."""

import cv2
import numpy as np

from layout import intersection, length, normal, visible


def sample(image, points):
    x, y = np.float32(points).reshape(-1, 2).T
    return cv2.remap(image, x[:, None], y[:, None], cv2.INTER_LINEAR).reshape(points.shape[:-1]).astype(np.float32)


def clip_line(shape, start, end):
    """Return the visible portion as distances along the original line segment."""
    delta = end - start
    low, high = 0.0, 1.0
    for position, step, maximum in zip(start, delta, np.array(shape[::-1]) - 3):
        if abs(step) < 0.001:
            if not 2 <= position <= maximum:
                return None
        else:
            edges = sorted(((2 - position) / step, (maximum - position) / step))
            low, high = max(low, edges[0]), min(high, edges[1])
    if high <= low:
        return None
    return start + low * delta, start + high * delta


def seam_samples(image, points, inward, offsets, half_gap):
    """Find the strongest black-to-white crossing in each perpendicular strip."""
    strips = points[:, None] + offsets[None, :, None] * inward
    values = sample(image, strips)
    gap = 2 * half_gap
    contrast = values[:, gap:] - values[:, :-gap]
    centers = offsets[half_gap:-half_gap]
    inside = visible(strips[:, gap:], image.shape, 1) & visible(strips[:, :-gap], image.shape, 1)
    score = np.where(inside, contrast / (1 + 0.18 * abs(centers)), -1)
    best = np.argmax(score, axis=1)
    rows = np.arange(len(points))
    good = score[rows, best] >= 14
    if np.count_nonzero(good) < 5:
        return None
    rows, best = rows[good], best[good]
    # Interpolate at half the brightness rise.
    profiles = values[rows[:, None], best[:, None] + np.arange(gap + 1)]
    halfway = (profiles[:, 0] + profiles[:, -1]) / 2
    step = np.argmax(profiles[:, 1:] >= halfway[:, None], axis=1)
    before, after = profiles[np.arange(len(rows)), step], profiles[np.arange(len(rows)), step + 1]
    crossing = offsets[best + step] + (halfway - before) / np.maximum(1, after - before)
    return points[rows] + crossing[:, None] * inward


def measure_seam(gray, start, end, radius=7):
    """Measure a seam running clockwise around the screen. Its inside is on the left normal."""
    segment = clip_line(gray.shape, start, end)
    if segment is None:
        return None
    start, end = segment
    span = length(end - start)
    if span < 20:
        return None
    tangent = (end - start) / span
    stations = np.linspace(0.03, 0.97, min(32, 5 + int(span / 4)), dtype=np.float32)
    stations += 0.009 * np.sin(np.arange(len(stations)) * 2.3)
    points = start + stations[:, None] * (end - start)
    hits = seam_samples(gray, points, normal(tangent), np.arange(-radius, radius + 1, dtype=np.float32), 2)
    if hits is None:
        return None
    return fit_line(hits, tangent, span)


def fit_line(hits, tangent, span):
    dx, dy, x, y = cv2.fitLine(hits, cv2.DIST_HUBER, 0, 0.02, 0.02).ravel()
    direction = np.float32([dx, dy])
    point = np.float32([x, y])
    if direction @ tangent < 0:
        direction = -direction
    inliers = abs((hits - point) @ normal(direction)) < 1.8
    if inliers.sum() < max(5, 0.65 * len(hits)) or direction @ tangent < 0.965:
        return None
    if np.ptp((hits[inliers] - point) @ direction) < max(15, 0.32 * span):
        return None
    return point, direction


def tick_runs(gray, origin, tangent, inward, start, end):
    """Return distances to the two junctions of each visible tick."""
    distances = np.arange(start, end, 0.5, dtype=np.float32)
    if len(distances) < 18:
        return np.empty((0, 2), np.float32)
    points = origin + distances[:, None] * tangent
    inside = sample(gray, points + 1.45 * inward)
    outside = sample(gray, points - 1.8 * inward)
    rise = inside - outside
    valid = visible(points + 2 * inward, gray.shape, 1) & visible(points - 2 * inward, gray.shape, 1)
    bright = valid & (inside >= 75) & (rise < 0.38 * np.maximum(25, inside - 40))
    bright = cv2.morphologyEx(bright.astype(np.uint8)[None], cv2.MORPH_CLOSE, np.ones((1, 3), np.uint8))[0]
    changes = np.flatnonzero(np.diff(np.r_[0, bright, 0]))
    runs = []
    for a, b in zip(changes[::2], changes[1::2]):
        if a < 4 or b + 4 >= len(rise) or not 3 <= b - a <= 65:
            continue
        before, after = np.median(rise[a-4:a]), np.median(rise[b:b+4])
        if min(before, after) < 22 or not valid[a-4:b+4].all():
            continue
        edges = np.array([a, b])
        target = np.float32([before, after]) * 0.5
        left, right = rise[edges - 1], rise[edges]
        fraction = np.divide(target - left, right - left, out=np.full(2, 0.5, np.float32), where=abs(right - left) > 1)
        runs.append(distances[edges - 1] + np.clip(fraction, 0, 1) * 0.5)
    return np.float32(runs).reshape(-1, 2)


def projected_runs(gray, line, projected):
    """Read a whole visible seam section, including ticks missed by the prediction."""
    point, tangent = line
    limits = (projected - point) @ tangent
    clipped = clip_line(gray.shape, point + (min(limits) - 8) * tangent, point + (max(limits) + 8) * tangent)
    if clipped is None:
        return np.empty((0, 2), np.float32)
    start, end = (np.float32(clipped) - point) @ tangent
    return tick_runs(gray, point, tangent, normal(tangent), start, end)


def ray_endpoint(gray, origin, direction):
    reach = 2 * max(gray.shape)
    segment = clip_line(gray.shape, origin, origin + reach * direction)
    return origin if segment is None else segment[1]


def match_runs(expected, runs):
    """Match the ordered junction pairs closest to the current prediction."""
    if not len(runs):
        return np.empty(0, int), np.empty((0, 2), np.float32)
    error = np.max(abs(expected[:, None] - runs), axis=2)
    run = error.argmin(axis=1)
    indexes = np.arange(len(expected))
    nearest_tick = error.argmin(axis=0)
    width = np.diff(expected, axis=1)[:, 0]
    keep = (nearest_tick[run] == indexes) & (error[indexes, run] <= np.clip(width * 0.58, 2.0, 5.0))
    return indexes[keep], runs[run[keep]]
