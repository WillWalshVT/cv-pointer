"""Find a fresh lock from seams and ordered tick sequences anywhere in the image."""

from itertools import combinations
from time import perf_counter

import cv2
import numpy as np

from border import measure_seam, ray_endpoint, sample, tick_runs
from layout import intersection, length, normal, visible

PROPOSALS_PER_AXIS = 12
CORNERS_TO_REFINE = 16


def candidate_lines(gray):
    threshold, _ = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    mask = cv2.inRange(gray, int(np.clip(threshold + 40, 140, 215)), 255)
    horizontal, vertical = [], []
    image_center = np.float32([(gray.shape[1] - 1) / 2, (gray.shape[0] - 1) / 2])
    for image in (mask, gray):
        lines = cv2.HoughLines(cv2.Canny(image, 45, 110), 1, np.pi / 180, 23)
        if lines is None:
            continue
        counts = [0, 0]
        for rho, theta in lines[:100, 0]:
            axis_normal = np.float32([np.cos(theta), np.sin(theta)])
            tangent = normal(axis_normal)
            axis = int(abs(tangent[1]) > abs(tangent[0]))
            if abs(tangent[1 - axis]) > 0.64 or counts[axis] >= PROPOSALS_PER_AXIS // 2:
                continue
            if tangent[axis] < 0:
                tangent = -tangent
            point = (rho - axis_normal @ image_center) * axis_normal + image_center
            group = vertical if axis else horizontal
            if any(abs(tangent @ old_tangent) > 0.999 and
                   abs((point - old_point) @ normal(tangent)) < 3
                   for old_point, old_tangent in group):
                continue
            group.append((point, tangent))
            counts[axis] += 1
    return horizontal, vertical


def corner_seeds(gray):
    horizontal, vertical = candidate_lines(gray)
    seeds = []
    for h in horizontal:
        for v in vertical:
            corner = intersection(h, v)
            if corner is None or not visible(corner, gray.shape, 5):
                continue
            for identity, (a, b) in enumerate(((1, 1), (-1, 1), (-1, -1), (1, -1))):
                seeds.append((identity, corner, h[1] * a, v[1] * b))
    if not seeds:
        return []
    origins, h, v = (np.float32(values) for values in list(zip(*seeds))[1:])

    def contrast(tangent, inside):
        inward = np.column_stack((-tangent[:, 1], tangent[:, 0]))
        inward *= np.sign((inward * inside).sum(axis=1))[:, None]
        points = origins[:, None] + np.float32([5, 10, 15, 22, 29])[None, :, None] * tangent[:, None]
        probes = points[:, :, None] + np.arange(-7, 6, 2, dtype=np.float32)[None, None, :, None] * inward[:, None, None]
        pixels = sample(gray, probes)
        return np.median((pixels[:, :, 2:] - pixels[:, :, :-2]).max(axis=2), axis=1)

    score = np.minimum(contrast(h, v), contrast(v, h))
    return [seeds[i] for i in np.argsort(-score)[:CORNERS_TO_REFINE] if score[i] >= 23]


def trace_corner(gray, origin, horizontal, vertical):
    lines = []
    for direction, other in ((horizontal, vertical), (vertical, horizontal)):
        inward = normal(direction)
        clockwise = inward @ other > 0
        if not clockwise:
            inward = -inward
        start = origin + 3 * direction
        stop = ray_endpoint(gray, start, direction)
        stop = start + direction * min(115, length(stop - start))
        line = measure_seam(gray, start, stop) if clockwise else measure_seam(gray, stop, start)
        if line is None:
            return None
        lines.append((line, clockwise))
    corner = intersection(lines[0][0], lines[1][0])
    if corner is None or length(corner - origin) > 10 or not visible(corner, gray.shape, 3):
        return None

    readings = []
    for line, clockwise in lines:
        point, tangent = line
        direction = tangent if clockwise else -tangent
        end = ray_endpoint(gray, corner, direction)
        runs = tick_runs(gray, corner, direction, normal(tangent), 0, length(end - corner))
        readings.append((direction, runs))
    return corner, readings


