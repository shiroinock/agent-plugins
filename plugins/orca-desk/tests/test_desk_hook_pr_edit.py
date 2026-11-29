"""desk-hook.py の gh pr edit の判定(と、同じ出し先の確かめ方を使う gh pr create)の試験。

repo のルートで `python3 -m unittest discover -s plugins/orca-desk/tests -v`。
hook を本物と同じく標準入力に PreToolUse の出来事を渡して流す。状態ディレクトリは一時の場所に向け、
リポジトリの情報は repo-cache.json に先に入れておく。gh は、いつも失敗する偽物に差し替える
(控えに無いリポジトリは確かめられない扱いになる。外には出ない)。
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "hooks", "desk-hook.py")
MINE = "https://github.com/me/mine.git"

# 試すコマンドと、流す場所(下の REPOS の名前)。
PASS = [
    ('gh pr edit 3 --title "新しいタイトル"', "mine"),
    ("gh pr edit 3 -t 'x' -b 'y'", "mine"),
    ("gh pr edit --body-file /tmp/body.md", "mine"),
    ("gh pr edit 3 -F - <<'EOF'\n本文 --add-label x\nEOF", "mine"),
    ("gh pr edit 3 --title=x --body=y", "mine"),
    ("gh pr edit 3 -tx -Fbody.md", "mine"),
    ("gh pr edit 3 --body '--add-label は本文の中の文字'", "mine"),
    ("gh pr edit 3 -R me/mine --title x", "mine"),
    ("gh -R me/mine pr edit 3 --title x", "mine"),
    ("gh pr edit 3 --repo=me/mine -b x", "mine"),
    ("gh pr edit 3 -Rme/mine -b x", "mine"),
    ("gh pr edit 3 --repo https://github.com/me/mine -b x", "mine"),
    ("gh pr edit 3 -R github.com/me/mine --title x", "mine"),
    ("gh pr edit https://github.com/me/mine/pull/3 --title x", "mine"),
    ("cd ../mine && gh pr edit 3 --title x 2>&1", "forked"),
    ("gh pr edit shiroinock/butterflyfish --title x", "mine"),  # / を含むブランチ名は URL と見ない
    ("gh pr edit 3 --title x", "base"),  # set-default が origin(自分のリポジトリ)を指す
    ("gh pr create --title x --body y", "mine"),
    ("export GIT_DIR=/tmp/x.git; make test", "mine"),  # git・gh を流さなければ環境変数は見ない
]

# 断って上げるもの。3つ目は理由の文に入るはずの言葉。
REFUSE = [
    # タイトルと本文のほかの引数
    ("gh pr edit 3 --add-label マージ予約", "mine", "--add-label"),
    ("gh pr edit 3 --title x --remove-label マージ予約", "mine", "--remove-label"),
    ("gh pr edit 3 --base develop", "mine", "--base"),
    ("gh pr edit 3 -B develop", "mine", "-B"),
    ("gh pr edit 3 --add-reviewer someone -t x", "mine", "--add-reviewer"),
    ("gh pr edit 3 --add-assignee @me", "mine", "--add-assignee"),
    ("gh pr edit 3 -m v1 -b x", "mine", "-m"),
    ("gh pr edit 3 --milestone=v1", "mine", "--milestone"),
    ("gh pr edit 3 --add-project p", "mine", "--add-project"),
    ("gh pr edit 3 --title x --body y --add-label z", "mine", "--add-label"),
    ("gh pr edit 3 4 --title x", "mine", "2つ以上"),
    # -R・URL で他人のリポジトリ・フォーク・確かめられないもの・別のホスト
    ("gh pr edit 3 -R other/theirs --title x", "mine", ""),
    ("gh -R other/theirs pr edit 3 --title x", "mine", ""),
    ("gh pr edit 3 --repo=other/theirs --title x", "mine", ""),
    ("gh pr edit 3 -Rother/theirs --title x", "mine", ""),
    ("gh pr edit 3 -R me/forked --title x", "mine", ""),
    ("gh pr edit 3 -R me/unknown --title x", "mine", ""),
    ("gh pr edit 3 -R ghe.example.com/me/mine --title x", "mine", ""),
    ("gh pr edit 3 --repo=https://ghe.example.com/me/mine --title x", "mine", ""),
    ("gh pr edit 3 --repo=https://evil.example/github.com/me/mine --title x", "mine", ""),
    ("gh pr edit https://github.com/other/theirs/pull/3 --title x", "mine", ""),
    ("gh pr edit https://github.com/other/theirs/pull/3 -R me/mine --title x", "mine", ""),
    ("gh pr edit https://example.com/me/mine/pull/3 --title x", "mine", ""),
    ("gh pr edit http://github.com/other/theirs/pull/3/files --title x", "mine", ""),
    ("gh pr create -R other/theirs --title x --body y", "mine", ""),
    ("gh pr create -R ghe.example.com/me/mine --title x --body y", "mine", ""),
    # -R も URL も無いとき、gh が選びうるリポジトリ(全部のリモート・set-default)を全部見る
    ("gh pr edit 3 --title x", "forked", ""),
    ("cd ../forked && gh pr edit 3 --title x", "mine", ""),
    ("gh pr edit 3 --title x", "multi", ""),  # upstream が他人のリポジトリ
    ("gh pr create --title x --body y", "multi", ""),
    ("gh pr edit 3 --title x", "resolved", ""),  # gh repo set-default other/theirs
    ("gh pr edit 3 --title x", "lookalike", ""),  # github.com に似た別のホスト
    ("gh pr edit 3 --title x", "noremote", ""),
    ("gh pr edit 3 -t -Rme/mine", "multi", ""),  # -R に見えるがタイトルの値
    ("gh pr create -t -Rme/mine -b y", "multi", ""),
    # 出し先を変える環境変数
    ("GH_REPO=other/theirs gh pr edit 3 -t x", "mine", "GH_REPO"),
    ("export GH_REPO=other/theirs && gh pr edit 3 --title x", "mine", "GH_REPO"),
    ("export GH_HOST=ghe.example.com; gh pr create --title x --body y", "mine", "GH_HOST"),
    ("GH_REPO=other/theirs; export GH_REPO; gh pr edit 3 -t x", "mine", "GH_REPO"),
    ("set -a; GH_REPO=other/theirs; gh pr edit 3 -t x", "mine", "GH_REPO"),
    ("GIT_DIR=/tmp/x.git git push origin feature", "mine", "GIT_DIR"),
    # これまでどおりのもの
    ("echo 'gh pr edit 3 --add-label x' | bash", "mine", "標準入力"),
    ("gh pr comment 3 --body x", "mine", ""),
    ("gh pr merge 3", "mine", "マージしない"),
]

REPOS = {
    "mine": ({"origin": MINE}, None),
    "forked": ({"origin": "git@github.com:me/forked.git"}, None),
    "multi": ({"origin": MINE, "upstream": "https://github.com/other/theirs.git"}, None),
    "resolved": ({"origin": MINE}, "other/theirs"),
    "base": ({"origin": MINE}, "base"),
    "lookalike": ({"origin": "https://notgithub.com/me/mine.git"}, None),
    "noremote": ({}, None),
}


class HookCase(unittest.TestCase):
    """偽のリポジトリと状態ディレクトリを用意し、hook を流す。試験は持たない(ほかの試験からも使う)。"""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = os.path.realpath(cls.tmp.name)
        cls.state = os.path.join(root, "state")
        cls.bin = os.path.join(root, "bin")
        ws = os.path.join(root, "ws")
        for d in (cls.state, cls.bin):
            os.makedirs(d)
        with open(os.path.join(cls.bin, "gh"), "w") as f:
            f.write("#!/bin/sh\nexit 1\n")
        os.chmod(os.path.join(cls.bin, "gh"), 0o755)
        for name, (remotes, resolved) in REPOS.items():
            path = os.path.join(ws, name)
            subprocess.run(["git", "init", "-q", path], check=True)
            for remote, url in remotes.items():
                subprocess.run(["git", "-C", path, "remote", "add", remote, url], check=True)
            if resolved:
                subprocess.run(["git", "-C", path, "config", "remote.origin.gh-resolved", resolved], check=True)
        cls.ws = ws
        with open(os.path.join(cls.state, "config.json"), "w") as f:
            json.dump({"owner": "me", "taskRoots": [ws]}, f)
        later = time.time() + 10 ** 6
        with open(os.path.join(cls.state, "repo-cache.json"), "w") as f:
            json.dump({repo: {"fork": fork, "default": "main", "at": later}
                       for repo, fork in (("me/mine", False), ("me/forked", True), ("other/theirs", False))}, f)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def hook(self, command, where):
        cwd = os.path.join(self.ws, where)
        ev = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "session_id": "s-test",
              "cwd": cwd, "tool_input": {"command": command}}
        env = {k: v for k, v in os.environ.items() if not k.startswith(("ORCA_", "GH_"))}
        env.update(ORCA_DESK_STATE=self.state, ORCA_DESK_ROLE="task", PATH=self.bin + os.pathsep + env["PATH"])
        r = subprocess.run([sys.executable, HOOK], input=json.dumps(ev), capture_output=True, text=True,
                           env=env, cwd=cwd, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)["hookSpecificOutput"]["permissionDecisionReason"] if r.stdout.strip() else None


class PrEditTest(HookCase):

    def test_pass(self):
        for command, where in PASS:
            with self.subTest(command=command, where=where):
                self.assertIsNone(self.hook(command, where))

    def test_refuse(self):
        for command, where, word in REFUSE:
            with self.subTest(command=command, where=where):
                why = self.hook(command, where)
                self.assertIsNotNone(why)
                self.assertIn(word, why)


if __name__ == "__main__":
    unittest.main()
