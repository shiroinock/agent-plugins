"""Mark the regions that changed between two screenshots (or given by hand) with
numbered frames, crop each region enlarged, and print a Markdown fragment for a PR."""

from __future__ import annotations

import argparse
import math
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps, features

# Hot pink with a thin white rim stays visible on light and dark themes alike.
FRAME_COLOR = (255, 0, 140)
MAX_CROP_SIDE = 1600


@dataclass
class Region:
    x: int
    y: int
    w: int
    h: int
    label: str = ""

    @property
    def x2(self) -> int:
        return self.x + self.w

    @property
    def y2(self) -> int:
        return self.y + self.h


class UsageError(Exception):
    pass


def load_rgb(path: Path) -> Image.Image:
    try:
        img = Image.open(path)
        img.load()
        img = ImageOps.exif_transpose(img)
    except (OSError, ValueError, Image.DecompressionBombError) as e:
        raise UsageError(f"画像を読めない: {path} ({e})") from e
    if img.mode in ("I", "F"):
        raise UsageError(f"32 ビットのグレーの画像は未対応: {path}")
    if img.mode.startswith("I;16"):  # 16-bit grey: scale to 8 bits instead of clipping to white
        arr = np.asarray(img).astype(np.float64) / 257.0
        return Image.fromarray(arr.round().astype(np.uint8)).convert("RGB")
    if img.has_transparency_data:
        rgba = img.convert("RGBA")
        bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        return Image.alpha_composite(bg, rgba).convert("RGB")
    return img.convert("RGB")


# ---- difference detection ----------------------------------------------------------


def changed_mask(before: Image.Image, after: Image.Image, threshold: int) -> np.ndarray:
    a = np.asarray(before, dtype=np.int16)
    b = np.asarray(after, dtype=np.int16)
    return np.abs(a - b).max(axis=2) > threshold


def _dilate(mask: np.ndarray, r: int) -> np.ndarray:
    """Grow every changed pixel by r px in each direction (box filter via cumulative sums)."""
    if r <= 0:
        return mask
    out = mask
    for axis in (0, 1):
        pad = [(0, 0), (0, 0)]
        pad[axis] = (r + 1, r)
        c = np.pad(out.astype(np.int32), pad).cumsum(axis=axis)
        n = out.shape[axis]
        out = (np.take(c, range(2 * r + 1, 2 * r + 1 + n), axis=axis) - np.take(c, range(n), axis=axis)) > 0
    return out