def ordered_ticks(expected, observed):
    """Read a numbered sequence from a corner, allowing a missed or extra tick."""
    if not len(observed):
        return None
    # Along a straight seam, perspective maps distance t to a*t/(1+b*t).
    # Try the ends of early ticks and pairs of early/late tick centers to
    # estimate that mapping, then score each hypothesis against whole ticks.
    known_centers, seen_centers = expected.mean(axis=1), observed.mean(axis=1)
    known_pairs = [(i, j) for i in range(min(2, len(expected))) for j in range(i + 1, len(expected))]
    seen_pairs = [(i, j) for i in range(min(2, len(observed))) for j in range(i + 1, len(observed))]
    hypotheses = [(expected[i], observed[j]) for i in range(min(2, len(expected)))
                  for j in range(min(2, len(observed)))]
    hypotheses.extend((known_centers[list(i)], seen_centers[list(j)]) for i in known_pairs for j in seen_pairs)
    t, y = (np.float32(values) for values in zip(*hypotheses))
    difference = y[:, 1] - y[:, 0]
    b = (y[:, 0] / t[:, 0] - y[:, 1] / t[:, 1]) / np.maximum(difference, 0.01)
    a = y[:, 0] / t[:, 0] + b * y[:, 0]
    keep = (a > 0) & (b > -0.78) & (b < 1.8)
    if not np.any(keep):
        return None
    predicted = a[keep, None, None] * expected / (1 + b[keep, None, None] * expected)
    errors = np.max(abs(predicted[:, :, None] - observed), axis=-1)
    matches = errors.argmin(axis=2)
    error = errors.min(axis=2)
    threshold = np.minimum(3.0, 1.15 + np.diff(predicted, axis=2)[:, :, 0] * 0.22)
    inliers = error < threshold
    score = np.sum(inliers * (1 - error * 0.12), axis=1)
    # When only one run is usable, it must look like the first physical tick.
    one = inliers.sum(axis=1) == 1
    score[one & (~inliers[:, 0] | (matches[:, 0] != 0))] = 0
    if len(observed) > 1:
        score[one] = 0
    i = np.argmax(score)
    if score[i] <= 0:
        return None
    known = np.flatnonzero(inliers[i])
    seen = matches[i, known]
    monotonic = np.r_[True, np.diff(seen) > 0]
    return known[monotonic], observed[seen[monotonic]]


def identify_corner(gray, layout, identity, origin, horizontal, vertical):
    traced = trace_corner(gray, origin, horizontal, vertical)
    if traced is None:
        return None
    corner, readings = traced
    ids, pixels = [identity], [corner]
    for axis, (direction, runs) in enumerate(readings):
        side = identity if identity % 2 == axis else (identity - 1) % 4
        expected = layout.tick_positions[side]
        tick_ids = layout.tick_ids[side]
        if side != identity:
            expected, tick_ids = 1 - expected[::-1, ::-1], tick_ids[::-1, ::-1]
        matching = ordered_ticks(expected, runs)
        if matching is None:
            return None
        known, distances = matching
        ids.extend(tick_ids[known].ravel())
        pixels.extend(corner + distances.reshape(-1, 1) * direction)
    return np.array(ids), np.float32(pixels)


def merge_anchors(first, second):
    """Combine independently identified neighboring corners on their shared seam."""
    first_ids, first_pixels = first
    second_ids, second_pixels = second
    a, b = first_ids[0], second_ids[0]
    if (a - b) % 2 == 0:
        return None
    axis = second_pixels[0] - first_pixels[0]
    span = length(axis)
    if span < 24:
        return None
    # Observations on the shared side must lie near the line joining the corners.
    shared_side = a if (a + 1) % 4 == b else b
    return shared_side, normal(axis / span), first_pixels[0]


def search_border(gray, layout, deadline, offset):
    seeds = corner_seeds(gray)
    if seeds:
        offset %= len(seeds)
    anchors = []
    examined = 0
    for identity, corner, h, v in seeds[offset:] + seeds[:offset]:
        # Once the budget is used, the next independent search resumes at
        # a different rank with observations from its own current frame.
        if examined >= 5 and perf_counter() > deadline:
            break
        examined += 1
        if any(identity == ids[0] and length(corner - pixels[0]) < 4 for ids, pixels in anchors):
            continue
        match = identify_corner(gray, layout, identity, corner, h, v)
        if match is None:
            continue
        if not any(identity == ids[0] and length(match[1][0] - pixels[0]) < 4 for ids, pixels in anchors):
            anchors.append(match)
    pairs = []
    for first, second in combinations(anchors, 2):
        shared = merge_anchors(first, second)
        if shared is None:
            continue
        side, inward, origin = shared
        ids, pixels = np.concatenate((first[0], second[0])), np.concatenate((first[1], second[1]))
        on_side = np.isin(ids, layout.tick_ids[side])
        if np.count_nonzero(on_side) < 4 or np.max(abs((pixels[on_side] - origin) @ inward)) > 3:
            continue
        common, ai, bi = np.intersect1d(first[0], second[0], return_indices=True)
        if len(common) and np.max(np.linalg.norm(first[1][ai] - second[1][bi], axis=1)) > 4:
            continue
        pairs.append((ids, pixels))
    ranked = sorted(pairs + anchors, key=lambda match: layout.marker_groups(match[0]), reverse=True)
    return ranked[:5], offset + examined if examined < len(seeds) else 0
