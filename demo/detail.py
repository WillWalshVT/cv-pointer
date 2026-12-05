"""Optional native-resolution strips improve the seam crossing across an edge."""

import cv2
import numpy as np

from border import fit_line
from layout import length, normal, visible


class Detail:
    def __init__(self, rgba, columns, rows, density, corners, shape):
        pixels = np.frombuffer(rgba, np.uint8).reshape(4 * rows, columns, 4)
        self.strips = cv2.cvtColor(pixels, cv2.COLOR_RGBA2GRAY).reshape(4, rows, columns)
        self.density = density
        self.corners = np.float32(corners) * np.float32(shape[::-1]) - 0.5
        self.shape = shape

    def refine(self, side, coarse):
        start, end = self.corners[side], self.corners[(side + 1) % 4]
        span = length(end - start)
        if span < 20:
            return coarse
        tangent = (end - start) / span
        inward = normal(tangent)
        rows, columns = self.strips[side].shape
        indexes = np.arange(3, columns - 3, 3)
        points = start + (indexes + 0.5)[:, None] / columns * (end - start)
        profiles = self.strips[side][:, indexes].T.astype(np.float32)
        half = round(self.density)
        gap = 2 * half
        contrasts = profiles[:, gap:] - profiles[:, :-gap]
        offsets = (np.arange(rows) + 0.5 - rows / 2) / self.density
        centers = offsets[half:-half]
        positions = points[:, None] + centers[None, :, None] * inward
        distance = abs((positions - coarse[0]) @ normal(coarse[1]))
        scores = np.where((distance < 2) & visible(positions, self.shape, 3), contrasts, -1)
        column = scores.argmax(axis=1)
        hits = positions[np.arange(len(points)), column]
        good = scores.max(axis=1) > 18
        refined = fit_line(hits[good].astype(np.float32), tangent, span) if good.sum() >= 5 else None
        return coarse if refined is None else refined
