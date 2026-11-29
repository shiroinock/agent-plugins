"""desk-hook.py の gh pr edit の判定の試験。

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


class PrEditTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = os.path.realpath(cls.tmp.name)
        cls.state = os.path.join(root, "state")
        os.makedirs(cls.state)
        cls.bin = os.path.join(root, "bin")
        os.makedirs(cls.bin)
        with open(os.path.join(cls.bin, "gh"), "w") as f:
            f.write("#!/bin/sh\nexit 1\n")
        os.chmod(os.path.join(cls.bin, "gh"), 0o755)
        ws = os.path.join(root, "ws")
        cls.repo = os.path.join(ws, "mine")
        os.makedirs(cls.repo)
        subprocess.run(["git", "init", "-q", cls.repo], check=True)
        subprocess.run(["git", "-C", cls.repo, "remote", "add", "origin", "https://github.com/me/mine.git"], check=True)
        cls.fork = os.path.join(ws, "forked")
        os.makedirs(cls.fork)
        subprocess.run(["git", "init", "-q", cls.fork], check=True)
        subprocess.run(["git", "-C", cls.fork, "remote", "add", "origin", "git@github.com:me/forked.git"], check=True)
        with open(os.path.join(cls.state, "config.json"), "w") as f:
            json.dump({"owner": "me", "taskRoots": [ws]}, f)
        now = time.time()
        with open(os.path.join(cls.state, "repo-cache.json"), "w") as f:
            json.dump({"me/mine": {"fork": False, "default": "main", "at": now + 10 ** 6},
                       "me/forked": {"fork": True, "default": "main", "at": now + 10 ** 6},
                       "other/theirs": {"fork": False, "default": "main", "at": now + 10 ** 6}}, f)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def hook(self, command, cwd=None):
        ev = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "session_id": "s-test",
              "cwd": cwd or self.repo, "tool_input": {"command": command}}
        env = {k: v for k, v in os.environ.items() if not k.startswith(("ORCA_", "GH_"))}
        env.update(ORCA_DESK_STATE=self.state, ORCA_DESK_ROLE="task", PATH=self.bin + os.pathsep + env["PATH"])
        r = subprocess.run([sys.executable, HOOK], input=json.dumps(ev), capture_output=True, text=True,
                           env=env, cwd=cwd or self.repo, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)["hookSpecificOutput"]["permissionDecisionReason"] if r.stdout.strip() else None

    def test_pass(self):
        for command in [
            'gh pr edit 3 --title "新しいタイトル"',
            "gh pr edit 3 -t 'x' -b 'y'",
            "gh pr edit --body-file /tmp/body.md",
            "gh pr edit 3 -F - <<'EOF'\n本文 --add-label x\nEOF",
            "gh pr edit 3 --title=x --body=y",
            "gh pr edit 3 -tx -Fbody.md",
            "gh pr edit 3 --body '--add-label は本文の中の文字'",
            "gh pr edit 3 -R me/mine --title x",
            "gh -R me/mine pr edit 3 --title x",
            "gh pr edit 3 --repo=me/mine -b x",
            "gh pr edit 3 -Rme/mine -b x",
            "gh pr edit 3 --repo https://github.com/me/mine -b x",
            "gh pr edit https://github.com/me/mine/pull/3 --title x",
            "cd ../mine && gh pr edit 3 --title x 2>&1",
            "gh pr edit shiroinock/butterflyfish --title x",  # / を含むブランチ名は URL と見ない
        ]:
            with self.subTest(command=command):
                self.assertIsNone(self.hook(command))

    def test_refuse_other_args(self):
        for command, flag in [
            ("gh pr edit 3 --add-label マージ予約", "--add-label"),
            ("gh pr edit 3 --title x --remove-label マージ予約", "--remove-label"),
            ("gh pr edit 3 --base develop", "--base"),
            ("gh pr edit 3 -B develop", "-B"),
            ("gh pr edit 3 --add-reviewer someone -t x", "--add-reviewer"),
            ("gh pr edit 3 --add-assignee @me", "--add-assignee"),
            ("gh pr edit 3 -m v1 -b x", "-m"),
            ("gh pr edit 3 --milestone=v1", "--milestone"),
            ("gh pr edit 3 --add-project p", "--add-project"),
            ("gh pr edit 3 --title x --body y --add-label z", "--add-label"),
        ]:
            with self.subTest(command=command):
                why = self.hook(command)
                self.assertIsNotNone(why)
                self.assertIn(flag, why)
                self.assertIn("束ね役に ask", why)

    def test_refuse_other_repos(self):
        for command, cwd in [
            ("gh pr edit 3 -R other/theirs --title x", None),
            ("gh -R other/theirs pr edit 3 --title x", None),
            ("gh pr edit 3 --repo=other/theirs --title x", None),
            ("gh pr edit 3 -Rother/theirs --title x", None),
            ("gh pr edit 3 -R me/forked --title x", None),
            ("gh pr edit 3 -R me/unknown --title x", None),  # 確かめられないものも断る
            ("gh pr edit https://github.com/other/theirs/pull/3 --title x", None),
            ("gh pr edit https://github.com/other/theirs/pull/3 -R me/mine --title x", None),
            ("gh pr edit https://example.com/me/mine/pull/3 --title x", None),
            ("gh pr edit http://github.com/other/theirs/pull/3/files --title x", None),
            ("gh pr edit 3 --title x", self.fork),
            ("cd ../forked && gh pr edit 3 --title x", None),
        ]:
            with self.subTest(command=command, cwd=cwd):
                why = self.hook(command, cwd)
                self.assertIsNotNone(why)
                self.assertIn("束ね役に ask", why)

    def test_refuse_two_picks(self):
        self.assertIn("2つ以上", self.hook("gh pr edit 3 4 --title x"))

    def test_pr_create_unchanged(self):
        self.assertIsNone(self.hook("gh pr create --title x --body y"))
        self.assertIsNotNone(self.hook("gh pr create -R other/theirs --title x --body y"))
        self.assertIsNotNone(self.hook("gh pr comment 3 --body x"))
        self.assertIn("マージしない", self.hook("gh pr merge 3"))


if __name__ == "__main__":
    unittest.main()
