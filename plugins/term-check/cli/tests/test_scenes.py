"""The sentences the owner of the tool decided on, one by one."""

import unittest

from helpers import check, words

STOP = [
    ("直しを push しました", "直し"),
    ("担当に伝えました", "担当"),
    ("リードに頼みました", "リード"),
    ("新しい版に入れ替えました", "版"),
    ("新しい口を足しました", "口"),
    ("枝を切りました", "枝"),
    ("置き場を決めました", "置き場"),
    ("許しを得ました", "許し"),
    ("写しを取りました", "写し"),
    ("主な穴がふさがります", "穴"),
]
PASS = [
    "Terrier.app の入れ直しが必要です",
    "やり直しを頼み、見直しました",
    "書き直して、作り直しました",
    "担当者に聞きます",
    "この仕事を担当します",
    "タスクリードに頼みました",
    "リードタイムを測ります",
    "ミスリードでした",
    "出版社の初版です",
    "バージョンを上げました",
    "入口と人口の話です",
    "窓口は閉まっています",
    "口頭で伝えました",
    "置き場所を決めました",
    "許してください",
    "写真を写しました",
    "『かぎかっこ』で引用した言葉:「穴」という言葉は使いません",
    "`直し` はコードの中です",
    "> 直しを push しました",
    "https://example.com/担当/版 を見てください",
]


class Scenes(unittest.TestCase):
    def test_stop(self):
        for text, word in STOP:
            with self.subTest(text):
                findings, code = check(text)
                self.assertEqual([f["term"] for f in findings], [word])
                self.assertEqual(code, 1)

    def test_pass(self):
        for text in PASS:
            with self.subTest(text):
                self.assertEqual(check(text), ([], 0))

    def test_all_at_once(self):
        lines = [t for t, _ in STOP] + PASS
        self.assertEqual(words("\n".join(lines)), [w for _, w in STOP])

    def test_same_result_every_time(self):
        text = "\n".join([t for t, _ in STOP] + PASS)
        first = check(text)
        self.assertEqual([check(text) for _ in range(2)], [first, first])


if __name__ == "__main__":
    unittest.main()
