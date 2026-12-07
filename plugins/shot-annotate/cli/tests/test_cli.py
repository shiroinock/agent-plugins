import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from shot_annotate.cli import detect_regions, main


def pinkness(c) -> float:
    """1 for the frame colour, 0 for far from it."""
    d = ((c[0] - 255) ** 2 + c[1] ** 2 + (c[2] - 140) ** 2) ** 0.5
    return max(0.0, 1 - d / 120)


def has_pink(img, box) -> bool:
    return any(pinkness(img.getpixel((x, y))) > 0.7 for x in range(box[0], box[2]) for y in range(box[1], box[3]))


def screen(theme: str, rects=()) -> Image.Image:
    bg, fg = ((250, 250, 250), (30, 30, 30)) if theme == "light" else ((20, 20, 24), (230, 230, 230))
    img = Image.new("RGB", (400, 300), bg)
    d = ImageDraw.Draw(img)
    d.rectangle([20, 20, 380, 40], fill=fg)  # a stable header
    for r in rects:
        d.rectangle(r, fill=(220, 40, 40))
    return img


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)

    def save(self, img, name, **kw):
        p = self.dir / name
        img.save(p, **kw)
        return str(p)

    def run_cli(self, before, after, *extra):
        b = self.save(before, "before.png")
        a = self.save(after, "after.png")
        out = self.dir / "out"
        code = main(["--before", b, "--after", a, "--out-dir", str(out), *extra])
        return code, out


class DetectTest(unittest.TestCase):
    def test_one_region(self):
        regions = detect_regions(screen("light"), screen("light", [(100, 100, 160, 140)]), 24, 16, 12)
        self.assertEqual([(r.x, r.y, r.w, r.h) for r in regions], [(100, 100, 61, 41)])

    def test_multiple_regions_in_reading_order(self):
        after = screen("light", [(300, 200, 330, 230), (50, 100, 90, 130), (60, 250, 80, 270)])
        regions = detect_regions(screen("light"), after, 24, 16, 12)
        self.assertEqual([(r.x, r.y) for r in regions], [(50, 100), (300, 200), (60, 250)])

    def test_near_changes_merge(self):
        after = screen("light", [(100, 100, 120, 120), (126, 100, 146, 120)])
        self.assertEqual(len(detect_regions(screen("light"), after, 24, 16, 12)), 1)
        self.assertEqual(len(detect_regions(screen("light"), after, 24, 16, 2)), 2)

    def test_noise_is_dropped(self):
        after = screen("light")
        after.putpixel((200, 200), (0, 0, 0))
        self.assertEqual(detect_regions(screen("light"), after, 24, 16, 12), [])

    def test_threshold(self):
        before = screen("light")
        after = before.copy()
        ImageDraw.Draw(after).rectangle([100, 100, 160, 140], fill=(240, 240, 240))  # small colour shift (10)
        self.assertEqual(detect_regions(before, after, 24, 16, 12), [])
        self.assertEqual(len(detect_regions(before, after, 5, 16, 12)), 1)

    def test_no_diff(self):
        self.assertEqual(detect_regions(screen("light"), screen("light"), 24, 16, 12), [])


