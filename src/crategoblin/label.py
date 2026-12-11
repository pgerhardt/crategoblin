"""Contact sheets for building an answer key by eye."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

from crategoblin.video import decode


def contact_sheets(
    video: Path, out_dir: Path, fps: float = 2.0, cols: int = 5, rows: int = 4,
    thumb_width: int = 360,
) -> list[Path]:
    """Write numbered sheets of timestamped thumbnails; return their paths."""
    out_dir.mkdir(parents=True, exist_ok=True)
    per = cols * rows
    sheets: list[Path] = []
    batch: list[tuple[float, Image.Image]] = []

    def flush() -> None:
        if not batch:
            return
        w, h = batch[0][1].size
        sheet = Image.new("RGB", (cols * w, rows * h), "black")
        draw = ImageDraw.Draw(sheet)
        for i, (t, im) in enumerate(batch):
            x, y = (i % cols) * w, (i // cols) * h
            sheet.paste(im, (x, y))
            draw.rectangle([x, y, x + 62, y + 16], fill="black")
            draw.text((x + 3, y + 2), f"{t:6.1f}s", fill="yellow")
        p = out_dir / f"sheet_{len(sheets):03d}_{batch[0][0]:05.1f}s.jpg"
        sheet.save(p, quality=80)
        sheets.append(p)
        batch.clear()

    for t, arr in decode.frames(video, fps=fps, width=thumb_width):
        batch.append((t, Image.fromarray(arr)))
        if len(batch) == per:
            flush()
    flush()
    return sheets