def _components(mask: np.ndarray, reach: int) -> list[tuple[int, int, int, int, int]]:
    """Group changed pixels that lie within about `reach` px of each other (the mask is grown by
    reach/4 first, then connected on a coarse grid; the exact distance is settled by the caller), return (x1, y1, x2, y2, pixels)."""
    h, w = mask.shape
    reach = min(reach, max(h, w))
    # grown by reach/4 and joined over cells of reach/4 (8-neighbour): together that stays within reach
    cell = max(reach // 4, 1)
    grown = _dilate(mask, reach // 4)
    gh, gw = -(-h // cell), -(-w // cell)
    padded = np.zeros((gh * cell, gw * cell), dtype=bool)
    padded[:h, :w] = mask
    counts = padded.reshape(gh, cell, gw, cell).sum(axis=(1, 3))
    padded[:h, :w] = grown
    grid = padded.reshape(gh, cell, gw, cell).any(axis=(1, 3))
    seen = np.zeros_like(grid)
    out = []
    for gy, gx in zip(*np.nonzero(grid)):
        if seen[gy, gx]:
            continue
        stack = [(gy, gx)]
        seen[gy, gx] = True
        cells = []
        while stack:
            cy, cx = stack.pop()
            cells.append((cy, cx))
            for ny in range(max(cy - 1, 0), min(cy + 2, gh)):
                for nx in range(max(cx - 1, 0), min(cx + 2, gw)):
                    if grid[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True
                        stack.append((ny, nx))
        ys = [c[0] for c in cells]
        xs = [c[1] for c in cells]
        sub = mask[min(ys) * cell : (max(ys) + 1) * cell, min(xs) * cell : (max(xs) + 1) * cell]
        py, px = np.nonzero(sub)
        own = int(sum(counts[cy, cx] for cy, cx in cells))
        x0, y0 = min(xs) * cell, min(ys) * cell
        out.append((x0 + int(px.min()), y0 + int(py.min()), x0 + int(px.max()) + 1, y0 + int(py.max()) + 1, own))
    return out


def _near(a: list[int], b: list[int], gap: int) -> bool:
    return not (a[2] + gap < b[0] or b[2] + gap < a[0] or a[3] + gap < b[1] or b[3] + gap < a[1])


def detect_regions(before: Image.Image, after: Image.Image, threshold: int, min_pixels: int, merge_gap: int) -> list[Region]:
    mask = changed_mask(before, after, threshold)
    boxes = [[x1, y1, x2, y2, n] for x1, y1, x2, y2, n in _components(mask, merge_gap)]
    changed = True
    while changed and len(boxes) > 1:
        parent = list(range(len(boxes)))

        def find(i: int) -> int:
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        order = sorted(range(len(boxes)), key=lambda k: boxes[k][0])  # sweep by x: stop once nothing can be near
        for a, i in enumerate(order):
            for j in order[a + 1 :]:
                if boxes[j][0] - merge_gap > boxes[i][2]:
                    break
                if _near(boxes[i], boxes[j], merge_gap):
                    parent[find(j)] = find(i)
        groups: dict[int, list[list[int]]] = {}
        for i, b in enumerate(boxes):
            groups.setdefault(find(i), []).append(b)
        changed = len(groups) < len(boxes)
        boxes = [
            [min(b[0] for b in g), min(b[1] for b in g), max(b[2] for b in g), max(b[3] for b in g), sum(b[4] for b in g)]
            for g in groups.values()
        ]
    boxes = [b for b in boxes if b[4] >= min_pixels]  # noise = a whole cluster of near changes under min_pixels in total
    boxes.sort(key=lambda b: (b[1], b[0]))
    return [Region(int(b[0]), int(b[1]), int(b[2] - b[0]), int(b[3] - b[1])) for b in boxes]


# ---- drawing ----------------------------------------------------------------------


def _font(size: int) -> ImageFont.ImageFont:
    return ImageFont.load_default(size=size)


def auto_ui_scale(size: tuple[int, int]) -> float:
    """Marks are sized in "points": 1 point = 1 px on an ordinary screenshot, 2 px on a Retina one.
    Without a resolution hint the scale is guessed from the short side: up to 1200 px is 1x (a 1080p
    screen), beyond that it grows with the image (800 px of short side per point, capped at 4x)."""
    short = min(size)
    return 1.0 if short <= 1200 else min(short / 800.0, 4.0)


def dpi_scale(path: Path) -> float | None:
    """2 for a screenshot saved at about 144 dpi (what macOS writes for Retina), 3 at 216, 4 at 288; None when the
    dpi is unknown or anything else (72 dpi is what ordinary screens write, and says nothing)."""
    try:
        with Image.open(path) as img:
            dpi = img.info.get("dpi")
        if dpi:
            k = round(float(dpi[0]) / 72)
            if 2 <= k <= 4 and abs(float(dpi[0]) - 72 * k) <= 8:  # 144 / 216 / 288, not an arbitrary print dpi such as 300
                return float(k)
    except (OSError, ValueError, TypeError, Image.DecompressionBombError):
        pass
    return None


SS = 4  # supersampling factor for the marks: drawn this much larger, then shrunk with LANCZOS
SS_BIG = 2  # for patches over 4M px, to keep memory in check


def _layers(w: int, h: int, ss: int) -> dict[str, Image.Image]:
    return {k: Image.new("L", (w * ss, h * ss), 0) for k in ("edge", "color", "text")}


def _place_badge(frame, r, size, taken):
    """Centre of a numbered circle of radius r placed outside the frame, clear of other frames/badges."""
    x1, y1, x2, y2 = frame
    gap = r * 0.25
    w, h = size
    candidates = [
        (x1 + r, y1 - r - gap),  # above the top-left corner
        (x1 + r, y2 + r + gap),  # below the bottom-left corner
        (x1 - r - gap, y1 + r),  # left of the top-left corner
        (x2 + r + gap, y1 + r),  # right of the top-right corner
    ]
    inside = [c for c in candidates[:4] if r <= c[0] <= w - r and r <= c[1] <= h - r]

    def clear(c):
        m = r * 0.3  # room for the rims
        return not any(c[0] + r + m > t[0] and c[0] - r - m < t[2] and c[1] + r + m > t[1] and c[1] - r - m < t[3] for t in taken)

    for c in inside:
        if clear(c):
            return c
    if inside:
        return inside[0]
    return (min(max(x1 + r, r), max(w - r, r)), min(max(y1 - r - gap, r), max(h - r, r)))


def draw_frames(
    img: Image.Image,
    regions: list[Region],
    scale: float = 1.0,
    offset: tuple[int, int] = (0, 0),
    numbers: list[int] | None = None,
    ui: float | None = None,
) -> Image.Image:
    """Return a copy of img with each region framed and numbered. Regions are in source
    coordinates; scale/offset map them into img (used for crops); ui is the mark size scale.

    The marks are anti-aliased: each one is drawn SS times larger into masks, shrunk, and pasted."""
    out = img.copy()
    ui = auto_ui_scale(out.size) if ui is None else ui
    stroke, edge = 2.0 * ui, 1.0 * ui  # pink line, thin white rim outside (and inside) it
    gap, corner = 8.0 * ui, 5.0 * ui  # air between the part and the frame, rounded corner
    reach = stroke / 2 + edge + 1
    frames: list[tuple[float, float, float, float]] = []
    boxes = [((r.x - offset[0]) * scale, (r.y - offset[1]) * scale, (r.x2 - offset[0]) * scale, (r.y2 - offset[1]) * scale) for r in regions]
    for i, (bx1, by1, bx2, by2) in enumerate(boxes):
        g = gap  # shrink the air around a part when another region is close (frames only touch if the parts are closer than two line widths)
        for j, o in enumerate(boxes):
            if i != j:
                sep = max(o[0] - bx2, bx1 - o[2], o[1] - by2, by1 - o[3])  # < 0 when they overlap on both axes
                g = min(g, max((sep - 2 * reach) / 2, 0.0))
        x1, y1, x2, y2 = bx1 - g, by1 - g, bx2 + g, by2 + g
        # keep the whole frame (rim included) inside the image so edge-touching regions still show all sides
        x1, y1 = max(x1, reach), max(y1, reach)
        x2, y2 = min(x2, out.width - reach), min(y2, out.height - reach)
        frames.append((x1, y1, max(x2, x1), max(y2, y1)))
    badges: list[tuple[float, float, float, float]] = []
    for idx, (x1, y1, x2, y2) in enumerate(frames):
        n = numbers[idx] if numbers else idx + 1
        r = max(min(10.0 * ui * (1 + 0.35 * (len(str(n)) - 1)), min(out.size) / 2 - 1), 2.0)
        cx, cy = _place_badge((x1, y1, x2, y2), r, out.size, [f for k, f in enumerate(frames) if k != idx] + badges)
        badges.append((cx - r, cy - r, cx + r, cy + r))
        # patch around the frame and the badge, so large images are not supersampled as a whole
        px1 = max(int(min(x1, cx - r) - reach - 2), 0)
        py1 = max(int(min(y1, cy - r) - reach - 2), 0)
        px2 = min(int(max(x2, cx + r) + reach + 3), out.width)
        py2 = min(int(max(y2, cy + r) + reach + 3), out.height)
        if px2 <= px1 or py2 <= py1:
            continue
        ss = SS if (px2 - px1) * (py2 - py1) <= 4_000_000 else SS_BIG
        L = _layers(px2 - px1, py2 - py1, ss)

        def S(v: float, o: int) -> float:
            return (v - o) * ss

        rect = lambda g: [S(x1 - g, px1), S(y1 - g, py1), S(x2 + g, px1), S(y2 + g, py1)]  # noqa: E731
        ds = {k: ImageDraw.Draw(v) for k, v in L.items()}
        e = stroke / 2 + edge
        ds["edge"].rounded_rectangle(rect(e), radius=(corner + e) * ss, outline=255, width=max(1, round((stroke + 2 * edge) * ss)))
        ds["color"].rounded_rectangle(rect(stroke / 2), radius=(corner + stroke / 2) * ss, outline=255, width=max(1, round(stroke * ss)))
        circle = lambda rr: [S(cx - rr, px1), S(cy - rr, py1), S(cx + rr, px1), S(cy + rr, py1)]  # noqa: E731
        ds["edge"].ellipse(circle(r + edge), fill=255)
        ds["color"].ellipse(circle(r), fill=255)
        font = _font(max(6, round(r * min(1.25, 2.6 / len(str(n))) * ss)))
        ds["text"].text((S(cx, px1), S(cy, py1)), str(n), fill=255, font=font, anchor="mm")
        size = (px2 - px1, py2 - py1)
        masks = {k: v.resize(size, Image.LANCZOS) for k, v in L.items()}
        patch = out.crop((px1, py1, px2, py2))
        patch.paste((255, 255, 255), mask=masks["edge"])
        patch.paste(FRAME_COLOR, mask=masks["color"])
        patch.paste((255, 255, 255), mask=masks["text"])
        out.paste(patch, (px1, py1))
    return out


def crop_region(img: Image.Image, reg: Region, number: int, padding: int, zoom: float, ui: float | None = None) -> Image.Image:
    ui = auto_ui_scale(img.size) if ui is None else ui
    for _ in range(4):  # the marks need room for the badge; the room depends on the zoom actually reached
        x1, y1 = max(reg.x - padding, 0), max(reg.y - padding, 0)
        x2, y2 = min(reg.x2 + padding, img.width), min(reg.y2 + padding, img.height)
        scale = min(zoom, MAX_CROP_SIDE / max(x2 - x1, y2 - y1))
        scale = max(scale, 1.0) if max(x2 - x1, y2 - y1) <= MAX_CROP_SIDE else scale
        ui_c = ui * min(scale, 2.0)
        r_c = 10.0 * ui_c * (1 + 0.35 * (len(str(number)) - 1))  # badge radius in the crop
        need = math.ceil((8.0 * ui_c + 2.5 * r_c + 5.0 * ui_c + 2) / scale)  # air + badge above the frame + rims
        if padding >= need:
            break
        padding = need
    crop = img.crop((x1, y1, x2, y2))
    if scale != 1.0:
        crop = crop.resize((max(1, round(crop.width * scale)), max(1, round(crop.height * scale))), Image.LANCZOS)
    return draw_frames(crop, [reg], scale=scale, offset=(x1, y1), numbers=[number], ui=ui_c)


# ---- CLI --------------------------------------------------------------------------

CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"


def circled(n: int) -> str:
    return CIRCLED[n - 1] if 1 <= n <= len(CIRCLED) else f"({n})"


def parse_box(text: str) -> Region:
    spec, _, label = text.partition(":")
    try:
        x, y, w, h = (int(float(p)) for p in spec.split(","))
    except (ValueError, OverflowError) as e:
        raise UsageError(f"--box は x,y,w,h:\"説明\" の形で渡す: {text!r}") from e
    if w <= 0 or h <= 0 or x < 0 or y < 0:
        raise UsageError(f"--box の位置と大きさが不正: {text!r}")
    return Region(x, y, w, h, " ".join(label.split()))


def parse_label(text: str) -> tuple[int, str]:
    num, sep, label = text.partition(":")
    try:
        n = int(num.strip())
    except ValueError:
        n = 0
    if not sep or n < 1:
        raise UsageError(f"--label は 番号:\"説明\" の形で渡す: {text!r}")
    return n, label.strip()


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="shot-annotate",
        description="before/after の画像の差分(または手で渡した位置)に枠と番号を付け、PR の本文に貼る Markdown の断片を出す。",
    )
    p.add_argument("--after", required=True, type=Path, help="after の画像(印を付ける本体)")
    p.add_argument("--before", type=Path, help="before の画像。--after と同じ大きさ。差分の検出に使う")
    p.add_argument("--box", action="append", default=[], metavar='x,y,w,h:"説明"', help="位置を手で渡す(何度でも)。渡すと差分の検出はしない")
    p.add_argument("--label", action="append", default=[], metavar='N:"説明"', help="N 番の枠の説明(何度でも)。--box の説明より優先")
    p.add_argument("--threshold", type=int, default=24, help="色の差(RGB の各チャンネルの最大)がこれを超えた画素を変わったとみなす(既定 24)")
    p.add_argument("--min-pixels", type=int, default=16, help="変わった画素がこれ未満の範囲はノイズとして捨てる(既定 16)")
    p.add_argument("--merge-gap", type=int, default=12, help="この px 以内に近い範囲を 1 つにまとめる(既定 12)")
    p.add_argument("--padding", type=int, default=24, help="拡大の切り抜きで枠のまわりに足す px(既定 24)")
    p.add_argument("--zoom", type=float, default=3.0, help="拡大の倍率(1 以上。既定 3。長辺が 1600px を超えない範囲)")
    p.add_argument("--scale", type=float, help="印の大きさの倍率(1 = ふつうの画面、2 = Retina)。既定は画像の短辺から決める")
    p.add_argument("--no-crops", action="store_true", help="拡大の切り抜きを出さない")
    p.add_argument("--annotate-before", action="store_true", help="before にも同じ枠を付けた画像(と切り抜き)を出す")
    p.add_argument("--out-dir", type=Path, help="出力先(既定は --after の隣)")
    p.add_argument("--prefix", help="出力ファイルの名前の頭(既定は --after のファイル名)")
    return p


def _output_name(out_dir: Path, prefix: str):
    exact = {f"{prefix}-annotated.png", f"{prefix}-annotated-before.png", f"{prefix}-annotations.md"}
    crop = re.compile(rf"{re.escape(prefix)}-crop-(before-)?\d+\.png")
    return lambda f: f.parent == out_dir and (f.name in exact or crop.fullmatch(f.name) is not None)


def check_outputs(out_dir: Path, prefix: str, inputs: set[Path], n_regions: int) -> None:
    is_output = _output_name(out_dir, prefix)
    names = [f"{prefix}-annotated.png", f"{prefix}-annotated-before.png", f"{prefix}-annotations.md"]
    names += [f"{prefix}-crop-{k}.png" for k in range(1, n_regions + 1)] + [f"{prefix}-crop-before-{k}.png" for k in range(1, n_regions + 1)]
    for name in names:  # a file that will be written must not be an input under another spelling of the name
        if any((out_dir / name).exists() and os.path.samefile(out_dir / name, i) for i in inputs if i.exists()):
            raise UsageError(f"入力の画像が出力 {name} と同じファイルになる。--prefix か --out-dir を変える")
    if out_dir.is_dir():
        candidates = [f for f in out_dir.iterdir() if f.is_file() and is_output(f)]
        # compare by file identity: case-insensitive file systems and symlinks must not hide an input
        if any(os.path.samefile(f, i) for f in candidates for i in inputs if i.exists()) or any(is_output(i) for i in inputs):
            raise UsageError("入力の画像が出力と同じ名前になる。--prefix か --out-dir を変える")


def previous_outputs(out_dir: Path, prefix: str) -> set[Path]:
    """Images listed in the previous run's annotations.md (only what this tool wrote, never a glob)."""
    md = out_dir / f"{prefix}-annotations.md"
    found: set[Path] = set()
    is_output = _output_name(out_dir, prefix)
    if md.is_file():
        for line in md.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("(画像:") and line.endswith(")"):
                marker = f" {out_dir}{os.sep}"  # the path may contain spaces, so cut at the out dir, not at the last space
                at = line.rfind(marker)
                if at < 0:
                    continue
                path = Path(line[at + 1 : -1])
                if path.parent == out_dir and path.is_file() and is_output(path):
                    found.add(path)
    return found


def run(args: argparse.Namespace) -> int:
    if args.prefix is not None and (not args.prefix or Path(args.prefix).name != args.prefix):
        raise UsageError("--prefix にはディレクトリの区切りを含めない(出力先は --out-dir で渡す)")
    if not math.isfinite(args.zoom) or args.zoom < 1 or (args.scale is not None and not (math.isfinite(args.scale) and 0.25 <= args.scale <= 8)) or min(args.padding, args.merge_gap, args.threshold, args.min_pixels) < 0:
        raise UsageError("--zoom は 1 以上、--scale は 0.25〜8 にし、--padding・--merge-gap・--threshold・--min-pixels は 0 以上にする")
    if args.annotate_before and not args.before:
        raise UsageError("--annotate-before には --before が要る")
    if not features.check("freetype2"):
        raise UsageError("Pillow に FreeType が無く、番号の字を描けない")
    after = load_rgb(args.after)
    ui = args.scale or dpi_scale(args.after)  # --scale wins, then the dpi the screenshot was saved with, then a guess
    before = load_rgb(args.before) if args.before and (not args.box or args.annotate_before) else None
    if before is not None and before.size != after.size and (not args.box or args.annotate_before):
        raise UsageError(f"before と after の大きさが違う: {before.size} と {after.size}。同じ大きさで撮り直す(--box だけで位置を渡すなら --before を外す)")
    if args.box:
        if args.before and not args.annotate_before:
            print("shot-annotate: --box だけのときは --before を使わない(--annotate-before を付けると before にも枠を付ける)", file=sys.stderr)
        regions = [parse_box(b) for b in args.box]
        for r in regions:
            if r.x >= after.width or r.y >= after.height:
                raise UsageError(f"--box が画像({after.width}x{after.height})の外: {r.x},{r.y},{r.w},{r.h}")
            r.w, r.h = min(r.w, after.width - r.x), min(r.h, after.height - r.y)
    elif before is not None:
        regions = detect_regions(before, after, args.threshold, args.min_pixels, args.merge_gap)
    else:
        raise UsageError("--before か --box のどちらかが要る")
    labels = [parse_label(t) for t in args.label]
    out_dir = (args.out_dir or args.after.absolute().parent).resolve()
    prefix = args.prefix or args.after.stem
    for n, _ in labels:
        if regions and n > len(regions):
            raise UsageError(f"--label {n} に当たる枠が無い(枠は {len(regions)} 個)")
    inputs = {args.after.resolve()} | ({args.before.resolve()} if args.before else set())
    check_outputs(out_dir, prefix, inputs, len(regions))

    if not regions:
        print("差分なし: 印を付ける範囲が無かった(しきい値は --threshold と --min-pixels)", file=sys.stderr)
        return 0
    for n, label in labels:
        if label.strip():  # an empty --label keeps the --box description
            regions[n - 1].label = " ".join(label.split())
    out_dir.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    written: set[str] = set()
    stale = previous_outputs(out_dir, prefix)

    def save(img: Image.Image, name: str) -> Path:
        path = out_dir / name
        img.save(path)
        written.add(name)
        return path

    path = save(draw_frames(after, regions, ui=ui), f"{prefix}-annotated.png")
    lines.append(f"(画像:after・変わった範囲に枠と番号 {path})")
    if args.annotate_before and before is not None:
        path = save(draw_frames(before, regions, ui=ui), f"{prefix}-annotated-before.png")
        lines.append(f"(画像:before・after と同じ位置に枠と番号 {path})")
    if not args.no_crops:
        for i, reg in enumerate(regions, 1):
            what = f"{circled(i)} {reg.label}".rstrip()
            path = save(crop_region(after, reg, i, args.padding, args.zoom, ui), f"{prefix}-crop-{i}.png")
            lines.append(f"(画像:after・{what} のまわりを拡大 {path})")
            if args.annotate_before and before is not None:
                path = save(crop_region(before, reg, i, args.padding, args.zoom, ui), f"{prefix}-crop-before-{i}.png")
                lines.append(f"(画像:before・{what} のまわりを拡大 {path})")
    lines.append("")
    lines += [f"- {circled(i)} {r.label or '変わった範囲'}(x={r.x}, y={r.y}, {r.w}x{r.h})" for i, r in enumerate(regions, 1)]
    md = "\n".join(lines) + "\n"
    (out_dir / f"{prefix}-annotations.md").write_text(md, encoding="utf-8")
    written.add(f"{prefix}-annotations.md")
    for f in stale:  # images the previous run listed and this run did not write again
        if f.name not in written and not any(f.samefile(i) for i in inputs if i.exists()):
            f.unlink()
    sys.stdout.write(md)
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "publish":
        from . import publish

        return publish.main(argv[1:])
    args = build_parser().parse_args(argv)
    try:
        return run(args)
    except (UsageError, OSError, MemoryError) as e:
        print(f"shot-annotate: {e}", file=sys.stderr)
        return 2
