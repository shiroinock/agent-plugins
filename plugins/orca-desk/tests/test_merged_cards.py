"""bin/merged-cards の試験。

流し方(repo のルートで): python3 -m unittest discover -s plugins/orca-desk/tests -v

本物のボード・状態ディレクトリ・束ね役には触れない。状態ディレクトリは ORCA_DESK_STATE で一時の場所に向け、
ボードは --ps-file で偽の出力を渡し、send は ORCA_CLI_COMMAND で差し替えた偽の orca で受ける。
"""
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "bin", "merged-cards")
COORD = "ctx_coordinator"
TASK_ROOT = "/orca-desk-test/workspaces"
DESK_DIR = "/orca-desk-test/desk"

# 受けた引数を1行1件の JSON で記録する偽の orca。FAKE_ORCA_FAIL の文字列を含む send は失敗させる
FAKE_ORCA = textwrap.dedent(f"""\
    #!{sys.executable}
    import json, os, sys
    with open(os.environ["FAKE_ORCA_LOG"], "a") as f:
        f.write(json.dumps(sys.argv[1:]) + "\\n")
    fail = os.environ.get("FAKE_ORCA_FAIL")
    if fail and any(fail in a for a in sys.argv[1:]):
        print("送れない(試し)", file=sys.stderr)
        sys.exit(1)
    print("messageId=msg_fake")
    """)

NASTY = "a'b\"c $(touch PWNED1) `touch PWNED2` d\ne; touch PWNED3"


def card(name, number, status="in-review", state="merged", parent=True, path=None, url=None):
    return {
        "path": path or f"{TASK_ROOT}/x/{name.splitlines()[0][:8] or 'w'}-{number}",
        "displayName": name,
        "workspaceStatus": status,
        "linkedPR": {"number": number, "state": state, "title": name,
                     "url": url or f"https://github.com/o/x/pull/{number}"},
        "parentWorktreeId": f"repo::{DESK_DIR}" if parent else None,
    }


class MergedCardsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = self.tmp.name
        self.state = os.path.join(t, "state")
        os.makedirs(self.state)
        for name, value in (("config.json", {"owner": "o", "taskRoots": [TASK_ROOT]}),
                            ("roles.json", {DESK_DIR: "coordinator"}),
                            ("desk.json", {"coordinator": COORD})):
            with open(os.path.join(self.state, name), "w") as f:
                json.dump(value, f)
        self.orca = os.path.join(t, "fake-orca")
        with open(self.orca, "w") as f:
            f.write(FAKE_ORCA)
        os.chmod(self.orca, 0o755)
        self.log = os.path.join(t, "orca.log")
        self.ps = os.path.join(t, "ps.json")
        self.cwd = os.path.join(t, "cwd")
        os.makedirs(self.cwd)

    def tearDown(self):
        self.tmp.cleanup()

    def board(self, *cards):
        with open(self.ps, "w") as f:
            json.dump({"ok": True, "result": {"worktrees": list(cards)}}, f)

    def run_mc(self, *args, fail=None):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("ORCA_", "FAKE_ORCA"))}
        env.update(ORCA_DESK_STATE=self.state, ORCA_CLI_COMMAND=self.orca, FAKE_ORCA_LOG=self.log)
        if fail:
            env["FAKE_ORCA_FAIL"] = fail
        return subprocess.run([sys.executable, "-I", SCRIPT, "--ps-file", self.ps, *args],
                              capture_output=True, text=True, env=env, cwd=self.cwd)

    def sends(self):
        try:
            with open(self.log) as f:
                return [json.loads(line) for line in f]
        except OSError:
            return []

    def notified(self):
        try:
            with open(os.path.join(self.state, "notified-merges.json")) as f:
                return json.load(f)
        except OSError:
            return {}

    @staticmethod
    def opt(argv, name):
        return argv[argv.index(name) + 1]

    def test_hit_sends_and_marks(self):
        self.board(card("x: A", 15), card("x: done", 3, status="completed"),
                   card("x: open", 4, state="open"),
                   card("outside", 9, parent=False, path="/elsewhere/repo"),
                   card("desk", 1, path=DESK_DIR, parent=False))
        r = self.run_mc("--notify")
        self.assertEqual(r.returncode, 0, r.stderr)
        sends = self.sends()
        self.assertEqual(len(sends), 1)
        argv = sends[0]
        self.assertEqual(argv[:2], ["orchestration", "send"])
        self.assertEqual(self.opt(argv, "--to"), f"dispatch:{COORD}")
        self.assertEqual(self.opt(argv, "--type"), "status")
        self.assertEqual(self.opt(argv, "--subject"), "PR #15 がマージされた(x: A)")
        self.assertIn("https://github.com/o/x/pull/15", self.opt(argv, "--body"))
        self.assertEqual(list(self.notified()), [f"{TASK_ROOT}/x/x: A-15#15"])

    def test_parent_outside_task_roots_hits(self):
        self.board(card("B", 7, path="/somewhere/else"))
        self.assertEqual(self.run_mc("--notify").returncode, 0)
        self.assertEqual(len(self.sends()), 1)

    def test_no_hit(self):
        self.board(card("x: done", 3, status="completed"), card("x: open", 4, state="open"),
                   card("outside", 9, parent=False, path="/elsewhere/repo"))
        r = self.run_mc("--notify")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.sends(), [])
        self.assertEqual(self.run_mc().returncode, 1)  # 前の確かめは当たりなしで 1

    def test_already_notified_is_not_resent(self):
        self.board(card("x: A", 15))
        self.assertEqual(self.run_mc().returncode, 0)  # 前の確かめは当たりありで 0
        self.run_mc("--notify")
        self.assertEqual(self.run_mc().returncode, 1)  # 知らせ済みなら前の確かめは 1
        r = self.run_mc("--notify")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self.sends()), 1)

    def test_completed_drops_record(self):
        self.board(card("x: A", 15))
        self.run_mc("--notify")
        self.board(card("x: A", 15, status="completed"))
        self.run_mc("--notify")
        self.assertEqual(self.notified(), {})

    def test_send_failure_is_not_marked_and_retried(self):
        self.board(card("x: A", 15), card("x: B", 16))
        r = self.run_mc("--notify", fail="x: B")
        self.assertEqual(r.returncode, 3)
        self.assertEqual(list(self.notified()), [f"{TASK_ROOT}/x/x: A-15#15"])
        r = self.run_mc("--notify")  # 次の回は送れなかったものだけ送り直す
        self.assertEqual(r.returncode, 0, r.stderr)
        subjects = [self.opt(a, "--subject") for a in self.sends()]
        self.assertEqual(subjects, ["PR #15 がマージされた(x: A)", "PR #16 がマージされた(x: B)",
                                    "PR #16 がマージされた(x: B)"])
        self.assertEqual(len(self.notified()), 2)

    def test_hostile_names_pass_through_intact(self):
        url = "https://github.com/o/x/pull/21?q=$(touch PWNED4)`touch PWNED5`'\""
        self.board(card(NASTY, 21, path=f"{TASK_ROOT}/x/{NASTY}", url=url))
        r = self.run_mc("--notify")
        self.assertEqual(r.returncode, 0, r.stderr)
        sends = self.sends()
        self.assertEqual(len(sends), 1)
        argv = sends[0]
        self.assertEqual(len(argv), 10)  # orchestration send と --to・--type・--subject・--body の値だけ
        self.assertEqual(self.opt(argv, "--subject"), f"PR #21 がマージされた({NASTY})")
        body = self.opt(argv, "--body")
        self.assertIn(f"PR #21 がマージされた({NASTY})", body)
        self.assertIn(url, body)
        self.assertEqual(os.listdir(self.cwd), [])  # $()・バッククォート・; のコマンドは流れていない
        self.assertFalse(any(n.startswith("PWNED") for n in os.listdir(self.tmp.name)))
        # 前の確かめの JSON 出力でも崩れない
        os.remove(os.path.join(self.state, "notified-merges.json"))
        out = self.run_mc().stdout.splitlines()
        self.assertEqual(len(out), 1)
        self.assertEqual(json.loads(out[0])["message"], f"PR #21 がマージされた({NASTY})")

    def test_no_coordinator_fails(self):
        with open(os.path.join(self.state, "desk.json"), "w") as f:
            json.dump({}, f)
        self.board(card("x: A", 15))
        self.assertEqual(self.run_mc("--notify").returncode, 2)
        self.assertEqual(self.sends(), [])

    def test_orca_missing_fails_without_marking(self):
        self.board(card("x: A", 15))
        env = {k: v for k, v in os.environ.items() if not k.startswith("ORCA_")}
        env.update(ORCA_DESK_STATE=self.state, PATH="/nonexistent")
        r = subprocess.run([sys.executable, "-I", SCRIPT, "--ps-file", self.ps, "--notify"],
                           capture_output=True, text=True, env=env, cwd=self.cwd)
        self.assertEqual(r.returncode, 2)
        self.assertEqual(self.notified(), {})


if __name__ == "__main__":
    unittest.main()