class CliTest(Base):
    def test_outputs_and_markdown(self):
        code, out = self.run_cli(screen("light"), screen("light", [(100, 100, 160, 140), (300, 200, 330, 230)]), "--label", "1:ボタンの色", "--annotate-before")
        self.assertEqual(code, 0)
        names = sorted(p.name for p in out.iterdir())
        self.assertEqual(
            names,
            sorted(["after-annotated.png", "after-crop-1.png", "after-crop-2.png", "after-annotations.md",
                    "after-annotated-before.png", "after-crop-before-1.png", "after-crop-before-2.png"]),
        )
        md = (out / "after-annotations.md").read_text(encoding="utf-8")
        self.assertIn(f"{out.resolve()}/after-annotated.png", md)
        self.assertIn("① ボタンの色", md)
        self.assertIn("② 変わった範囲", md)
        for line in md.splitlines():
            if line.startswith("(画像:"):
                self.assertTrue(line.endswith(")"))
                path = line[:-1].rsplit(" ", 1)[1]
                self.assertTrue(Path(path).is_absolute() and Path(path).exists(), path)
        # the frame is drawn on the annotated image and the original is untouched
        ann = Image.open(out / "after-annotated.png")
        self.assertEqual(ann.size, (400, 300))
        self.assertTrue(has_pink(ann, (88, 115, 96, 125)))  # the frame stands 8px away from the part (which starts at x=100)

    def test_no_diff_writes_nothing(self):
        code, out = self.run_cli(screen("light"), screen("light"))
        self.assertEqual(code, 0)
        self.assertFalse(out.exists())

    def test_frame_visible_on_light_and_dark(self):
        def lum(c):
            return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]

        for theme in ("light", "dark"):
            with self.subTest(theme=theme):
                code, out = self.run_cli(screen(theme), screen(theme, [(100, 100, 160, 140)]), "--no-crops")
                self.assertEqual(code, 0)
                ann = Image.open(out / "after-annotated.png").convert("RGB")
                base = screen(theme, [(100, 100, 160, 140)])
                # just outside the frame the halo (white + black strokes) differs strongly from the background
                bg = lum(base.getpixel((92, 120)))
                ring = [lum(ann.getpixel((x, 120))) for x in range(88, 97)]
                self.assertGreater(max(abs(v - bg) for v in ring), 100)

    def test_manual_boxes_without_before(self):
        a = self.save(screen("dark"), "after.png")
        out = self.dir / "out"
        code = main(["--after", a, "--out-dir", str(out), "--box", "10,50,100,60:一覧", "--box", "200,100,50,50:詳細", "--prefix", "p"])
        self.assertEqual(code, 0)
        md = (out / "p-annotations.md").read_text(encoding="utf-8")
        self.assertIn("① 一覧", md)
        self.assertIn("② 詳細", md)

    def test_errors(self):
        a = self.save(screen("light"), "a.png")
        small = self.save(Image.new("RGB", (10, 10)), "s.png")
        self.assertEqual(main(["--after", a]), 2)
        self.assertEqual(main(["--after", a, "--before", small]), 2)
        self.assertEqual(main(["--after", a, "--box", "bad"]), 2)
        self.assertEqual(main(["--after", a, "--box", "1,1,5,5", "--label", "3:x", "--out-dir", str(self.dir / "o")]), 2)
        self.assertEqual(main(["--after", str(self.dir / "none.png"), "--box", "1,1,5,5"]), 2)
        self.assertEqual(main(["--after", a, "--box", "inf,0,5,5"]), 2)
        self.assertEqual(main(["--after", a, "--box", "1,1,5,5", "--label", "²:x"]), 2)
        self.assertEqual(main(["--after", a, "--box", "1,1,5,5", "--zoom", "0"]), 2)

    def test_no_diff_with_label_is_ok(self):
        code, _ = self.run_cli(screen("light"), screen("light"), "--label", "1:x")
        self.assertEqual(code, 0)

    def test_edge_region_keeps_frame_and_badge_inside(self):
        before = screen("light")
        after = before.copy()
        ImageDraw.Draw(after).rectangle([0, 0, 399, 10], fill=(0, 0, 0))  # full-width strip on the top edge
        code, out = self.run_cli(before, after, "--no-crops")
        self.assertEqual(code, 0)
        ann = Image.open(out / "after-annotated.png").convert("RGB")
        self.assertTrue(has_pink(ann, (0, 0, 8, 30)), "left side")
        self.assertTrue(has_pink(ann, (392, 0, 400, 30)), "right side")
        self.assertTrue(has_pink(ann, (100, 0, 300, 6)), "top side")
        self.assertTrue(has_pink(ann, (100, 14, 300, 30)), "bottom side")

    def test_marks_are_anti_aliased(self):
        code, out = self.run_cli(screen("light"), screen("light", [(100, 100, 160, 140)]), "--no-crops")
        self.assertEqual(code, 0)
        ann = Image.open(out / "after-annotated.png").convert("RGB")
        # around the top-left rounded corner of the frame: a jagged line would only have the background,
        # the rim and the pink; smooth edges and the curve add many in-between colours
        colours = {ann.getpixel((x, y)) for x in range(88, 108) for y in range(88, 108)}
        self.assertGreater(len(colours), 8)
        # the badge circle and its digit are smooth too
        badge = {ann.getpixel((x, y)) for x in range(90, 116) for y in range(66, 92)}
        self.assertGreater(len(badge), 12)

    def test_marks_keep_their_look_on_retina_screenshots(self):
        one_before = Image.new("RGB", (600, 420), (250, 250, 250))
        one_after = one_before.copy()
        ImageDraw.Draw(one_after).rectangle([200, 150, 300, 250], fill=(220, 40, 40))
        wide = {}
        for k, (bi, ai, y) in (("1x", (one_before, one_after, 200)), ("2x", (one_before.resize((1200, 840), Image.NEAREST), one_after.resize((1200, 840), Image.NEAREST), 400))):
            self.dir.joinpath(k).mkdir(exist_ok=True)
            dpi = (72, 72) if k == "1x" else (144, 144)  # what macOS writes for ordinary and Retina screenshots
            b = self.save(bi, f"{k}/before.png", dpi=dpi)
            a = self.save(ai, f"{k}/after.png", dpi=dpi)
            out = self.dir / f"out{k}"
            self.assertEqual(main(["--before", b, "--after", a, "--out-dir", str(out), "--no-crops"]), 0)
            ann = Image.open(out / "after-annotated.png").convert("RGB")
            wide[k] = sum(pinkness(ann.getpixel((x, y))) for x in range(0, ann.width // 2))  # total pink along a row
        self.assertGreaterEqual(wide["2x"], wide["1x"] * 1.6)
        self.assertLessEqual(wide["2x"], wide["1x"] * 2.6)

    def test_full_hd_screenshot_without_dpi_gets_ordinary_marks(self):
        from shot_annotate.cli import auto_ui_scale

        self.assertEqual(auto_ui_scale((1920, 1080)), 1.0)
        self.assertEqual(auto_ui_scale((2880, 1800)), 2.25)

    def test_retina_crop_badge_stays_outside_the_frame(self):
        from shot_annotate.cli import Region, crop_region

        img = Image.new("RGB", (1680, 1050), (250, 250, 250))
        crop = crop_region(img, Region(600, 400, 200, 60), 1, 24, 3.0, 2.0)
        # the badge sits above the frame: the row of pixels straight above the frame's top-left has pink, the frame's inside corner does not
        self.assertTrue(has_pink(crop, (0, 0, crop.width // 2, crop.height // 3)))
        w, h = crop.size
        pad = 24 * 3
        self.assertGreater(w, 200 * 3 + 2 * 24 * 3 - 1)  # padding grew for the bigger marks, never shrank

    def test_close_regions_do_not_get_crossing_frames(self):
        before = Image.new("RGB", (400, 300), (250, 250, 250))
        after = before.copy()
        d = ImageDraw.Draw(after)
        d.rectangle([40, 140, 100, 180], fill=(0, 0, 0))
        d.rectangle([116, 140, 176, 180], fill=(0, 0, 0))  # 15px apart: two regions at the default merge gap
        code, out = self.run_cli(before, after, "--no-crops", "--scale", "2")
        self.assertEqual(code, 0)
        ann = Image.open(out / "after-annotated.png").convert("RGB")
        # each frame stays on its own side of the 15px gap, so the middle column between them is clean
        self.assertFalse(has_pink(ann, (107, 150, 110, 170)))
        self.assertTrue(has_pink(ann, (99, 150, 106, 170)))
        self.assertTrue(has_pink(ann, (111, 150, 117, 170)))

    def test_badges_avoid_each_other_and_big_crops_keep_room(self):
        from shot_annotate.cli import Region, crop_region, draw_frames

        img = Image.new("RGB", (400, 300), (250, 250, 250))
        regs = [Region(100, 100, 80, 30), Region(100, 140, 80, 30)]  # one above the other, close
        out = draw_frames(img, regs, ui=1.0)
        self.assertGreater(len({out.getpixel((x, y)) for x in range(90, 130) for y in range(60, 100)}), 3)
        big = Image.new("RGB", (2000, 1500), (250, 250, 250))
        crop = crop_region(big, Region(500, 500, 1000, 800), 1, 24, 3.0, 2.0)
        self.assertTrue(has_pink(crop, (0, 0, crop.width, 80)))

    def test_retina_crop_with_two_digit_number_keeps_the_badge_outside(self):
        from shot_annotate.cli import Region, crop_region

        img = Image.new("RGB", (1680, 1050), (250, 250, 250))
        reg = Region(600, 400, 200, 60)
        crop = crop_region(img, reg, 12, 24, 3.0, 2.0)
        # the part (a plain background here) has nothing but the frame and the badge on it:
        # the badge circle must not sit on the frame's top-left corner
        gap_px = 8 * 2 * 2  # 8pt * ui 2 * zoom (capped at 2)
        self.assertGreater(crop.height, 60 * 3 + 2 * gap_px)  # more room than the old padding gave

    def test_dpi_only_trusted_near_retina_values(self):
        from shot_annotate.cli import dpi_scale

        for dpi, want in ((144, 2.0), (216, 3.0), (72, None), (300, None), (96, None)):
            p = self.dir / f"d{dpi}.png"
            Image.new("RGB", (10, 10)).save(p, dpi=(dpi, dpi))
            self.assertEqual(dpi_scale(p), want, dpi)

    def test_three_digit_numbers_are_drawn(self):
        from shot_annotate.cli import Region, draw_frames

        img = Image.new("RGB", (300, 120), (250, 250, 250))
        out = draw_frames(img, [Region(100, 60, 40, 30)], numbers=[123])
        self.assertNotEqual(list(out.getdata()), list(img.getdata()))

    def test_scale_option(self):
        a = self.save(screen("light"), "a.png")
        for sc in ("0", "nan", "99"):
            self.assertEqual(main(["--after", a, "--box", "1,1,5,5", "--scale", sc]), 2)

    def test_rerun_removes_stale_outputs(self):
        self.run_cli(screen("light"), screen("light", [(100, 100, 160, 140), (300, 200, 330, 230)]))
        code, out = self.run_cli(screen("light"), screen("light", [(100, 100, 160, 140)]))
        self.assertFalse((out / "after-crop-2.png").exists())
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["after-annotated.png", "after-annotations.md", "after-crop-1.png"])
        code, out = self.run_cli(screen("light"), screen("light"))  # nothing to mark: the earlier images are left alone
        self.assertEqual(code, 0)
        self.assertTrue((out / "after-annotated.png").exists())

    def test_hand_made_file_with_output_like_name_is_not_deleted(self):
        before, after = screen("light"), screen("light", [(100, 100, 160, 140)])
        self.run_cli(before, after, "--no-crops")
        mine = self.dir / "out" / "after-crop-1.png"
        mine.write_bytes(b"hand made")
        self.run_cli(before, after, "--no-crops")
        self.assertTrue(mine.exists())

    def test_size_mismatch_is_fine_with_box_only(self):
        b = self.save(Image.new("RGB", (10, 10)), "b.png")
        a = self.save(screen("light"), "a.png")
        self.assertEqual(main(["--before", b, "--after", a, "--box", "1,1,5,5", "--out-dir", str(self.dir / "o")]), 0)

    def test_tiny_crop_does_not_crash(self):
        before = screen("light")
        after = before.copy()
        ImageDraw.Draw(after).rectangle([100, 100, 150, 100], fill=(0, 0, 0))  # 1px-high line
        code, out = self.run_cli(before, after, "--padding", "0", "--zoom", "1")
        self.assertEqual(code, 0)
        self.assertTrue((out / "after-crop-1.png").exists())

    def test_cleanup_spares_inputs_and_other_prefixes(self):
        before = self.save(screen("light"), "x-annotated.png")  # an input that looks like an output
        after = self.save(screen("light", [(100, 100, 160, 140)]), "after.png")
        out = self.dir
        other = out / "after-crop-before-9.png"
        other.write_bytes(b"x")
        mine = out / "after-crop-before-2.png"
        mine.write_bytes(b"x")
        code = main(["--before", before, "--after", after, "--out-dir", str(out), "--prefix", "y", "--no-crops"])
        self.assertEqual(code, 0)
        self.assertTrue(other.exists())
        self.assertTrue(mine.exists())  # different prefix
        code = main(["--before", before, "--after", after, "--out-dir", str(out), "--prefix", "x"])
        self.assertEqual(code, 2)  # x-annotated.png is the input itself
        self.assertTrue(Path(before).exists())

    def test_label_typo_keeps_previous_outputs(self):
        self.run_cli(screen("light"), screen("light", [(100, 100, 160, 140)]))
        code, out = self.run_cli(screen("light"), screen("light", [(100, 100, 160, 140)]), "--label", "5:x")
        self.assertEqual(code, 2)
        self.assertTrue((out / "after-annotated.png").exists())

    def test_scattered_noise_does_not_bridge_into_one_region(self):
        import random

        rng = random.Random(1)
        before = screen("light")
        after = before.copy()
        for _ in range(60):  # isolated 1px specks across the screen, each below min_pixels
            after.putpixel((rng.randrange(400), rng.randrange(60, 300)), (0, 0, 0))
        self.assertEqual(detect_regions(before, after, 24, 16, 12), [])

    def test_small_near_changes_count_together(self):
        before = Image.new("RGB", (60, 20), (255, 255, 255))
        after = before.copy()
        d = ImageDraw.Draw(after)
        d.rectangle([5, 5, 7, 7], fill=(0, 0, 0))  # 9 px each, 11 px apart: 18 px together
        d.rectangle([19, 5, 21, 7], fill=(0, 0, 0))
        self.assertEqual(len(detect_regions(before, after, 24, 16, 12)), 1)

    def test_16bit_grey_png_is_compared(self):
        import numpy as np

        a = Image.fromarray(np.full((40, 40), 30000, dtype=np.uint16))
        arr = np.full((40, 40), 30000, dtype=np.uint16)
        arr[10:20, 10:20] = 60000
        b = Image.fromarray(arr)
        code, out = self.run_cli(a, b, "--no-crops")
        self.assertEqual(code, 0)
        self.assertTrue((out / "after-annotated.png").exists())

    def test_dotted_line_of_small_changes_is_one_region(self):
        before = Image.new("RGB", (120, 20), (255, 255, 255))
        after = before.copy()
        d = ImageDraw.Draw(after)
        for x in range(4, 100, 15):  # 3px dots 12px apart: no single dot reaches min_pixels
            d.rectangle([x, 8, x + 2, 8], fill=(0, 0, 0))
        regions = detect_regions(before, after, 24, 16, 12)
        self.assertEqual(len(regions), 1)

    def test_squares_farther_than_merge_gap_stay_apart(self):
        before = Image.new("RGB", (200, 60), (255, 255, 255))
        for gap_px in (14, 16, 18, 20):
            after = before.copy()
            d = ImageDraw.Draw(after)
            d.rectangle([10, 10, 29, 29], fill=(0, 0, 0))
            d.rectangle([30 + gap_px, 10, 49 + gap_px, 29], fill=(0, 0, 0))
            self.assertEqual(len(detect_regions(before, after, 24, 16, 12)), 2, gap_px)
            self.assertEqual(len(detect_regions(before, after, 24, 16, gap_px + 2)), 1, gap_px)

    def test_many_tiny_components_are_fast(self):
        import time

        before = Image.new("RGB", (2560, 1600), (255, 255, 255))
        after = before.copy()
        for y in range(5, 1600, 20):
            for x in range(5, 2560, 20):
                after.putpixel((x, y), (0, 0, 0))
        t = time.monotonic()
        self.assertEqual(detect_regions(before, after, 24, 16, 12), [])
        self.assertLess(time.monotonic() - t, 120)  # only guards against the quadratic blow-up (minutes), not machine speed

    def test_unused_before_is_still_protected_from_cleanup(self):
        a = self.save(screen("light"), "shot.png")
        stale = self.save(screen("light"), "shot-crop-5.png")
        code = main(["--after", a, "--before", stale, "--box", "1,1,5,5:x", "--no-crops"])
        self.assertEqual(code, 2)
        self.assertTrue(Path(stale).exists())

    def test_rerun_cleanup_works_with_spaces_in_paths(self):
        before = self.save(screen("light"), "b.png")
        after = self.save(screen("light", [(100, 100, 160, 140), (300, 200, 330, 230)]), "a.png")
        out = self.dir / "sp ace"
        args = ["--before", before, "--after", after, "--out-dir", str(out), "--prefix", "Screen Shot 1"]
        self.assertEqual(main(args), 0)
        self.assertTrue((out / "Screen Shot 1-crop-2.png").exists())
        after2 = self.save(screen("light", [(100, 100, 160, 140)]), "a.png")
        self.assertEqual(main(args), 0)
        self.assertFalse((out / "Screen Shot 1-crop-2.png").exists())

    def test_edited_markdown_cannot_delete_other_files(self):
        before = self.save(screen("light"), "b.png")
        after = self.save(screen("light", [(100, 100, 160, 140)]), "a.png")
        out = self.dir / "o"
        args = ["--before", before, "--after", after, "--out-dir", str(out), "--prefix", "p", "--no-crops"]
        self.assertEqual(main(args), 0)
        keep = out / "reference.png"
        keep.write_bytes(b"x")
        md = out / "p-annotations.md"
        md.write_text(md.read_text(encoding="utf-8") + f"(画像:after・参考 {keep})\n", encoding="utf-8")
        self.assertEqual(main(args), 0)
        self.assertTrue(keep.exists())

    def test_nan_zoom_is_rejected(self):
        a = self.save(screen("light"), "a.png")
        self.assertEqual(main(["--after", a, "--box", "1,1,5,5", "--zoom", "nan"]), 2)

    def test_huge_merge_gap_does_not_blow_up(self):
        self.assertEqual(len(detect_regions(screen("light"), screen("light", [(10, 100, 40, 140)]), 24, 16, 10**7)), 1)

    def test_input_with_other_case_name_is_not_deleted(self):
        before = self.save(screen("light"), "SHOT-annotated-before.png")
        after = self.save(screen("light", [(100, 100, 160, 140)]), "shot.png")
        original = Path(before).read_bytes()
        main(["--before", before, "--after", after, "--out-dir", str(self.dir), "--annotate-before", "--prefix", "shot"])
        self.assertEqual(Path(before).read_bytes(), original)

    def test_prefix_with_slash_is_rejected(self):
        a = self.save(screen("light"), "a.png")
        self.assertEqual(main(["--after", a, "--box", "1,1,5,5", "--prefix", "../x"]), 2)

    def test_annotate_before_without_before_leaves_no_output(self):
        a = self.save(screen("light"), "a.png")
        out = self.dir / "o"
        self.assertEqual(main(["--after", a, "--box", "1,1,5,5", "--annotate-before", "--out-dir", str(out)]), 2)
        self.assertFalse(out.exists())

    def test_overlapping_components_are_not_double_counted(self):
        before = screen("light")
        after = before.copy()
        d = ImageDraw.Draw(after)
        d.rectangle([100, 100, 160, 104], fill=(0, 0, 0))  # big component's frame spans the lone pixel
        d.rectangle([100, 160, 160, 164], fill=(0, 0, 0))
        after.putpixel((130, 132), (0, 0, 0))  # isolated noise inside the bounding box
        regions = detect_regions(before, after, 24, 16, 2)
        self.assertEqual(len(regions), 2)


if __name__ == "__main__":
    unittest.main()
