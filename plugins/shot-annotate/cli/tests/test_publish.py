import contextlib
import io
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image, ImageDraw, ImageFont
from PIL.PngImagePlugin import PngInfo

from shot_annotate import publish
from shot_annotate.cli import main

# Made-up forbidden words (the real list lives in the user's XDG config, never here).
DENY = [(1, "zzuser"), (2, "Qux-Project"), (3, "ひらがなさん"), (4, "ＦｕｌｌＷｉｄｔｈ")]

FAKE_TESSERACT = """#!/bin/sh
if [ "$1" = "--list-langs" ]; then printf 'List of available languages in "/x" (%s):\\n' 2; printf '%s\\n' ${FAKE_LANGS:-eng jpn}; exit 0; fi
if [ -n "$FAKE_OCR_STDERR" ]; then echo "$FAKE_OCR_STDERR" >&2; fi
if [ -n "$FAKE_OCR_EXIT" ]; then echo "boom" >&2; exit "$FAKE_OCR_EXIT"; fi
cat "$FAKE_OCR_TEXT"
"""


def git(cwd, *args):
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
        cwd=cwd, capture_output=True, text=True, check=True,
    ).stdout


class HitsTest(unittest.TestCase):
    def hits(self, text, deny=DENY):
        return publish.find_hits(text, deny)

    def test_clean_text(self):
        self.assertEqual(self.hits("Save the settings\ntask-force assessment /usr/bin"), [])

    def test_deny_word_case_width_and_spaces(self):
        self.assertTrue(self.hits("hello ZZUser here"))
        self.assertTrue(self.hits("ｚｚｕｓｅｒ"))  # full-width
        self.assertTrue(self.hits("zz user"))  # OCR split the word
        self.assertTrue(self.hits("qux- PROJECT"))
        self.assertTrue(self.hits("ヒラガナサン"))  # katakana for a hiragana entry
        self.assertTrue(self.hits("fullwidth"))  # half-width text for a full-width entry
        self.assertTrue(self.hits("zz\u200buser"))  # zero-width space inside

    def test_deny_word_with_confusable_glyphs(self):
        self.assertTrue(self.hits("Qux-Pr0ject"))  # 0 for o
        self.assertTrue(self.hits("zzuser", [(1, "zzuser")]))
        self.assertTrue(self.hits("ZZ1SER", [(1, "zzlser")]))  # 1 and l are the same glyph to OCR
        self.assertTrue(self.hits("Qux-Pro|ect".replace("|", "j"), DENY))

    def test_default_patterns(self):
        for text in [
            "/Users/someone/Desktop",
            "/ Users / someone",
            "C:\\Users\\someone",
            "/home/someone/x",
            "mail me at someone@example.invalid",
            "token ghp_abcdefghijkl",
            "GHU_ABCDEFGH1234",
            "github_pat_11ABCDEFG",
            "key sk-ant-abcdefgh1234",
            "AKIAABCDEFGHIJKLMNOP",
            "ASIAABCDEFGHIJKLMNOP",
            "AKIAABCDEFGH\nIJKLMNOP",
            "ASIAABCD EFGHIJKLMNOP",
            "key AKIA\nABCDEFGHIJKLMNOP",
            "AWS_SECRET_ACCESS_KEY=redacted",
            "export AWS_SESSION_TOKEN=redacted",
            "aws_access_key_id = AKI AR1BCDEFGH | JKLHMN9",
            '"AccessKeyId": "ASIAX"',
            '"AWS_ACCESS_KEY_ID": "AKI AR1BCDEFGH | JKLHMN9"',
            '"aws_access_key_id": "AKI AR1BCDEFGH | JKLHMN9"',
            "Authorization: Basic ZGVtbzpleGFtcGxlMTIz",
            '"Authorization": "Basic ZGVtbzpleGFtcGxlMTIz"',
            "Authorization: Basic ZGV2OnB3",
            "Author1zation: Basic ZGV2OnB3",
            "Authorization: Basic dXNlcjpwYXNz",
            "dev@例え.jp",
            "https://example.invalid/?q=sampleperson%40example.invalid",
            "https://example.invalid/?q=sampleperson%\n40example.invalid",
            "https://example.invalid/?q=sampleperson% 40example.invalid",
            '"SecretAccessKey": "wJalrXUtnFEMI"',
            '"SessionToken": "IQoJb3JpZ2luX2VjE"',
            "xoxb-1234567890-abc",
            "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIx",
            "-----BEGIN RSA PRIVATE KEY-----",
            "op://AI-Claude/item/field",
            "Authorization: Bearer abcdefghijklmnopqrstuvwxyz",
        ]:
            with self.subTest(text=text):
                self.assertTrue(self.hits(text, []), text)

    def test_default_patterns_survive_ocr_glyph_swaps_and_spaces(self):
        for text in [
            "g1thub_pat_11ABCDEFG",  # i read as 1
            "g|thub_pat_11ABCDEFG",
            "AK1AABCDEFGHIJKLMNOP",
            "eyJhbGci0iJIUzI1NiJ9.eyJzdWIiOiIx",
            "/Users/some one",
            "sk-ant-api03-ab cd ef gh",
            "s k-ant-api03-abcdefgh",
            "sk -proj-abcd12efgh34ijkl",
            "Authorization: Bearer abcd1234 efgh5678 ijkl",
            "Authorization: Bearer abcdefghij klmnopqrstuvwxyz",
            '"Authorization": "Bearer abcdefgh12345678\nijklmnop87654321"',
            "Authorization; Bearer abcdefghij klmnopqrstuvwxyz",
            "Authorization: Bearer a/b+c1\nd/e+f2 ghijklmn",
            "Authorizat1on: Bearer abcdefghij klmnopqrstuvwxyz",
            "Authorization: Bearer ab12cd34 efghijkl",
            "Authorization: Bearer /abcdefg hijklmnopqrstuvwxyz1",
            "sk- ant-api03-abcdefgh",
            "-----BEG1N PR1VATE KEY-----",
        ]:
            with self.subTest(text=text):
                self.assertTrue(self.hits(text, []), text)
        for ok in ["Asia Pacific region", "Asia international business school", "ASIA PACIFIC REGION OVERVIEW", "Session token expiry"]:
            self.assertEqual(self.hits(ok, []), [], ok)
        for ok in ["Bearer token authentication is described below", "SK-1 settings and more", "Bearer token authentication for OAuth 2.0", "Bearer: token authentication is described below"]:
            self.assertEqual(self.hits(ok, []), [], ok)

    def test_authorization_header_is_refused_whatever_the_value(self):
        for text in ["Authorization: Bearer REDACTED", "Authorization: Basic ****", "Authorization: Bearer <token>", '"Authorization": "Bearer xxxx"',
                     "Authorization:\nBearer eyJ", "Authorization: Basic ZG\nV2OnB3", "Authorizat1on: Bearer ab"]:
            self.assertTrue(self.hits(text, []), text)
        self.assertEqual(self.hits("Authorization is required for this endpoint", []), [])
        self.assertEqual(self.hits("Basic plan and Bearer of good news", []), [])
        self.assertEqual(self.hits("## Authorization\n\nBasic access now requires a project role.", []), [])

    def test_pieces_are_checked_one_by_one(self):
        # words from two OCR passes must not glue into one token
        self.assertEqual(self.hits(["key sk-", "ant-api03-abcdefgh1234"], []), [])
        self.assertTrue(self.hits(["clean", "zzuser"]))

    def test_secrets_wrapped_onto_the_next_line(self):
        self.assertTrue(self.hits("Authorization: Bearer ab12cd34\nefghijklmn", []))
        self.assertTrue(self.hits("key sk-ant-api03-abc\ndefghijkl", []))

    def test_gap_before_a_combining_voiced_mark(self):
        self.assertTrue(self.hits("カ \u3099イド", [(1, "ガイド")]))
        self.assertTrue(self.hits("カ\u3099 イド", [(1, "ガイド")]))
        self.assertTrue(self.hits("ｶ ﾞｲﾄﾞ", [(1, "ガイド")]))  # half-width kana with a separate half-width mark
        self.assertTrue(self.hits("カ ゛イド", [(1, "ガイド")]))  # spacing voiced mark

    def test_once_and_twice_decoded_urls_are_both_checked(self):
        import urllib.parse as up

        link = "https://github.com/demo-org/private-demo"
        once = up.quote(link, safe="")
        twice = up.quote(once, safe="")
        for text in [f"https://example.invalid/login?next={once}", f"https://example.invalid/login?next={twice}"]:
            self.assertTrue(self.hits(text, [(1, link)]), text)
        # the deny word itself percent-encoded in a Japanese file name
        self.assertTrue(self.hits("https://example.invalid/%E3%82%AC%E3%82%A4%E3%83%89", [(1, "ガイド")]))

    def test_invisible_filler_between_base_and_combining_mark(self):
        self.assertTrue(self.hits("か\u034f\u3099く", [(1, "がく")]))
        self.assertTrue(self.hits("が\u3164く", [(1, "がく")]))

    def test_invisible_characters_inside_a_word(self):
        for sep in ["\u034f", "\ufe0f", "\u200d", "\u00ad", "\u2060"]:
            with self.subTest(sep=repr(sep)):
                self.assertTrue(self.hits(f"zz{sep}user"))

    def test_sk_needs_a_word_boundary(self):
        self.assertEqual(self.hits("risk-assessments are fine", []), [])
        self.assertEqual(self.hits("the task-force-leaders", []), [])

    def test_reasons_do_not_echo_the_text(self):
        reasons = self.hits("zzuser ghp_abcdefghijkl")
        self.assertTrue(reasons)
        self.assertFalse(any("zzuser" in r or "abcdefghijkl" in r for r in reasons))


