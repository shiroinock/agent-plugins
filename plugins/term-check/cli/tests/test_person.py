"""`--person`. Needs spaCy and its Japanese model, which only the term-check-person package has."""

import importlib.util
import json
import unittest

from helpers import run

HAS_MODEL = importlib.util.find_spec("spacy") is not None and importlib.util.find_spec("ja_core_news_sm") is not None


def person(text):
    p = run(["--person", "--json"], text)
    return [(f["subject"], f["predicate"]) for f in json.loads(p.stdout)["findings"]], p.returncode


@unittest.skipUnless(HAS_MODEL, "spaCy or its Japanese model is not installed")
class Person(unittest.TestCase):
    def test_listed(self):
        for text, pair in [
            ("テストが間違いに気付きます", ("テスト", "気付く")),
            ("スクリプトが古い設定を嫌がります", ("スクリプト", "嫌がる")),
        ]:
            with self.subTest(text):
                self.assertEqual(person(text), ([pair], 1))

    def test_not_listed(self):
        for text in [
            "サーバーがエラーを返します",
            "アプリは、私が頼んだとおりに動きました",
            "私が気付きました",
            "担当者が悩んでいます",
            "バグが嫌われています",
            "`テストが間違いに気付きます` は例です",
            "テストが間違いに気付いた箇所を直しました",
        ]:
            with self.subTest(text):
                self.assertEqual(person(text), ([], 0))

    def test_long_lines(self):
        code = "```\n" + "x" * 60_000 + "\n```\n"
        long = "設定を読みます。" * 5_000
        self.assertEqual(person("テストが間違いに気付きます\n" + code), ([("テスト", "気付く")], 1))
        self.assertEqual(person(long + "テストが間違いに気付きます"), ([("テスト", "気付く")], 1))

    def test_reason(self):
        finding = json.loads(run(["--person", "--json"], "一行目\nテストが間違いに気付きます").stdout)["findings"][0]
        self.assertIn("気付く", finding["reason"])
        self.assertEqual((finding["start"], finding["end"]), (4, 15))


@unittest.skipIf(HAS_MODEL, "the model is installed")
class WithoutModel(unittest.TestCase):
    def test_cannot_decide(self):
        p = run(["--person"], "テストが間違いに気付きます")
        self.assertEqual(p.returncode, 2)
        self.assertIn("term-check-person", p.stderr.decode())


if __name__ == "__main__":
    unittest.main()
