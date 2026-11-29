"""desk-hook.py の、gh-upstream(gh の OAuth のログインで流す、dotfiles の明示のコマンド)の判定の試験。

repo のルートで `python3 -m unittest discover -s plugins/orca-desk/tests -v`。
gh-upstream は gh と同じに判定する:先頭の語でも、nix shell・ghtkn exec などの包みの中でも、
シェルに渡した文字列の中でも。読むだけは通し、書き込みは出し先のリポジトリで判定し、マージは断る。
"""
import json
import os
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


class ApprovalTokenTest(HookCase):
    """控えで通すとき、承認したものと違うトークン(gh-upstream・ghtkn exec の app・GH_TOKEN=)で流すのは別と見る。"""

    def approve(self, command):
        d = os.path.join(self.state, "approvals")
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, "a1.json")
        with open(path, "w") as f:
            json.dump({"id": "a1", "worktree": os.path.join(self.ws, "mine"), "command": command,
                       "approvedBy": "user"}, f)
        self.addCleanup(lambda: os.path.exists(path) and os.remove(path))

    def test_differs(self):
        cases = [
            ("gh issue create --title x", "gh-upstream issue create --title x"),
            ("gh-upstream issue create --title x", "gh issue create --title x"),
            ("ghtkn exec -e GH_TOKEN:a/read -- gh issue create --title x",
             "ghtkn exec -e GH_TOKEN:a/write -- gh issue create --title x"),
            ("ghtkn exec -- gh issue create --title x", "gh issue create --title x"),
            ("gh issue create --title x", "GH_TOKEN=$(ghtkn get a/write) gh issue create --title x"),
            ("gh issue create --title x", "GH_CONFIG_DIR=/tmp/oauth gh issue create --title x"),
            ("gh issue create --title x", "env GH_CONFIG_DIR=/tmp/oauth gh issue create --title x"),
            # #39 のレビュー:値の違い(app・トークンの出どころ・ログインの場所)
            ("GH_TOKEN=$(ghtkn get a/read) gh issue create --title x",
             "GH_TOKEN=$(ghtkn get b/write) gh issue create --title x"),
            ("GH_TOKEN=$(ghtkn get a/write) gh issue create --title x",
             "GH_TOKEN=$(cat ~/oauth-token) gh issue create --title x"),
            ("GH_TOKEN=$(ghtkn get a/write) gh issue create --title x", "GH_TOKEN=$OAUTH gh issue create --title x"),
            ("GH_CONFIG_DIR=/tmp/a gh issue create --title x", "GH_CONFIG_DIR=/tmp/b gh issue create --title x"),
            # #39 のレビュー:ghtkn のほかの包みで、別の環境やトークンを入れる
            ("gh issue create --title x", "op run -- gh issue create --title x"),
            ("op run --env-file=a.env -- gh issue create --title x", "op run --env-file=b.env -- gh issue create --title x"),
            ("gh issue create --title x", "mise x -- gh issue create --title x"),
            # #39 のレビュー(7回目):途中で返す形でも、外した包みを比べる
            ("env -vC ../x gh issue create --title x", "op run -- env -vC ../x gh issue create --title x"),
            ("env --split-s=x gh issue create", "ghtkn exec -- env --split-s=x gh issue create"),
        ]
        for approved, command in cases:
            with self.subTest(approved=approved, command=command):
                self.approve(approved)
                self.assertIsNotNone(self.hook(command, "mine"))
                self.assertIsNone(self.hook(approved, "mine"))  # 承認したそのものは通り、控えは消える
                self.assertIsNotNone(self.hook(approved, "mine"))

    def test_same(self):
        for command in ("gh-upstream issue create --title x",
                        "ghtkn exec -- gh issue create --title x"):
            with self.subTest(command=command):
                self.approve(command)
                self.assertIsNone(self.hook("cd . && " + command + " 2>&1", "mine"))
        # 環境変数を触るもの(ghtkn exec -e も含む)は、末尾のリダイレクトのほかは字面で比べる
        for command in ("GH_CONFIG_DIR=/tmp/oauth gh issue create --title x",
                        "GH_TOKEN=$(ghtkn get a/write) gh issue create --title x",
                        "ghtkn exec -e GH_TOKEN:a/write -- gh issue create --title x"):
            with self.subTest(command=command):
                self.approve(command)
                self.assertIsNone(self.hook(command + " 2>&1", "mine"))


if __name__ == "__main__":
    unittest.main()
