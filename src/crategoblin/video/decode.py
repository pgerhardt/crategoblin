"""Decode phone video with ffmpeg: upright, tone-mapped to SDR, as RGB arrays.

iPhone clips are often HEVC HDR (HLG, 10-bit) stored with a rotation flag.
ffmpeg applies the rotation itself; HDR needs an explicit tone map or colors
(and therefore hashes and OCR contrast) come out washed.
"""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC
from pathlib import Path

import numpy as np

HDR_TRANSFERS = {"arib-std-b67", "smpte2084"}
TONEMAP = (
    "zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,"
    "tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv"
)


PROBE_ENTRIES = (
    "stream=width,height,r_frame_rate,color_transfer:stream_side_data=rotation:format=duration"
)


@dataclass(frozen=True)
class VideoInfo:
    width: int  # upright, after rotation
    height: int
    duration: float
    fps: float
    hdr: bool


def probe(path: Path) -> VideoInfo:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", PROBE_ENTRIES,
         "-of", "json", str(path)],
        check=True, capture_output=True, text=True,
    ).stdout
    data = json.loads(out)
    s = data["streams"][0]
    rotation = 0
    for sd in s.get("side_data_list", []):
        rotation = int(sd.get("rotation", rotation))
    w, h = int(s["width"]), int(s["height"])
    if abs(rotation) % 180 == 90:
        w, h = h, w
    num, den = s["r_frame_rate"].split("/")
    return VideoInfo(
        width=w, height=h, duration=float(data["format"]["duration"]),
        fps=float(num) / float(den), hdr=s.get("color_transfer") in HDR_TRANSFERS,
    )


def scaled_size(info: VideoInfo, width: int | None) -> tuple[int, int]:
    if not width or width >= info.width:
        return info.width, info.height
    h = round(info.height * width / info.width / 2) * 2
    return width, h


def _filters(info: VideoInfo, fps: float | None, size: tuple[int, int],
             scale_first: bool = False) -> str:
    parts = []
    if fps:
        parts.append(f"fps={fps}")
    if scale_first and info.hdr:
        # tone map the small frame, not the 4K one (float32 per pixel: ~20 CPU-seconds for
        # a second of 4K HDR); colours differ slightly, fine for ranking frames
        parts.append(f"scale={size[0]}:{size[1]}")
        parts.append(TONEMAP)
        parts.append("format=rgb24")
        return ",".join(parts)
    if info.hdr:
        parts.append(TONEMAP)
    parts.append(f"scale={size[0]}:{size[1]}")
    parts.append("format=rgb24")
    return ",".join(parts)


def frames(
    path: Path, fps: float | None = None, width: int | None = None,
    start: float = 0.0, duration: float | None = None, max_frames: int | None = None,
    scale_first: bool = False,
) -> Iterator[tuple[float, np.ndarray]]:
    """Yield (seconds, HxWx3 uint8 RGB) frames."""
    info = probe(path)
    size = scaled_size(info, width)
    from crategoblin.video import limit

    cmd = ["ffmpeg", "-v", "error", *limit.threads_args(), *limit.hwaccel_args()]
    if start:
        cmd += ["-ss", f"{start}"]
    cmd += ["-i", str(path)]
    if duration:
        cmd += ["-t", f"{duration}"]
    if max_frames:
        cmd += ["-frames:v", str(max_frames)]
    cmd += ["-vf", _filters(info, fps, size, scale_first), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    step = 1.0 / (fps or info.fps)
    nbytes = size[0] * size[1] * 3
    with limit.slot():  # at most [video] max_ffmpeg decoders on the box
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE)
        try:
            i = 0
            while True:
                buf = proc.stdout.read(nbytes)
                if len(buf) < nbytes:
                    break
                yield start + i * step, np.frombuffer(buf, np.uint8).reshape(size[1], size[0], 3)
                i += 1
        finally:
            proc.stdout.close()
            if proc.poll() is None:
                proc.terminate()  # stopped early (one frame wanted): no need to finish
            proc.wait()


def frame_at(path: Path, t: float, width: int | None = None) -> np.ndarray:
    """One frame at time t, full resolution unless width is given."""
    import contextlib

    with contextlib.closing(frames(path, width=width, start=max(t, 0.0), max_frames=1)) as it:
        for _, img in it:
            return img  # closing() ends the decoder and frees its slot now
    raise ValueError(f"no frame at {t}s in {path}")


def recorded(path: Path) -> tuple[float | None, float | None]:
    """When the video was filmed and how long it is, from its metadata.

    The time is the clock on the wall where it was filmed (the phone's own creation date
    carries its UTC offset), returned as seconds since the epoch as if that wall time
    were UTC: read it back with datetime.fromtimestamp(t, timezone.utc). Videos with only
    the container's UTC time fall back to this machine's local time.
    """
    from datetime import datetime

    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration:format_tags",
             "-of", "json", str(path)], check=True, capture_output=True, text=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return None, None
    fmt = json.loads(out).get("format", {})
    tags = fmt.get("tags", {})
    when = None
    for key in ("com.apple.quicktime.creationdate", "creation_time"):
        if not tags.get(key):
            continue
        try:
            d = datetime.fromisoformat(tags[key])
        except ValueError:
            continue
        if key == "creation_time" and d.tzinfo:
            d = d.astimezone()  # UTC in the file; this machine's zone is the best guess
        when = d.replace(tzinfo=UTC).timestamp()
        break
    try:
        seconds = float(fmt["duration"])
    except (KeyError, ValueError):
        seconds = None
    return when, seconds


ISO6709 = re.compile(r"^([+-]\d+(?:\.\d+)?)([+-]\d+(?:\.\d+)?)")


def located(path: Path) -> tuple[float, float] | None:
    """Where the video was filmed (latitude, longitude), when the phone kept it."""
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format_tags", "-of", "json",
             str(path)], check=True, capture_output=True, text=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return None
    tags = json.loads(out).get("format", {}).get("tags", {})
    for key in ("com.apple.quicktime.location.ISO6709", "location"):
        m = ISO6709.match(tags.get(key) or "")
        if m:
            return float(m.group(1)), float(m.group(2))
    return None
