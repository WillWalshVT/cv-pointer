"""Track a known display using fresh seam measurements and sparse optical flow."""

from time import perf_counter

import cv2
import numpy as np

from alignment import combine, disagrees, fit, measure_border, score
from detail import Detail
from layout import CORNERS, Layout, project, project_grid, visible
from search import search_border

SEARCH_INTERVAL = 0.23
RETRY_INTERVAL = 0.09
SEARCH_BUDGET = 0.014
MAX_FLOW_GAP = 0.13
EMPTY = (np.empty(0, dtype=int), np.empty((0, 2), np.float32))
FLOW = dict(winSize=(17, 17), maxLevel=2,
            criteria=(cv2.TERM_CRITERIA_COUNT | cv2.TERM_CRITERIA_EPS, 14, 0.03))


def track_points(previous, gray, alignment):
    prior = alignment.pixels[:, None, :]
    moved, status, _ = cv2.calcOpticalFlowPyrLK(previous, gray, prior, None, **FLOW)
    if moved is None:
        return EMPTY
    keep = status.ravel().astype(bool) & visible(moved[:, 0], gray.shape, 4)
    if not np.any(keep):
        return EMPTY
    back, status, _ = cv2.calcOpticalFlowPyrLK(gray, previous, moved[keep], None, **FLOW)
    if back is None:
        return EMPTY
    stable = status.ravel().astype(bool) & (np.linalg.norm(back[:, 0] - prior[keep, 0], axis=1) < 1.2)
    return alignment.ids[keep][stable], moved[keep, 0][stable]


class Tracker:
    def __init__(self, layout):
        self.layout = layout
        self.previous = None
        self.alignment = None
        self.last_frame = -np.inf
        self.last_search = -np.inf
        self.search_offset = 0

    def update(self, gray, now, detail=None):
        started = perf_counter()
        candidate = None
        edges, corners_seen = [False] * 4, [False] * 4
        if self.alignment is not None and now - self.last_frame <= MAX_FLOW_GAP:
            flow = track_points(self.previous, gray, self.alignment)
            predicted = fit(self.layout, flow, gray.shape)
            projection = self.alignment.transform if predicted is None else predicted.transform
            measured, edges, corners_seen = measure_border(gray, self.layout, projection, detail)
            candidate = fit(self.layout, combine(flow, measured), gray.shape)
            # Flow must agree with fresh border evidence to keep publishing.
            if candidate is not None and self.layout.marker_groups(np.intersect1d(candidate.ids, measured[0])) < 2:
                candidate = None

        anchors = []
        interval = RETRY_INTERVAL if candidate is None else SEARCH_INTERVAL
        if now - self.last_search >= interval:
            self.last_search = now
            anchors, self.search_offset = search_border(gray, self.layout, started + SEARCH_BUDGET,
                                                        self.search_offset)
            if anchors:
                candidate, edges, corners_seen = self.reanchor(gray, candidate, edges, corners_seen, anchors, detail)

        if candidate is not None:
            self.alignment = candidate
            self.previous, self.last_frame = gray, now
        elif now - self.last_frame > MAX_FLOW_GAP or (
                anchors and self.alignment is not None
                and any(disagrees(self.alignment, anchor, self.layout) for anchor in anchors)):
            self.alignment = None
            self.previous = None
        return candidate, edges, corners_seen

    def reanchor(self, gray, tracked, edges, corners_seen, anchors, detail):
        choices = []
        if tracked is not None and not any(disagrees(tracked, anchor, self.layout) for anchor in anchors):
            choices.append((tracked, edges, corners_seen))
        for anchor in anchors:
            candidate = fit(self.layout, anchor, gray.shape)
            if candidate is None:
                continue
            direct, measured_edges, measured_corners = measure_border(gray, self.layout, candidate.transform, detail)
            updated = fit(self.layout, combine(anchor, direct), gray.shape)
            if updated is None:
                continue
            if not any(disagrees(updated, other, self.layout) for other in anchors):
                choices.append((updated, measured_edges, measured_corners))
        if not choices:
            return None, [False] * 4, [False] * 4
        choices.sort(key=lambda choice: score(choice[0], self.layout), reverse=True)
        best = choices[0][0]
        for alternative, _, _ in choices[1:]:
            if score(best, self.layout) - score(alternative, self.layout) > 1.25:
                break
            difference = project(best.transform, CORNERS) - project(alternative.transform, CORNERS)
            if np.median(np.linalg.norm(difference, axis=1)) > 0.14 * max(gray.shape):
                return None, [False] * 4, [False] * 4
        return choices[0]


tracker = None
camera_format = None


def as_python(value):
    return value.to_py() if hasattr(value, "to_py") else value


def process_frame(rgba, width, height, milliseconds, size=None, detail_pixels=None, columns=0,
                  rows=0, density=0, locations=None):
    global tracker, camera_format
    if size is None:
        return None, [], 0, [], [], []
    format_key = (width, height, *as_python(size))
    if format_key != camera_format:
        tracker = Tracker(Layout(*format_key[2:]))
        camera_format = format_key
    pixels = np.frombuffer(as_python(rgba), np.uint8).reshape(height, width, 4)
    gray = cv2.cvtColor(pixels, cv2.COLOR_RGBA2GRAY)
    detail = None if detail_pixels is None else Detail(as_python(detail_pixels), columns, rows, density,
                                                       as_python(locations), gray.shape)
    result, edges, measured_corners = tracker.update(gray, milliseconds / 1000, detail)
    if result is None:
        return None, [], sum(edges), [], [], []
    scale = np.float32([width, height])
    corners = (project(result.transform, CORNERS) + 0.5) / scale
    aim = project(np.linalg.inv(result.transform), [(scale - 1) / 2])[0]
    aim = aim.tolist() if np.all((0 <= aim) & (aim <= 1)) else None
    features = np.column_stack((tracker.layout.points[result.ids], (result.pixels + 0.5) / scale))
    measured_corners = [seen and i in result.ids for i, seen in enumerate(measured_corners)]
    grid = project_grid(tracker.layout, result.transform, result.ids, scale)
    return aim, corners.tolist(), sum(edges), features.tolist(), measured_corners, grid
