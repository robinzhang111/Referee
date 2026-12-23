"""Two-pass IoU association with constant-velocity predictions."""

from dataclasses import dataclass

from .onnx_audio import numpy_module


@dataclass(frozen=True)
class TrackedBox:
    track_id: int
    xyxy: tuple[float, float, float, float]
    conf: float
    cls_id: int


class ByteTrackLite:
    def __init__(self, high_thresh=0.5, low_thresh=0.15, track_buffer_frames=16,
                 iou_threshold=0.2):
        if not 0 <= low_thresh <= high_thresh <= 1 or not 0 < iou_threshold <= 1:
            raise ValueError("Invalid tracking thresholds")
        if type(track_buffer_frames) is not int or track_buffer_frames < 0:
            raise ValueError("track_buffer_frames must be a nonnegative integer")
        self.high_thresh = high_thresh
        self.low_thresh = low_thresh
        self.buffer = track_buffer_frames
        self.iou_threshold = iou_threshold
        self.frame = 0
        self.next_id = 1
        self.tracks = {}

    def reset(self):
        self.tracks.clear()

    def update(self, detections):
        np = numpy_module()
        self.frame += 1
        self.tracks = {i: track for i, track in self.tracks.items()
                       if self.frame - track[2] <= self.buffer + 1}
        detections = [(np.asarray(box, dtype=float), float(conf), int(cls))
                      for box, conf, cls in detections]
        high = [i for i, (_, conf, _) in enumerate(detections) if conf >= self.high_thresh]
        low = [i for i, (_, conf, _) in enumerate(detections)
               if self.low_thresh <= conf < self.high_thresh]
        unmatched = list(self.tracks)
        matches = {}
        for indices in (high, low):
            if not unmatched or not indices:
                continue
            predicted = np.stack([self.tracks[i][0] + self.tracks[i][1] *
                                  (self.frame - self.tracks[i][2]) for i in unmatched])
            boxes = np.stack([detections[i][0] for i in indices])
            overlap = np.maximum(0, np.minimum(predicted[:, None, 2:], boxes[:, 2:]) -
                                 np.maximum(predicted[:, None, :2], boxes[:, :2])).prod(axis=2)
            union = ((predicted[:, 2:] - predicted[:, :2]).prod(axis=1)[:, None]
                     + (boxes[:, 2:] - boxes[:, :2]).prod(axis=1) - overlap)
            iou = overlap / np.maximum(union, 1e-12)
            iou *= (np.array([self.tracks[i][3] for i in unmatched])[:, None] ==
                    np.array([detections[i][2] for i in indices]))
            while iou.size:
                row, col = np.unravel_index(iou.argmax(), iou.shape)
                if iou[row, col] < self.iou_threshold:
                    break
                matches[indices[col]] = unmatched[row]
                iou[row, :] = iou[:, col] = -1
            unmatched = [i for i in unmatched if i not in matches.values()]
        for index in high:
            if index not in matches:
                matches[index] = self.next_id
                self.next_id += 1
        result = []
        for index, track_id in sorted(matches.items()):
            box, conf, cls = detections[index]
            center = (box[:2] + box[2:]) / 2
            if track_id in self.tracks:
                old, _, last_frame, _ = self.tracks[track_id]
                velocity = (center - (old[:2] + old[2:]) / 2) / (self.frame - last_frame)
            else:
                velocity = np.zeros(2)
            self.tracks[track_id] = (box, np.tile(velocity, 2), self.frame, cls)
            result.append(TrackedBox(track_id, tuple(box.tolist()), conf, cls))
        return result
