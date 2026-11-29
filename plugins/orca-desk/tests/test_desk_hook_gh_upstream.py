"""desk-hook.py の、gh-upstream(gh の OAuth のログインで流す、dotfiles の明示のコマンド)の判定の試験。

repo のルートで `python3 -m unittest discover -s plugins/orca-desk/tests -v`。
gh-upstream は gh と同じに判定する:先頭の語でも、nix shell・ghtkn exec などの包みの中でも、
シェルに渡した文字列の中でも。読むだけは通し、書き込みは出し先のリポジトリで判定し、マージは断る。
"""
import unittest

from test_desk_hook_pr_edit import HookCase

PASS = [
    "gh-upstream pr view 3",
    "gh-upstream pr checks 3",
    "gh-upstream issue list",
    "/etc/profiles/per-user/me/bin/gh-upstream pr view 3",
    "timeout 60 gh-upstream pr view 3",
    "ghtkn exec -- gh-upstream pr view 3",
    "nix shell nixpkgs#gh -c gh-upstream pr view 3",
    "gh-upstream pr create --title x --body y",
    "gh-upstream pr edit 3 --title x",
]

REFUSE = [
    ("gh-upstream pr merge 3", "マージしない"),
    ("gh-upstream issue create --title x", "gh issue"),
    ("gh-upstream pr create -R other/theirs --title x --body y", "自分のリポジトリ"),
    ("gh-upstream pr edit 3 --add-label マージ予約", "--add-label"),
    ("gh-upstream api -X POST repos/other/theirs/issues", "gh api"),
    ("/etc/profiles/per-user/me/bin/gh-upstream pr merge 3", "マージしない"),
    ("timeout 60 gh-upstream issue create", "gh issue"),
    ("ghtkn exec -e GH_TOKEN -- gh-upstream pr merge 3", "マージしない"),
    ("nix shell nixpkgs#gh -c gh-upstream issue create", "gh issue"),
    ("npx gh-upstream issue create", "gh issue"),
    ("echo $(gh-upstream issue create)", "gh issue"),
    ("bash -c 'gh-upstream pr merge 3'", "マージしない"),
    ("echo 'gh-upstream issue create' | bash", "標準入力"),
    ("echo 3 | xargs gh-upstream pr merge", "シェル"),
    ("GH_REPO=other/theirs gh-upstream pr view 3", "GH_REPO"),
    ("ghtkn exec gh-upstream pr view 3", "包み"),
]


class GhUpstreamTest(HookCase):
    def test_pass(self):
        for command in PASS:
            with self.subTest(command=command):
                self.assertIsNone(self.hook(command, "mine"))

    def test_refuse(self):
        for command, word in REFUSE:
            with self.subTest(command=command):
                why = self.hook(command, "mine")
                self.assertIsNotNone(why)
                self.assertIn(word, why)


if __name__ == "__main__":
    unittest.main()