class TilesTest(unittest.TestCase):
    def test_small_image_is_one_tile(self):
        self.assertEqual(publish.tiles((2000, 1200)), [(0, 0, 2000, 1200)])

    def test_big_image_is_covered_with_overlap_and_every_tile_can_be_enlarged(self):
        for size in [(2001, 300), (3456, 2234), (5120, 2880), (4000, 4000)]:
            boxes = publish.tiles(size)
            self.assertGreater(len(boxes), 1)
            covered_x = sorted({(b[0], b[2]) for b in boxes})
            self.assertEqual(covered_x[0][0], 0)
            self.assertEqual(covered_x[-1][1], size[0])
            for (a0, a1), (b0, b1) in zip(covered_x, covered_x[1:]):
                self.assertGreaterEqual(a1 - b0, publish.TILE_OVERLAP)  # a word on the seam is whole in one tile
            for b in boxes:
                self.assertLessEqual(max(b[2] - b[0], b[3] - b[1]) * 2, publish.MAX_OCR_SIDE)
            self.assertEqual(max(b[3] for b in boxes), size[1])


class BigTilesTest(unittest.TestCase):
    def test_a_wide_word_fits_whole_in_some_tile_when_there_is_no_whole_pass(self):
        for size in [(8100, 180), (12000, 3000), (500, 33000)]:
            boxes = publish.tiles(size)
            w, h = size
            for start in range(0, max(w, h) - publish.TILE_OVERLAP_BIG + 1, 97):
                if w >= h:
                    ok = any(b[0] <= start and start + publish.TILE_OVERLAP_BIG <= b[2] for b in boxes)
                else:
                    ok = any(b[1] <= start and start + publish.TILE_OVERLAP_BIG <= b[3] for b in boxes)
                self.assertTrue(ok, (size, start))


