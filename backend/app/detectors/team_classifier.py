"""Classify tracks by torso color in CIELAB, using repeatable two-cluster fitting."""

from math import ceil, floor

from .onnx_audio import numpy_module


def extract_jersey_color(frame_rgb, xyxy):
    np = numpy_module()
    x1, y1, x2, y2 = xyxy
    width, height = x2 - x1, y2 - y1
    if width <= 0 or height <= 0:
        return None
    left, right = max(0, floor(x1 + .25 * width)), min(frame_rgb.shape[1], ceil(x1 + .75 * width))
    top, bottom = max(0, floor(y1 + .20 * height)), min(frame_rgb.shape[0], ceil(y1 + .55 * height))
    if left >= right or top >= bottom:
        return None
    rgb = np.median(frame_rgb[top:bottom, left:right].reshape(-1, 3), axis=0) / 255
    rgb = np.where(rgb <= .04045, rgb / 12.92, ((rgb + .055) / 1.055) ** 2.4)
    xyz = np.array([[.4124564, .3575761, .1804375],
                    [.2126729, .7151522, .0721750],
                    [.0193339, .1191920, .9503041]]) @ rgb
    xyz /= [.95047, 1.0, 1.08883]
    x, y, z = np.where(xyz > .008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.array([116 * y - 16, 500 * (x - y), 200 * (y - z)])


def assign_teams_to_tracks(track_color_samples, min_samples=3, min_majority=0.7):
    np = numpy_module()
    if type(min_samples) is not int or min_samples < 1 or not .5 < min_majority <= 1:
        raise ValueError("Invalid team voting thresholds")
    teams = dict.fromkeys(track_color_samples, "unknown")
    colors = np.asarray([sample for track in track_color_samples.values() for sample in track])
    if len(colors) < 2:
        return teams
    rng = np.random.default_rng(0)
    seed = colors[rng.integers(len(colors))]
    first = colors[np.linalg.norm(colors - seed, axis=1).argmax()]
    second = colors[np.linalg.norm(colors - first, axis=1).argmax()]
    centers = np.stack([first, second])
    for _ in range(30):
        votes = np.linalg.norm(colors[:, None] - centers, axis=2).argmin(axis=1)
        if len(set(votes)) < 2:
            return teams
        updated = np.stack([colors[votes == i].mean(axis=0) for i in range(2)])
        if np.allclose(updated, centers):
            break
        centers = updated
    if np.linalg.norm(centers[0] - centers[1]) < 15:
        return teams
    # Stable labels for the two colors within this clip, independent of seed order.
    names = ("team_a", "team_b") if tuple(centers[0]) < tuple(centers[1]) else ("team_b", "team_a")
    offset = 0
    for track_id, samples in track_color_samples.items():
        count = len(samples)
        if count >= min_samples:
            tallies = np.bincount(votes[offset:offset + count], minlength=2)
            if tallies.max() / count >= min_majority:
                teams[track_id] = names[tallies.argmax()]
        offset += count
    return teams
