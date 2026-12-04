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
    ("gh-upstream repo sync me/mine --force", "gh repo sync"),
    ("gh-upstream pr create -R other/theirs --title x --body y", "自分のリポジトリ"),
    ("gh-upstream pr edit 3 --add-label マージ予約", "マージ予約"),
    ("gh-upstream api -X POST repos/other/theirs/pulls -f head=x -f base=main", "自分のリポジトリ"),
    ("/etc/profiles/per-user/me/bin/gh-upstream pr merge 3", "マージしない"),
    ("timeout 60 gh-upstream repo sync me/mine", "gh repo sync"),
    ("ghtkn exec -e GH_TOKEN -- gh-upstream pr merge 3", "マージしない"),
    ("nix shell nixpkgs#gh -c gh-upstream repo sync me/mine", "gh repo sync"),
    ("npx gh-upstream repo sync me/mine", "gh repo sync"),
    ("echo $(gh-upstream repo sync me/mine)", "gh repo sync"),
    ("bash -c 'gh-upstream pr merge 3'", "マージしない"),
    ("echo 'gh-upstream repo sync me/mine' | bash", "gh repo sync"),
    ("echo 3 | xargs gh-upstream pr merge", "マージしない"),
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
            ("gh repo sync me/mine --force", "gh-upstream repo sync me/mine --force"),
            ("gh-upstream repo sync me/mine --force", "gh repo sync me/mine --force"),
            ("ghtkn exec -e GH_TOKEN:a/read -- gh repo sync me/mine --force",
             "ghtkn exec -e GH_TOKEN:a/write -- gh repo sync me/mine --force"),
            ("ghtkn exec -- gh repo sync me/mine --force", "gh repo sync me/mine --force"),
            ("gh repo sync me/mine --force", "GH_TOKEN=$(ghtkn get a/write) gh repo sync me/mine --force"),
            ("gh repo sync me/mine --force", "GH_CONFIG_DIR=/tmp/oauth gh repo sync me/mine --force"),
            ("gh repo sync me/mine --force", "env GH_CONFIG_DIR=/tmp/oauth gh repo sync me/mine --force"),
            # #39 のレビュー:値の違い(app・トークンの出どころ・ログインの場所)
            ("GH_TOKEN=$(ghtkn get a/read) gh repo sync me/mine --force",
             "GH_TOKEN=$(ghtkn get b/write) gh repo sync me/mine --force"),
            ("GH_TOKEN=$(ghtkn get a/write) gh repo sync me/mine --force",
             "GH_TOKEN=$(cat ~/oauth-token) gh repo sync me/mine --force"),
            ("GH_TOKEN=$(ghtkn get a/write) gh repo sync me/mine --force", "GH_TOKEN=$OAUTH gh repo sync me/mine --force"),
            ("GH_CONFIG_DIR=/tmp/a gh repo sync me/mine --force", "GH_CONFIG_DIR=/tmp/b gh repo sync me/mine --force"),
            # #39 のレビュー:ghtkn のほかの包みで、別の環境やトークンを入れる
            ("gh repo sync me/mine --force", "op run -- gh repo sync me/mine --force"),
            ("op run --env-file=a.env -- gh repo sync me/mine --force", "op run --env-file=b.env -- gh repo sync me/mine --force"),
            ("gh repo sync me/mine --force", "mise x -- gh repo sync me/mine --force"),
            ("gh repo sync me/mine --force", "bash -O extglob -c 'gh repo sync me/mine --force'"),
            ("bash -c 'gh repo sync me/mine --force'", "bash --rcfile /dev/null -c 'gh repo sync me/mine --force'"),
        ]
        for approved, command in cases:
            with self.subTest(approved=approved, command=command):
                self.approve(approved)
                self.assertIsNotNone(self.hook(command, "mine"))
                self.assertIsNone(self.hook(approved, "mine"))  # 承認したそのものは通り、控えは消える
                self.assertIsNotNone(self.hook(approved, "mine"))

    def test_same(self):
        for command in ("gh-upstream repo sync me/mine --force",
                        "ghtkn exec -- gh repo sync me/mine --force"):
            with self.subTest(command=command):
                self.approve(command)
                self.assertIsNone(self.hook("cd . && " + command + " 2>&1", "mine"))
        # 環境変数を触るもの(ghtkn exec -e も含む)は、末尾のリダイレクトのほかは字面で比べる
        for command in ("GH_CONFIG_DIR=/tmp/oauth gh repo sync me/mine --force",
                        "GH_TOKEN=$(ghtkn get a/write) gh repo sync me/mine --force",
                        "ghtkn exec -e GH_TOKEN:a/write -- gh repo sync me/mine --force"):
            with self.subTest(command=command):
                self.approve(command)
                self.assertIsNone(self.hook(command + " 2>&1", "mine"))


if __name__ == "__main__":
    unittest.main()