class OcrPlanTest(unittest.TestCase):
    def passes(self, size):
        seen = []
        with mock.patch.object(publish, "check_ocr_languages"), mock.patch.object(
            publish, "_ocr_tile", side_effect=lambda im, lang, scale: seen.append((im.size, scale)) or ["x"]
        ):
            publish.ocr_text(Image.new("RGB", size), "eng")
        return seen

    def test_small_image_one_enlarged_pass(self):
        self.assertEqual(self.passes((800, 600)), [((800, 600), 2)])

    def test_big_image_gets_a_whole_pass_and_enlarged_tiles(self):
        seen = self.passes((2960, 300))
        self.assertEqual(seen[0], ((2960, 300), 1))
        self.assertTrue(all(scale == 2 and max(size) <= publish.TILE for size, scale in seen[1:]))
        self.assertGreater(len(seen), 2)

    def test_very_tall_image_gets_a_shrunk_whole_pass_and_tiles(self):
        seen = self.passes((500, 33000))
        self.assertEqual(seen[0][1], 1)
        self.assertLessEqual(max(seen[0][0]), publish.MAX_WHOLE_SIDE)
        self.assertGreater(len(seen), 5)
        self.assertTrue(all(scale == 2 and max(size) <= publish.TILE for size, scale in seen[1:]))


class DenyFileTest(unittest.TestCase):
    def test_load(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "deny.txt"
            p.write_text("# comment\n\nfoo-bar\n  baz  \n", encoding="utf-8")
            self.assertEqual(publish.load_deny(p), [(3, "foo-bar"), (4, "baz")])

    def test_one_character_entry_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "deny.txt"
            p.write_text("a\n", encoding="utf-8")
            with self.assertRaises(publish.UsageError):
                publish.load_deny(p)

    def test_default_path_follows_xdg(self):
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": "/xdg"}):
            self.assertEqual(publish.default_deny_file(), Path("/xdg/shot-annotate/deny.txt"))


class MetadataTest(unittest.TestCase):
    def test_exif_and_text_chunks_are_gone(self):
        img = Image.new("RGB", (20, 10), (10, 20, 30))
        exif = Image.Exif()
        exif[0x010F] = "SecretMaker"
        meta = PngInfo()
        meta.add_text("Author", "zzuser")
        buf = io.BytesIO()
        img.save(buf, format="PNG", exif=exif, pnginfo=meta, dpi=(144, 144))
        src = Image.open(io.BytesIO(buf.getvalue()))
        self.assertTrue(src.info)
        data = publish.strip_metadata(src)
        self.assertNotIn(b"zzuser", data)
        self.assertNotIn(b"SecretMaker", data)
        out = Image.open(io.BytesIO(data))
        self.assertEqual(out.info, {})
        self.assertEqual(out.size, (20, 10))
        self.assertEqual(out.getpixel((0, 0)), (10, 20, 30))


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        # a fake tesseract in front of PATH; FAKE_OCR_TEXT is what it "reads"
        self.bin = self.dir / "bin"
        self.bin.mkdir()
        t = self.bin / "tesseract"
        t.write_text(FAKE_TESSERACT)
        t.chmod(t.stat().st_mode | stat.S_IEXEC)
        self.ocr = self.dir / "ocr.txt"
        self.ocr.write_text("Save the settings\n")
        env = {"PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}", "FAKE_OCR_TEXT": str(self.ocr)}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        os.environ.pop("FAKE_OCR_EXIT", None)
        self.deny = self.dir / "deny.txt"
        self.deny.write_text("zzuser\nQux-Project\n", encoding="utf-8")
        # a bare "remote" that already has a main branch
        self.remote = self.dir / "remote.git"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.remote)], check=True)
        seed = self.dir / "seed"
        subprocess.run(["git", "init", "-q", "-b", "main", str(seed)], check=True)
        (seed / ".github" / "workflows").mkdir(parents=True)
        (seed / ".github" / "workflows" / "ci.yml").write_text("on: push\n")
        (seed / "README.md").write_text("hi\n")
        git(seed, "add", "-A")
        git(seed, "commit", "-q", "-m", "seed")
        git(seed, "push", "-q", str(self.remote), "main")

    def image(self, name, color=(40, 90, 200), size=(60, 40)):
        p = self.dir / name
        Image.new("RGB", size, color).save(p)
        return str(p)

    def publish(self, *extra, pr="7", images=None, captions=None, repo="owner/name", remote=True):
        images = images or [self.image("shot.png")]
        argv = ["publish", "--repo", repo, "--pr", pr, "--deny-file", str(self.deny)]
        for i in images:
            argv += ["--image", i]
        for c in captions or []:
            argv += ["--caption", c]
        if remote:
            argv += ["--remote-url", str(self.remote)]
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main([*argv, *extra])
        return code, out.getvalue(), err.getvalue()

    def remote_tree(self, ref="pr-images"):
        r = subprocess.run(["git", "ls-tree", "-r", "--name-only", ref], cwd=self.remote, capture_output=True, text=True)
        return r.stdout.split() if r.returncode == 0 else None


