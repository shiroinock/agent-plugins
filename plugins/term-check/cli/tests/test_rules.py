import tempfile
import unittest
from pathlib import Path

from helpers import TERMS, check, run, words

from term_check import masking, termlist


class NounsAndCompounds(unittest.TestCase):
    def test_noun_uses_are_found(self):
        for text, word in [
            ("バグの直しと確認", "直し"),
            ("直し 3 件を push しました", "直し"),
            ("担当は誰ですか", "担当"),
            ("main の枝を消しました", "枝"),
            ("前の版に戻します", "版"),
            ("`main` 枝を消しました", "枝"),
        ]:
            with self.subTest(text):
                self.assertEqual(words(text), [word])

    def test_pieces_of_longer_words_are_not(self):
        for text in [
            "貼り直しが必要です",
            "撮り直しの画像",
            "直し忘れがありました",
            "担当さんに聞きます",
            "テックリードに聞きます",
            "リードレプリカを足します",
            "第2版を出しました",
            "Linux 版を使います",
            "Linux版を使います",
            "最新版にしました",
            "落とし穴があります",
            "資材置き場です",
        ]:
            with self.subTest(text):
                self.assertEqual(words(text), [])

    def test_verb_uses_are_not(self):
        for text in ["バグを直し、テストを足しました", "担当できます", "担当されています", "直しやすい形です", "リードする人です"]:
            with self.subTest(text):
                self.assertEqual(words(text), [])


class Phrases(unittest.TestCase):
    TERMS = "- を流す、検査が通、守りのファイル → 別の書き方(除く:涙を流す)\n- 通す → 成功させる\n"

    def test_found(self):
        for text, term, matched in [
            ("テストを流す", "を流す", "を流す"),
            ("テストを流しました", "を流す", "を流し"),
            ("検査が通りました", "検査が通", "検査が通"),
            ("型検査が通ったら", "検査が通", "検査が通"),
            ("守りのファイルを変えた", "守りのファイル", "守りのファイル"),
            ("テストを通しました", "通す", "通し"),
        ]:
            with self.subTest(text):
                findings, _ = check(text, self.TERMS)
                self.assertEqual([(f["term"], text[f["start"] : f["end"]]) for f in findings], [(term, matched)])

    def test_not_found(self):
        for text in ["検査が通常より遅い", "検査が通り抜けました", "守りのファイル名です", "涙を流す", "涙を流しました"]:
            with self.subTest(text):
                self.assertEqual(words(text, self.TERMS), [])


class TermList(unittest.TestCase):
    def test_format(self):
        text = "# 題\n説明 → 読まない\n- 矢印の無い行\n- 口〔単独〕、版〔名詞〕 → API(除く:口、版)\n- 枝→ブランチ(git)\r\n"
        got = [(e.term, e.instead, e.excepts) for e in termlist.parse(text)]
        self.assertEqual(got, [("口", "API", ("口", "版")), ("版", "API", ("口", "版")), ("枝", "ブランチ(git)", ())])

    def test_except(self):
        terms = "- 口 → API(除く:別の口、口を出す)\n"
        self.assertEqual(words("別の口です", terms), [])
        self.assertEqual(words("新しい口です。別の口です", terms), ["口"])


class Masking(unittest.TestCase):
    def test_places_not_looked_at(self):
        for text in [
            "```\n直しを push\n```",
            "```text\n直しを push",
            "- ```\n  直しを push\n  ```",
            "``直し`を`` です",
            "  > 直しを push",
            "「直しを push しました」と言いました",
            "「「直し」を push」です",
        ]:
            with self.subTest(text):
                self.assertEqual(words(text), [])

    def test_places_looked_at(self):
        for text in [
            "```\nコード\n```\n直しを push",
            "```コード``` の後の直しを push",
            "「" + "あ" * 21 + "、直しを push」です",
            "https://example.com/ の直しを push",
            "閉じない ` の後の直しを push",
        ]:
            with self.subTest(text):
                self.assertEqual(words(text), ["直し"])

    def test_length_is_kept(self):
        text = "a `b` 「c」\r\n> d\n```\ne\n```\nhttps://example.com/f"
        masked = masking.mask(text)
        self.assertEqual([len(x) for x in masked.split("\n")], [len(x) for x in text.split("\n")])


class Output(unittest.TestCase):
    def test_json(self):
        findings, _ = check("直しを push しました")
        self.assertEqual(findings, [{"term": "直し", "instead": "修正", "text": "直しを push しました", "start": 0, "end": 2}])

    def test_offsets_count_characters(self):
        text = "🎉 一行目\n\n次の枝と版です\n"
        findings, _ = check(text)
        self.assertEqual([text[f["start"] : f["end"]] for f in findings], ["枝", "版"])

    def test_long_line(self):
        text = "あいう。" * 10_000 + "枝を切りました"
        findings, _ = check(text)
        self.assertEqual([(f["term"], f["start"]) for f in findings], [("枝", 40_000)])


class ExitCodes(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)
        self.terms = self.dir / "terms.md"
        self.terms.write_text(TERMS, encoding="utf-8")

    def test_human_output(self):
        p = run(["--terms", str(self.terms)], "一行目\n新しい枝です\n")
        self.assertEqual((p.returncode, p.stdout.decode()), (1, "2:4: 「枝」→「ブランチ」: 新しい枝です\n"))

    def test_cannot_decide(self):
        empty = self.dir / "empty.md"
        empty.write_text("# 項目が無い\n", encoding="utf-8")
        for name, args, text in [
            ("missing list", ["--terms", str(self.dir / "none.md")], "枝"),
            ("list is a directory", ["--terms", str(self.dir)], "枝"),
            ("list without items", ["--terms", str(empty)], "枝"),
            ("input not UTF-8", ["--terms", str(self.terms)], b"\xff\xfe"),
            ("no arguments", [], "枝"),
        ]:
            with self.subTest(name):
                p = run(args, text)
                self.assertEqual((p.returncode, p.stdout), (2, b""))
                self.assertTrue(p.stderr)

    def test_missing_dictionary(self):
        # A sudachipy without its dictionary, found first on the path.
        (self.dir / "sudachipy.py").write_text("class SplitMode: C = 0\ndef Dictionary(**_): raise RuntimeError('no dictionary')\n")
        code = f"import sys; sys.path.insert(0, {str(self.dir)!r}); from term_check.cli import main; sys.exit(main())"
        import subprocess
        import sys

        p = subprocess.run([sys.executable, "-c", code, "--terms", str(self.terms)], input="枝".encode(), capture_output=True)
        self.assertEqual(p.returncode, 2, p.stderr.decode())


if __name__ == "__main__":
    unittest.main()
