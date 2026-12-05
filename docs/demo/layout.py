"""The screen is a unit rectangle measured at the black-to-white seam."""

import cv2
import numpy as np

CORNERS = np.float32([[0, 0], [1, 0], [1, 1], [0, 1]])


class Layout:
    def __init__(self, width, height):
        band = 0.04 * min(width, height)
        self.points = list(CORNERS)
        self.tick_ids = []
        self.tick_positions = []
        for side in range(4):
            length = (width, height)[side % 2] - 2 * band
            tile = 5.5 * band / length
            count = int(1 / tile)
            centers = np.linspace(tile / 2, 1 - tile / 2, count) if count > 1 else np.array([0.5])
            positions = np.float32(centers[:, None] + np.array([-0.5, 0.5]) * band / length)
            start, end = CORNERS[side], CORNERS[(side + 1) % 4]
            self.tick_ids.append(np.arange(len(self.points), len(self.points) + positions.size).reshape(-1, 2))
            self.tick_positions.append(positions)
            self.points.extend(start + positions.reshape(-1, 1) * (end - start))
        self.points = np.float32(self.points)

    def marker_groups(self, ids):
        # Two ends of a tick count as one feature when comparing candidates.
        return np.unique(np.where(ids < 4, ids, 4 + (ids - 4) // 2)).size


def project(transform, points):
    return cv2.perspectiveTransform(np.float32(points).reshape(1, -1, 2), transform)[0]


def length(vector):
    return float(np.linalg.norm(vector))


def normal(direction):
    return np.float32([-direction[1], direction[0]])


def intersection(first, second):
    a, direction = first
    b, other_direction = second
    perpendicular = normal(other_direction)
    scale = direction @ perpendicular
    if abs(scale) < 0.25:
        return None
    return a + ((b - a) @ perpendicular) / scale * direction


def visible(points, shape, margin=0):
    return ((points >= margin) & (points < np.array(shape[::-1]) - margin)).all(axis=-1)


def project_grid(layout, transform, observed_ids, scale):
    """Project opposite tick centers using the same transform as the cursor."""
    observed = np.isin(np.arange(len(layout.points)), observed_ids)
    lines = []
    for side in (0, 1):
        first = layout.tick_ids[side]
        opposite = layout.tick_ids[side + 2][::-1]
        pairs = np.stack((first, opposite), axis=1)
        centers = layout.points[pairs].mean(axis=2)
        endpoints = ((project(transform, centers) + 0.5) / scale).reshape(-1, 2, 2)
        seen = observed[pairs].any(axis=2)
        for (start, end), (seen_start, seen_end) in zip(endpoints, seen):
            lines.append([start.tolist(), end.tolist(), bool(seen_start), bool(seen_end)])
    return lines