class PublishGitTest(Base):
    def test_creates_orphan_branch_and_prints_markdown(self):
        code, out, err = self.publish(captions=["after・変わった範囲に枠と番号"])
        self.assertEqual(code, 0, err)
        tree = self.remote_tree()
        self.assertEqual(len(tree), 1)
        self.assertRegex(tree[0], r"^7/shot-[0-9a-f]{10}\.png$")
        self.assertEqual(out.strip(), f"![after・変わった範囲に枠と番号](https://github.com/owner/name/blob/pr-images/{tree[0]}?raw=true)")
        # no common history with main, and no .github (so a push there starts no workflow)
        self.assertEqual(git(self.remote, "rev-list", "--max-parents=0", "pr-images").split().__len__(), 1)
        mb = subprocess.run(["git", "merge-base", "main", "pr-images"], cwd=self.remote, capture_output=True)
        self.assertNotEqual(mb.returncode, 0)
        self.assertFalse(any(t.startswith(".github") for t in tree))
        self.assertEqual(self.remote_tree("main"), [".github/workflows/ci.yml", "README.md"])

    def test_uploaded_file_is_a_clean_png(self):
        src = self.dir / "meta.png"
        meta = PngInfo()
        meta.add_text("Author", "someone-private")
        Image.new("RGB", (30, 30), (1, 2, 3)).save(src, pnginfo=meta)
        self.assertEqual(self.publish(images=[str(src)])[0], 0)
        blob = subprocess.run(["git", "show", f"pr-images:{self.remote_tree()[0]}"], cwd=self.remote, capture_output=True).stdout
        self.assertNotIn(b"someone-private", blob)
        self.assertEqual(Image.open(io.BytesIO(blob)).info, {})

    def test_second_pr_keeps_the_first_and_same_images_do_not_commit_again(self):
        self.assertEqual(self.publish(pr="7")[0], 0)
        self.assertEqual(self.publish(pr="8", images=[self.image("other.png", (200, 10, 10))])[0], 0)
        self.assertEqual(len(self.remote_tree()), 2)
        before = git(self.remote, "rev-parse", "pr-images")
        code, _, err = self.publish(pr="8", images=[self.image("other.png", (200, 10, 10))])
        self.assertEqual(code, 0, err)
        self.assertIn("push なし", err)
        self.assertEqual(git(self.remote, "rev-parse", "pr-images"), before)
        self.assertEqual(len(git(self.remote, "rev-list", "pr-images").split()), 2)

    def test_branch_with_dot_github_is_refused(self):
        w = self.dir / "bad"
        subprocess.run(["git", "init", "-q", "-b", "pr-images", str(w)], check=True)
        (w / ".github" / "workflows").mkdir(parents=True)
        (w / ".github" / "workflows" / "x.yml").write_text("on: push\n")
        git(w, "add", "-A")
        git(w, "commit", "-q", "-m", "bad")
        git(w, "push", "-q", str(self.remote), "pr-images")
        code, _, err = self.publish()
        self.assertEqual(code, 2)
        self.assertIn(".github", err)
        self.assertEqual(len(git(self.remote, "rev-list", "pr-images").split()), 1)

    def test_rejected_push_is_retried_from_a_fresh_fetch(self):
        self.assertEqual(self.publish(pr="7")[0], 0)
        real = publish.run_git
        state = {"n": 0}

        def racing(cwd, *args, **kw):
            if args and args[0] == "push" and state["n"] == 0:
                state["n"] = 1
                other = self.dir / "other-clone"
                subprocess.run(["git", "clone", "-q", "-b", "pr-images", str(self.remote), str(other)], check=True)
                (other / "9").mkdir()
                (other / "9" / "x.png").write_bytes(b"x")
                git(other, "add", "-A")
                git(other, "commit", "-q", "-m", "race")
                git(other, "push", "-q", "origin", "pr-images")
            return real(cwd, *args, **kw)

        with mock.patch.object(publish, "run_git", racing):
            code, _, err = self.publish(pr="8", images=[self.image("late.png", (9, 9, 9))])
        self.assertEqual(code, 0, err)
        tree = self.remote_tree()
        self.assertEqual(sorted(t.split("/")[0] for t in tree), ["7", "8", "9"])

    def test_callers_git_environment_is_not_used(self):
        decoy = self.dir / "decoy"
        subprocess.run(["git", "init", "-q", str(decoy)], check=True)
        with mock.patch.dict(os.environ, {"GIT_DIR": str(decoy / ".git"), "GIT_WORK_TREE": str(decoy), "GIT_INDEX_FILE": str(decoy / "idx")}):
            code, _, err = self.publish()
        self.assertEqual(code, 0, err)
        self.assertFalse((decoy / "idx").exists())
        self.assertEqual(git(decoy, "status", "--porcelain"), "")
        self.assertEqual(len(self.remote_tree()), 1)

    def test_symlink_or_file_where_a_pr_directory_should_be_is_refused(self):
        outside = self.dir / "outside"
        outside.mkdir()
        w = self.dir / "seedbranch"
        subprocess.run(["git", "init", "-q", "-b", "pr-images", str(w)], check=True)
        (w / "7").symlink_to(outside)
        (w / "9").write_text("a file named like a PR number\n")
        git(w, "add", "-A")
        git(w, "commit", "-q", "-m", "x")
        git(w, "push", "-q", str(self.remote), "pr-images")
        code, _, err = self.publish(pr="7")
        self.assertEqual(code, 2)
        self.assertIn("ディレクトリ以外", err)
        self.assertEqual(list(outside.iterdir()), [])
        self.assertEqual(self.publish(pr="9")[0], 2)

    def test_clean_filter_from_the_users_config_never_touches_the_checked_bytes(self):
        w = self.dir / "seedbranch"
        subprocess.run(["git", "init", "-q", "-b", "pr-images", str(w)], check=True)
        (w / "1").mkdir()
        (w / "1" / "old.png").write_bytes(b"old")
        git(w, "add", "-A")
        git(w, "commit", "-q", "-m", "x")
        git(w, "push", "-q", str(self.remote), "pr-images")
        attrs = self.dir / "attributes"
        attrs.write_text("* filter=evil\n")
        marker = self.dir / "filter-ran"
        cfg = self.dir / "gitconfig"
        cfg.write_text(f'[core]\n\tattributesFile = {attrs}\n[filter "evil"]\n\tclean = touch {marker}; cat\n\trequired = true\n')
        env = mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": str(cfg)})  # only for publish, not for the seeding above
        env.start()
        self.addCleanup(env.stop)
        code, _, err = self.publish(pr="8")
        self.assertEqual(code, 0, err)
        name = [t for t in self.remote_tree() if t.startswith("8/")][0]
        blob = subprocess.run(["git", "show", f"pr-images:{name}"], cwd=self.remote, capture_output=True).stdout
        self.assertEqual(Image.open(io.BytesIO(blob)).size, (60, 40))  # stored as checked, not through any filter
        self.assertFalse(marker.exists())

    def test_remote_path_with_spaces_is_accepted(self):
        spaced = self.dir / "Review Images.git"
        shutil.copytree(self.remote, spaced)
        self.remote = spaced
        code, _, err = self.publish()
        self.assertEqual(code, 0, err)
        self.assertEqual(len(self.remote_tree()), 1)

    def test_push_url_rewrite_is_refused(self):
        cfg = self.dir / "gitconfig2"
        other = self.dir / "elsewhere.git"
        subprocess.run(["git", "init", "-q", "--bare", str(other)], check=True)
        cfg.write_text(f'[url "{other}/"]\n\tpushInsteadOf = {self.remote}\n')
        env = mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": str(cfg)})
        env.start()
        self.addCleanup(env.stop)
        code, _, err = self.publish()
        self.assertEqual(code, 2)
        self.assertIn("push 先が取得元と一致しない", err)
        self.assertEqual(subprocess.run(["git", "branch", "--list", "pr-images"], cwd=other, capture_output=True, text=True).stdout.strip(), "")

    def test_branch_made_from_main_is_refused(self):
        w = self.dir / "frommain"
        subprocess.run(["git", "init", "-q", "-b", "pr-images", str(w)], check=True)
        (w / "README.md").write_text("a branch cut from a real main\n")
        (w / "7").mkdir()
        (w / "7" / "x.png").write_bytes(b"x")
        git(w, "add", "-A")
        git(w, "commit", "-q", "-m", "x")
        git(w, "push", "-q", str(self.remote), "pr-images")
        code, _, err = self.publish()
        self.assertEqual(code, 2)
        self.assertIn("ディレクトリ以外", err)

    def test_non_ascii_dot_github_path_is_still_found(self):
        w = self.dir / "uni"
        subprocess.run(["git", "init", "-q", "-b", "pr-images", str(w)], check=True)
        (w / ".github" / "workflows").mkdir(parents=True)
        (w / ".github" / "workflows" / "ワークフロー.yml").write_text("on: push\n")
        git(w, "add", "-A")
        git(w, "commit", "-q", "-m", "x")
        git(w, "push", "-q", str(self.remote), "pr-images")
        code, _, err = self.publish()
        self.assertEqual(code, 2)
        self.assertIn(".github", err)

    def test_commit_identity_ignores_the_callers_environment(self):
        env = {"GIT_AUTHOR_NAME": "Real Person", "GIT_AUTHOR_EMAIL": "real@example.invalid",
               "GIT_COMMITTER_NAME": "Real Person", "GIT_COMMITTER_EMAIL": "real@example.invalid"}
        with mock.patch.dict(os.environ, env):
            code, _, err = self.publish()
        self.assertEqual(code, 0, err)
        log = git(self.remote, "log", "-1", "--format=%an <%ae> / %cn <%ce>", "pr-images")
        self.assertNotIn("Real Person", log)
        self.assertNotIn("real@example.invalid", log)

    def test_askpass_programs_are_never_started(self):
        marker = self.dir / "askpass-ran"
        script = self.dir / "askpass.sh"
        script.write_text(f"#!/bin/sh\ntouch {marker}\n")
        script.chmod(0o755)
        seen = {}
        real = subprocess.run

        def spy(cmd, **kw):
            if cmd[0] == "git" and "push" in cmd:
                seen.update(kw["env"])
                seen["cmd"] = cmd
            return real(cmd, **kw)

        with mock.patch.dict(os.environ, {"GIT_ASKPASS": str(script), "SSH_ASKPASS": str(script)}), mock.patch.object(subprocess, "run", spy):
            code, _, err = self.publish()
        self.assertEqual(code, 0, err)
        self.assertEqual(seen["GIT_ASKPASS"], "false")
        self.assertEqual(seen["SSH_ASKPASS"], "false")
        self.assertIn("core.askPass=false", seen["cmd"])
        self.assertNotIn("GIT_SSH_COMMAND", seen)  # the user's own ssh setup is left alone
        self.assertFalse(marker.exists())

    def test_dry_run_does_not_push(self):
        code, out, err = self.publish("--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("![shot]", out)
        self.assertIsNone(self.remote_tree())

    def test_no_local_path_in_output(self):
        code, out, err = self.publish("--dry-run")
        self.assertNotIn(str(self.dir), out + err)


class PublishCheckTest(Base):
    def test_ocr_hit_stops_before_any_push(self):
        self.ocr.write_text("Welcome ZZ User\n")
        code, out, err = self.publish()
        self.assertEqual(code, 3)
        self.assertEqual(out, "")
        self.assertIn("禁止の語の一覧の 1 行目", err)
        self.assertNotIn("zzuser", err.lower().replace(" ", ""))
        self.assertIsNone(self.remote_tree())

    def test_default_pattern_hit(self):
        self.ocr.write_text("cd /Users/someone/work\n")
        code, _, err = self.publish()
        self.assertEqual(code, 3)
        self.assertIn("ホームディレクトリ", err)
        self.assertIsNone(self.remote_tree())

    def test_caption_and_file_name_are_checked(self):
        code, _, err = self.publish(captions=["screen of zzuser"])
        self.assertEqual(code, 3)
        bad = self.image("zzuser-shot.png")
        code, _, err = self.publish(images=[bad])
        self.assertEqual(code, 3)
        self.assertIsNone(self.remote_tree())

    def test_ocr_failure_fails_closed(self):
        os.environ["FAKE_OCR_EXIT"] = "1"
        code, _, err = self.publish()
        self.assertEqual(code, 3)
        self.assertIn("OCR の検査ができないので上げない", err)
        self.assertIsNone(self.remote_tree())

    def test_missing_tesseract_fails_closed(self):
        (self.bin / "tesseract").unlink()
        with mock.patch.object(shutil, "which", return_value=None):
            code, _, err = self.publish()
        self.assertEqual(code, 3)
        self.assertIsNone(self.remote_tree())

    def test_language_missing_from_tesseract_fails_closed(self):
        os.environ["FAKE_LANGS"] = "eng"  # jpn not installed: tesseract would silently read English only
        code, _, err = self.publish()
        self.assertEqual(code, 3)
        self.assertIn("jpn", err)
        self.assertIsNone(self.remote_tree())

    def test_language_load_failure_on_stderr_fails_closed(self):
        os.environ["FAKE_OCR_STDERR"] = "Failed loading language 'jpn'"
        code, _, err = self.publish()
        self.assertEqual(code, 3)
        self.assertIsNone(self.remote_tree())

    def test_email_in_the_original_file_name_is_caught(self):
        bad = self.image("someone@example.invalid.png")
        code, _, err = self.publish(images=[bad], captions=["after"])
        self.assertEqual(code, 3)
        self.assertIsNone(self.remote_tree())

    def test_repo_name_on_the_deny_list_is_caught_without_a_body_file(self):
        code, out, err = self.publish(repo="owner/zzuser-private")
        self.assertEqual(code, 3)
        self.assertEqual(out, "")
        self.assertIsNone(self.remote_tree())

    def test_caption_with_a_character_reference_is_checked_without_a_body_file(self):
        code, out, err = self.publish(captions=["zz&#117;ser"])
        self.assertEqual(code, 3)
        self.assertEqual(out, "")
        self.assertIsNone(self.remote_tree())

    def test_repo_url_on_the_deny_list_is_caught(self):
        self.deny.write_text("https://github.com/demo-org/private-demo\n")
        code, out, err = self.publish(repo="demo-org/private-demo")
        self.assertEqual(code, 3)
        self.assertEqual(out, "")

    def test_repo_url_with_a_trailing_slash_on_the_deny_list(self):
        self.deny.write_text("https://github.com/demo-org/private-demo/\n")
        code, out, err = self.publish(repo="demo-org/private-demo")
        self.assertEqual(code, 3)

    def test_a_repo_called_home_is_fine(self):
        code, out, err = self.publish("--dry-run", repo="owner/home")
        self.assertEqual(code, 0, err)

    def test_reasons_do_not_echo_the_file_name(self):
        bad = self.image("zzuser-shot.png")
        code, _, err = self.publish(images=[bad], captions=["after"])
        self.assertEqual(code, 3)
        self.assertNotIn("zzuser", err.lower())
        self.assertIn("1 枚目", err)

    def test_stale_body_out_is_removed_when_the_run_fails(self):
        body, out = self.dir / "b.md", self.dir / "o.md"
        body.write_text("(画像:after)\n")
        out.write_text("old body from an earlier run\n")
        self.ocr.write_text("zzuser\n")
        code, _, _ = self.publish("--body-file", str(body), "--body-out", str(out), captions=["after"])
        self.assertEqual(code, 3)
        self.assertFalse(out.exists())

    def test_messages_do_not_echo_a_caption_taken_from_the_file_name(self):
        bad = self.image("zzuser-shot.png")
        body = self.dir / "b.md"
        body.write_text("(画像:other)\n")
        code, _, err = self.publish("--body-file", str(body), "--body-out", str(self.dir / "o.md"), images=[bad])
        self.assertNotIn("zzuser", err.lower())
        body.write_text("(画像:zzuser-shot)\n(画像:zzuser left over)\n")
        code, _, err = self.publish("--body-file", str(body), "--body-out", str(self.dir / "o.md"), images=[bad])
        self.assertEqual(code, 3)
        self.assertNotIn("zzuser", err.lower().replace("禁止の語の一覧", ""))

    def test_missing_deny_file_is_refused_unless_allowed(self):
        self.deny.unlink()
        code, _, err = self.publish()
        self.assertEqual(code, 2)
        self.assertIsNone(self.remote_tree())
        code, _, err = self.publish("--allow-missing-deny-file")
        self.assertEqual(code, 0, err)
        self.assertIn("組み込みの検査だけ", err)

    def test_bad_arguments(self):
        self.assertEqual(self.publish(repo="not-a-repo")[0], 2)
        self.assertEqual(self.publish(repo="../x/y")[0], 2)
        self.assertEqual(self.publish(pr="0")[0], 2)
        self.assertEqual(self.publish(captions=["a", "b"])[0], 2)
        self.assertEqual(self.publish(images=[str(self.dir / "missing.png")])[0], 2)
        self.assertIsNone(self.remote_tree())


class BodyTest(Base):
    def setUp(self):
        super().setUp()
        self.body = self.dir / "body.md"
        self.out = self.dir / "body-out.md"

    def run_body(self, text, captions, images=None):
        self.body.write_text(text, encoding="utf-8")
        return self.publish("--body-file", str(self.body), "--body-out", str(self.out), images=images, captions=captions)

    def test_placeholders_become_images(self):
        a, b = self.image("a.png"), self.image("b.png", (9, 99, 9))
        text = "## 変更\n本文\n\n(画像:before・明るいテーマ)\n(画像:after・明るいテーマ)\n\n末尾\n"
        code, out, err = self.run_body(text, ["before・明るいテーマ", "after・明るいテーマ"], [a, b])
        self.assertEqual(code, 0, err)
        new = self.out.read_text(encoding="utf-8")
        self.assertIn("![before・明るいテーマ](https://github.com/owner/name/blob/pr-images/7/a-", new)
        self.assertIn("![after・明るいテーマ](https://github.com/owner/name/blob/pr-images/7/b-", new)
        self.assertNotIn("(画像:", new)
        self.assertTrue(new.startswith("## 変更\n本文\n") and new.endswith("\n末尾\n"))
        self.assertNotIn(str(self.dir), new)

    def test_placeholders_in_list_items_keep_their_marker(self):
        imgs = [self.image(f"{n}.png", (n * 20, 9, 9)) for n in range(1, 6)]
        caps = ["a(Paper)。x", "b", "c", "d", "e"]
        text = "## 画像\n- (画像:a(Paper)。x)\n  * (画像:b)\n+ (画像:c)\n1. (画像:d)\n2) (画像:e)\n\n- 普通の項目 (画像:zz)\n"
        code, _, err = self.run_body(text, caps, imgs)
        self.assertEqual(code, 0, err)
        lines = self.out.read_text(encoding="utf-8").splitlines()
        self.assertEqual([ln.split("![")[0] for ln in lines[1:6]], ["- ", "  * ", "+ ", "1. ", "2) "])
        self.assertTrue(all(ln.split("![")[1].startswith(c) for ln, c in zip(lines[1:6], ["a(Paper)。x", "b", "c", "d", "e"])))
        self.assertEqual(lines[-1], "- 普通の項目 (画像:zz)")  # text before the placeholder: not a placeholder line
        self.assertEqual(lines[0], "## 画像")

    def test_indented_placeholder_outside_a_list_is_not_a_code_block(self):
        code, _, err = self.run_body("    (画像:a)\n\t(画像:b)\n- [ ] (画像:c)\n- (画像:left)\n", ["a", "b", "c"], [self.image("a.png"), self.image("b.png", (9, 9, 99)), self.image("c.png", (99, 9, 9))])
        self.assertEqual(code, 0, err)
        lines = self.out.read_text(encoding="utf-8").splitlines()
        self.assertTrue(lines[0].startswith("![a]") and lines[1].startswith("![b]"))
        self.assertTrue(lines[2].startswith("- [ ] ![c]"))
        self.assertEqual(lines[3], "- (画像:left)")  # unknown caption in a list item: left as it was
        self.assertIn("置き場の行が 1 個残った", err)

    def test_deep_indent_keeps_only_under_a_list(self):
        text = "段落\n\n    - (画像:a)\n\n- 項目\n    - (画像:b)\n\t1. (画像:c)\n- [x] (画像:d)\n"
        imgs = [self.image(f"{n}.png", (n * 30, 9, 9)) for n in range(1, 5)]
        code, _, err = self.run_body(text, ["a", "b", "c", "d"], imgs)
        self.assertEqual(code, 0, err)
        lines = self.out.read_text(encoding="utf-8").splitlines()
        self.assertTrue(lines[2].startswith("- ![a]"))  # deep indent with no list above: dropped
        self.assertTrue(lines[5].startswith("    - ![b]"))  # nested under a list item: kept
        self.assertTrue(lines[6].startswith("\t1. ![c]"))
        self.assertTrue(lines[7].startswith("- [x] ![d]"))

    def test_markerless_indented_placeholder_stays_under_its_list_item(self):
        text = "1. 手順\n   (画像:a)\n    - (画像:b)\n\n(画像:c)\n"
        imgs = [self.image(f"{n}.png", (n * 30, 9, 9)) for n in range(1, 4)]
        code, _, err = self.run_body(text, ["a", "b", "c"], imgs)
        self.assertEqual(code, 0, err)
        lines = self.out.read_text(encoding="utf-8").splitlines()
        self.assertEqual(lines[0], "1. 手順")
        self.assertTrue(lines[1].startswith("   ![a]") and lines[2].startswith("    - ![b]"))
        self.assertTrue(lines[4].startswith("![c]"))

    def test_full_width_space_before_a_placeholder_still_matches(self):
        code, _, err = self.run_body("\u3000(画像:a)\n\u3000- (画像:b)\n", ["a", "b"], [self.image("a.png"), self.image("b.png", (9, 9, 99))])
        self.assertEqual(code, 0, err)
        lines = self.out.read_text(encoding="utf-8").splitlines()
        self.assertTrue(lines[0].startswith("![a]") and lines[1].startswith("- ![b]"))

    def test_image_without_placeholder_is_refused_before_push(self):
        code, _, err = self.run_body("no placeholder here\n", ["after"])
        self.assertEqual(code, 2)
        self.assertIsNone(self.remote_tree())
        self.assertFalse(self.out.exists())

    def test_leftover_placeholder_warns(self):
        text = "(画像:after)\n(画像:another)\n"
        code, _, err = self.run_body(text, ["after"])
        self.assertEqual(code, 0, err)
        self.assertIn("(画像:another)", self.out.read_text(encoding="utf-8"))
        self.assertIn("残った", err)

    def test_body_text_is_checked(self):
        code, _, err = self.run_body("see /Users/someone/x\n(画像:after)\n", ["after"])
        self.assertEqual(code, 3)
        self.assertIsNone(self.remote_tree())

    def test_body_out_must_not_be_the_body_file(self):
        self.body.write_text("(画像:shot)\n")
        code, _, _ = self.publish("--body-file", str(self.body), "--body-out", str(self.body), captions=["shot"])
        self.assertEqual(code, 2)
        self.assertEqual(self.body.read_text(), "(画像:shot)\n")
        self.assertIsNone(self.remote_tree())

    def test_body_out_that_is_the_same_file_under_another_name_is_refused(self):
        self.body.write_text("(画像:shot)\n")
        alias = self.dir / "alias.md"
        os.link(self.body, alias)
        code, _, _ = self.publish("--body-file", str(self.body), "--body-out", str(alias), captions=["shot"])
        self.assertEqual(code, 2)
        self.assertEqual(self.body.read_text(), "(画像:shot)\n")

    def test_body_out_must_not_be_the_deny_list_or_an_image(self):
        self.body.write_text("(画像:shot)\n")
        for victim in (self.deny, Path(self.image("shot.png"))):
            before = victim.read_bytes()
            code, _, _ = self.publish("--allow-missing-deny-file", "--body-file", str(self.body), "--body-out", str(victim), captions=["shot"])
            self.assertEqual(code, 2)
            self.assertEqual(victim.read_bytes(), before)

    def test_markdown_and_html_markup_inside_a_word_is_checked(self):
        for text in ["zz**user**", "zz_user_", "zz`user`", "zz<b></b>user", "z<span>z</span>user"]:
            with self.subTest(text=text):
                code, _, _ = self.run_body(f"{text}\n(画像:after)\n", ["after"])
                self.assertEqual(code, 3)
        self.assertIsNone(self.remote_tree())

    def test_percent_encoded_text_in_a_url_in_the_body_is_checked(self):
        for text in ["https://example.invalid/search?q=zz%75ser", "https://example.invalid/?q=sampleperson%40example.invalid"]:
            code, _, _ = self.run_body(f"{text}\n(画像:after)\n", ["after"])
            self.assertEqual(code, 3, text)
        self.assertIsNone(self.remote_tree())

    def test_a_file_named_like_the_old_staging_path_is_left_alone(self):
        mine = self.dir / "o.md.shot-annotate-tmp"
        mine.write_text("precious\n")
        self.body.write_text("(画像:after)\n")
        code, _, err = self.publish("--body-file", str(self.body), "--body-out", str(self.dir / "o.md"), captions=["after"])
        self.assertEqual(code, 0, err)
        self.assertEqual(mine.read_text(), "precious\n")

    def test_unwritable_body_out_fails_before_anything_is_pushed(self):
        self.body.write_text("(画像:after)\n")
        code, _, err = self.publish("--body-file", str(self.body), "--body-out", str(self.dir / "no-such-dir" / "o.md"), captions=["after"])
        self.assertEqual(code, 2)
        self.assertIsNone(self.remote_tree())

    def test_body_out_takes_its_name_only_after_the_push(self):
        code, _, err = self.run_body("(画像:after)\n", ["after"])
        self.assertEqual(code, 0, err)
        self.assertTrue(self.out.exists())
        self.assertEqual([p.name for p in self.dir.iterdir() if p.name.endswith(".shot-annotate-tmp")], [])
        self.out.unlink()
        with mock.patch.object(publish, "push_images", side_effect=publish.UsageError("push できない")):
            code, _, err = self.run_body("(画像:after)\n", ["after"])
        self.assertEqual(code, 2)
        self.assertFalse(self.out.exists())
        self.assertEqual([p.name for p in self.dir.iterdir() if p.name.endswith(".shot-annotate-tmp")], [])

    def test_html_character_reference_in_the_body_is_checked(self):
        code, _, err = self.run_body("zz&#117;ser\n(画像:after)\n", ["after"])
        self.assertEqual(code, 3)
        self.assertIsNone(self.remote_tree())
        code, _, err = self.run_body("zz&amp;#117;ser\n(画像:after)\n", ["after"])
        self.assertEqual(code, 3)

    def test_stale_body_out_is_removed_even_when_the_deny_list_is_bad(self):
        self.out.write_text("old\n")
        self.deny.write_text("a\n")
        code, _, _ = self.run_body("(画像:after)\n", ["after"])
        self.assertEqual(code, 2)
        self.assertFalse(self.out.exists())

    def test_body_and_out_go_together(self):
        self.body.write_text("(画像:shot)\n")
        self.assertEqual(self.publish("--body-file", str(self.body))[0], 2)


@unittest.skipUnless(shutil.which("tesseract") and os.environ.get("SHOT_ANNOTATE_REAL_OCR", "1") == "1", "tesseract が無い")
class RealOcrTest(unittest.TestCase):
    """The real tesseract (found on PATH, so the fake one from Base is not in play)."""

    def shot(self, text, dark=False):
        bg, fg = ((18, 18, 22), (235, 235, 235)) if dark else ((250, 250, 250), (20, 20, 20))
        img = Image.new("RGB", (900, 120), bg)
        font = ImageFont.load_default(size=40)
        ImageDraw.Draw(img).text((20, 30), text, fill=fg, font=font)
        return img

    def ocr_ok(self):
        try:
            return "hello" in publish.norm("\n".join(publish.ocr_text(self.shot("hello world"), "eng")))
        except publish.CheckFailed:
            return False

    def test_reads_light_and_dark_text(self):
        if not self.ocr_ok():
            self.skipTest("この環境の tesseract は画面の文字を読めない")
        for dark in (False, True):
            text = publish.ocr_text(self.shot("cd /Users/someone/work", dark), "eng")
            self.assertTrue(publish.find_hits(text, []), (dark, text))
            text = publish.ocr_text(self.shot("project zzuser board", dark), "eng")
            self.assertTrue(publish.find_hits(text, DENY), (dark, text))
            text = publish.ocr_text(self.shot("Save the settings", dark), "eng")
            self.assertEqual(publish.find_hits(text, DENY), [], (dark, text))

    def test_small_text_in_a_big_image_is_enlarged_tile_by_tile(self):
        if not self.ocr_ok():
            self.skipTest("この環境の tesseract は画面の文字を読めない")
        img = Image.new("RGB", (2600, 400), (250, 250, 250))
        d = ImageDraw.Draw(img)
        small = ImageFont.load_default(size=11)
        d.text((1700, 40), "Repo: sampleperson/private-demo", fill=(40, 40, 40), font=small)
        d.text((1500, 300), "token ghp_abcdefgh12345678", fill=(40, 40, 40), font=small)
        text = publish.ocr_text(img, "eng")
        self.assertTrue(publish.find_hits(text, [(1, "private-demo")]), text)
        self.assertTrue(publish.find_hits(text, []), text)

    def test_a_long_word_on_a_tile_seam_is_still_read(self):
        if not self.ocr_ok():
            self.skipTest("この環境の tesseract は画面の文字を読めない")
        img = Image.new("RGB", (2960, 300), (250, 250, 250))
        ImageDraw.Draw(img).text((1300, 100), "internal-payment-reconciliation", fill=(30, 30, 30), font=ImageFont.load_default(size=24))
        text = publish.ocr_text(img, "eng")
        self.assertTrue(publish.find_hits(text, [(1, "internal-payment-reconciliation")]), text)

    def test_reads_text_that_differs_only_in_colour(self):
        if not self.ocr_ok():
            self.skipTest("この環境の tesseract は画面の文字を読めない")
        # equal luminance (0.299R + 0.587G + 0.114B), different hue: invisible in a plain grey conversion
        img = Image.new("RGB", (900, 120), (200, 60, 60))
        ImageDraw.Draw(img).text((20, 30), "project zzuser board", fill=(0, 145, 145), font=ImageFont.load_default(size=40))
        lum = lambda c: 0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]
        self.assertLess(abs(lum((200, 60, 60)) - lum((0, 145, 145))), 15)
        text = publish.ocr_text(img, "eng")
        self.assertTrue(publish.find_hits(text, DENY), text)


if __name__ == "__main__":
    unittest.main()
