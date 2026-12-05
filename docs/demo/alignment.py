"""One robust screen-to-camera alignment for acquisition and tracking."""

from dataclasses import dataclass

import cv2
import numpy as np

from border import match_runs, measure_seam, projected_runs
from layout import CORNERS, intersection, normal, project, visible

PIXEL_ERROR = 2.3
RANSAC_TRIALS = 48


@dataclass
class Alignment:
    transform: np.ndarray
    ids: np.ndarray
    pixels: np.ndarray


def combine(*observations):
    """One image position per marker. Later measurements replace earlier ones."""
    ids = np.concatenate([item[0] for item in observations])
    pixels = np.concatenate([item[1] for item in observations])
    _, last = np.unique(ids[::-1], return_index=True)
    chosen = len(ids) - 1 - last
    return ids[chosen], pixels[chosen]


def fitted_screen(transform, shape):
    # A single flat view cannot cross a vanishing line within the display.
    if transform is None or np.any(CORNERS @ transform[2, :2] + transform[2, 2] <= 0.13):
        return False
    corners = project(transform, CORNERS)
    return (np.isfinite(corners).all() and np.max(abs(corners)) < 8 * max(shape)
            and cv2.isContourConvex(corners) and cv2.contourArea(corners, oriented=True) > 700)


def aim_is_stable(transform, points, shape):
    """Require spread in the image and limit how far the aim extrapolates."""
    hull = cv2.convexHull(points)
    if cv2.contourArea(hull) < 90:
        return False
    height, width = shape
    center = ((width - 1) / 2, (height - 1) / 2)
    inverse = np.linalg.inv(transform)
    aim = project(inverse, [center])[0]
    if not np.all((aim >= 0) & (aim <= 1)):
        # A verified border can still be shown while aiming outside the screen.
        return True
    # One pixel of measurement noise is magnified when the aim is far outside
    # the measured region. Accept moderate extrapolation from a corner.
    distances = cv2.pointPolygonTest(hull, center, True)
    spread = np.sort(np.linalg.svd(points - points.mean(axis=0), compute_uv=False)) / np.sqrt(len(points))
    return distances >= -max(35, 4.0 * spread[0])


def fit(layout, observations, shape):
    ids, image = combine(observations)
    if len(ids) < 4:
        return None
    display = layout.points[ids]
    if cv2.contourArea(cv2.convexHull(display)) < 0.006:
        return None
    transform, inliers = cv2.findHomography(display, image, cv2.RANSAC, PIXEL_ERROR,
                                           maxIters=RANSAC_TRIALS, confidence=0.98)
    if transform is None or not fitted_screen(transform, shape):
        return None
    keep = inliers.ravel().astype(bool)
    if keep.sum() < max(4, len(ids) * 0.52) or cv2.contourArea(cv2.convexHull(display[keep])) < 0.006:
        return None
    # OpenCV refits on its consensus set. Keep only current, agreeing points.
    keep &= np.linalg.norm(project(transform, display) - image, axis=1) <= PIXEL_ERROR
    if keep.sum() < 4 or not aim_is_stable(transform, image[keep], shape):
        return None
    return Alignment(transform, ids[keep], image[keep])


def measure_border(gray, layout, transform, detail=None, radius=7):
    corners = project(transform, CORNERS)
    ids, pixels, observed = [], [], []
    lines = []
    for side in range(4):
        end = (side + 1) % 4
        line = measure_seam(gray, corners[side], corners[end], radius)
        if line is not None and detail is not None:
            line = detail.refine(side, line)
        lines.append(line)
        if line is None:
            observed.append(False)
            continue
        point, tangent = line
        expected = (project(transform, layout.points[layout.tick_ids[side]]) - point) @ tangent
        runs = projected_runs(gray, line, corners[[side, end]])
        tick, matches = match_runs(expected.reshape(-1, 2), runs)
        ids.extend(layout.tick_ids[side][tick].ravel())
        pixels.extend(point + matches.reshape(-1, 1) * tangent)
        observed.append(len(tick) > 0)

    corners_seen = [False] * 4
    for i in range(4):
        if observed[i - 1] and observed[i]:
            corner = intersection(lines[i - 1], lines[i])
            if corner is not None and visible(corner, gray.shape, 4) and np.linalg.norm(corner - corners[i]) < 8:
                ids.append(i)
                pixels.append(corner)
                corners_seen[i] = True
    return (np.array(ids, dtype=int), np.float32(pixels).reshape(-1, 2)), observed, corners_seen


def disagrees(candidate, anchor, layout):
    """An independent corner can disprove a fit if some of its ticks agree first."""
    ids, pixels = combine(anchor)
    errors = np.linalg.norm(project(candidate.transform, layout.points[ids]) - pixels, axis=1)
    supported = layout.marker_groups(ids[errors < 4])
    contradicted = layout.marker_groups(ids[errors > 6])
    return supported >= 2 and contradicted >= 2


def score(alignment, layout):
    image = alignment.pixels
    area = cv2.contourArea(cv2.convexHull(image))
    return layout.marker_groups(alignment.ids) + np.sqrt(area) / 35
