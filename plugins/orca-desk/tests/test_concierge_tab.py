"""窓口を指名したとき、そのチャットのタブを「窓口」にする試験。

repo のルートで `python3 -m unittest discover -s plugins/orca-desk/tests -v`。
desk-hook.py に PostToolUse の出来事を渡して流す。orca は ORCA_CLI_COMMAND で偽のコマンドに差し替え、
渡った引数を控える。状態ディレクトリは一時の場所。本物のタブには触れない。
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "hooks", "desk-hook.py")
ME = "6d14c425-6b3b-43c2-b323-011a67b6c4ae"
OLD = "11111111-2222-3333-4444-555555555555"
CLAIM = ": orca-desk claim-concierge --run run_1"

# 偽の orca。引数を1行1件の JSON で控える。agent show は FAKE_TITLES({uuid: title})から答え、無ければ places が空
# (閉じたチャット)。FAKE_FAIL が "all" なら全部、"rename" なら chat rename だけ失敗する。FAKE_SLEEP で待つ。
FAKE_ORCA = f'#!{sys.executable}\n' + r'''import json, os, sys, time
args = sys.argv[1:]
with open(os.environ["FAKE_LOG"], "a") as f:
    f.write(json.dumps(args) + "\n")
time.sleep(float(os.environ.get("FAKE_SLEEP", "0")))
fail = os.environ.get("FAKE_FAIL", "")
if fail == "all" or (fail == "rename" and args[:2] == ["chat", "rename"]):
    print(json.dumps({"ok": False, "error": {"code": "x"}})); sys.exit(1)
if args[:2] == ["agent", "show"]:
    sid = args[2].replace("orca_session_id:", "")
    title = json.loads(os.environ.get("FAKE_TITLES", "{}")).get(sid)
    places = [{"orcaSessionId": sid, "kind": "chat", "title": title}] if title is not None else []
    print(json.dumps({"ok": True, "result": {"orcaSessionId": sid, "places": places}}))
else:
    print(json.dumps({"ok": True, "result": {}}))
'''


class ConciergeTabTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = os.path.realpath(self.tmp.name)
        self.state = os.path.join(t, "state")
        self.work = os.path.join(t, "work")
        os.makedirs(self.state)
        os.makedirs(self.work)
        self.orca = os.path.join(t, "fake-orca")
        with open(self.orca, "w") as f:
            f.write(FAKE_ORCA)
        os.chmod(self.orca, 0o755)
        self.log = os.path.join(t, "orca.log")
        self.titles = {}

    def tearDown(self):
        self.tmp.cleanup()

    def claim(self, command=CLAIM, sid="concierge-1", orca_session=ME, orca=True, **fake):
        ev = {"hook_event_name": "PostToolUse", "tool_name": "Bash", "session_id": sid, "cwd": self.work,
              "tool_input": {"command": command}, "tool_response": {"stdout": ""}}
        env = {k: v for k, v in os.environ.items() if not k.startswith(("ORCA_", "CLAUDE_", "FAKE_"))}
        env.update(ORCA_DESK_STATE=self.state, HOME=os.path.realpath(self.tmp.name), PATH="/nonexistent",
                   FAKE_LOG=self.log, FAKE_TITLES=json.dumps(self.titles), **fake)
        if orca:
            env["ORCA_CLI_COMMAND"] = self.orca
        if orca_session:
            env["ORCA_AGENT_SESSION_ID"] = orca_session
        r = subprocess.run([sys.executable, "-I", HOOK], input=json.dumps(ev), capture_output=True,
                           text=True, env=env, cwd=self.work, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def desk(self):
        with open(os.path.join(self.state, "desk.json")) as f:
            return json.load(f)

    def calls(self):
        try:
            with open(self.log) as f:
                return [json.loads(line) for line in f]
        except OSError:
            return []

    def renames(self):
        return [(a[a.index("--session") + 1], a[a.index("--name") + 1]) for a in self.calls()
                if a[:2] == ["chat", "rename"]]

    def reset_log(self):
        if os.path.exists(self.log):
            os.remove(self.log)

    def test_claim_renames_own_tab(self):
        self.titles = {ME: "最初の話題"}
        r = self.claim()
        self.assertIn("窓口にした", r.stdout)
        self.assertEqual(self.renames(), [(ME, "窓口")])
        rename = [a for a in self.calls() if a[:2] == ["chat", "rename"]][0]
        self.assertEqual(rename, ["chat", "rename", "--session", ME, "--name", "窓口", "--json"])
        desk = self.desk()
        self.assertEqual((desk["concierge"], desk["conciergeOrcaSession"], desk["conciergeTitle"]),
                         ("concierge-1", ME, "最初の話題"))

    def test_prefixed_session_id_is_stripped(self):
        self.claim(orca_session=f"orca_session_id:{ME}")
        self.assertEqual(self.renames(), [(ME, "窓口")])

    def test_outside_orca_does_nothing(self):
        r = self.claim(orca_session=None)
        self.assertIn("窓口にした", r.stdout)
        self.assertEqual(self.renames(), [])
        self.assertEqual(self.desk()["concierge"], "concierge-1")
        self.assertIsNone(self.desk()["conciergeOrcaSession"])

    def test_bad_session_id_does_nothing(self):
        self.claim(orca_session="$(touch PWNED)")
        self.assertEqual(self.renames(), [])
        self.assertEqual(self.desk()["concierge"], "concierge-1")

    def test_no_orca_still_claims(self):
        r = self.claim(orca=False)
        self.assertIn("窓口にした", r.stdout)
        self.assertEqual(self.desk()["concierge"], "concierge-1")

    def test_orca_failure_still_claims(self):
        for fail in ("all", "rename"):
            with self.subTest(fail=fail):
                r = self.claim(sid=f"c-{fail}", FAKE_FAIL=fail)
                self.assertIn("窓口にした", r.stdout)
                self.assertEqual(self.desk()["concierge"], f"c-{fail}")

    def test_orca_timeout_still_claims(self):
        r = self.claim(FAKE_SLEEP="7")  # 1回 5 秒で切る
        self.assertIn("窓口にした", r.stdout)
        self.assertEqual(self.desk()["concierge"], "concierge-1")

    def test_refused_claim_does_not_rename(self):
        with open(os.path.join(self.state, "roles.json"), "w") as f:
            json.dump({self.work: "coordinator"}, f)
        r = self.claim()
        self.assertIn("窓口になれない", r.stdout)
        self.assertEqual(self.calls(), [])

    def test_handover_restores_previous_tab(self):
        self.titles = {OLD: "前の話題"}
        self.claim(sid="c-old", orca_session=OLD)
        self.titles = {OLD: "窓口", ME: "新しい話題"}
        self.reset_log()
        self.claim(sid="c-new", orca_session=ME)
        self.assertEqual(self.renames(), [(ME, "窓口"), (OLD, "前の話題")])
        desk = self.desk()
        self.assertEqual((desk["conciergeOrcaSession"], desk["conciergeTitle"]), (ME, "新しい話題"))

    def test_handover_skips_closed_previous_chat(self):
        self.titles = {OLD: "前の話題"}
        self.claim(sid="c-old", orca_session=OLD)
        self.titles = {ME: "新しい話題"}  # OLD は閉じた(places が空)
        self.reset_log()
        self.claim(sid="c-new", orca_session=ME)
        self.assertEqual(self.renames(), [(ME, "窓口")])

    def test_handover_skips_hand_renamed_previous_tab(self):
        self.titles = {OLD: "前の話題"}
        self.claim(sid="c-old", orca_session=OLD)
        self.titles = {OLD: "手で付けた名前", ME: "新しい話題"}
        self.reset_log()
        self.claim(sid="c-new", orca_session=ME)
        self.assertEqual(self.renames(), [(ME, "窓口")])

    def test_handover_outside_orca_restores_previous_tab(self):
        self.titles = {OLD: "前の話題"}
        self.claim(sid="c-old", orca_session=OLD)
        self.titles = {OLD: "窓口"}
        self.reset_log()
        self.claim(sid="c-new", orca_session=None)
        self.assertEqual(self.renames(), [(OLD, "前の話題")])
        self.assertIsNone(self.desk()["conciergeOrcaSession"])

    def test_reclaim_in_same_chat_keeps_original_title(self):
        """束ね役の立て直しなど、同じチャットで指名し直しても、控えた元の名前は「窓口」に上書きされない。"""
        self.titles = {ME: "最初の話題"}
        self.claim(sid="c-1")
        self.titles = {ME: "窓口"}
        self.reset_log()
        self.claim(command=f"{CLAIM} --coordinator ctx_new", sid="c-1")
        self.assertEqual(self.renames(), [(ME, "窓口")])
        self.assertEqual(self.desk()["conciergeTitle"], "最初の話題")
        self.assertNotIn(["agent", "show", ME, "--json"], self.calls())

    def test_already_named_tab_is_not_recorded(self):
        """前の版で手で「窓口」にしたチャットは、元の名前が分からないので控えない(引き継ぎで戻さない)。"""
        self.titles = {ME: "窓口"}
        self.claim(sid="c-1")
        self.assertIsNone(self.desk()["conciergeTitle"])
        self.titles = {ME: "窓口", OLD: "x"}
        self.reset_log()
        self.claim(sid="c-2", orca_session=OLD)
        self.assertEqual(self.renames(), [(OLD, "窓口")])

    def test_clear_keeps_tab(self):
        """/clear で窓口を付け替えても、同じチャットなので名前は変えない(orca を呼ばない)。"""
        self.titles = {ME: "最初の話題"}
        self.claim(sid="c-1")
        self.reset_log()
        env = {k: v for k, v in os.environ.items() if not k.startswith(("ORCA_", "CLAUDE_", "FAKE_"))}
        env.update(ORCA_DESK_STATE=self.state, HOME=os.path.realpath(self.tmp.name), PATH="/nonexistent",
                   FAKE_LOG=self.log, ORCA_CLI_COMMAND=self.orca, ORCA_AGENT_SESSION_ID=ME)
        for ev in ({"hook_event_name": "SessionEnd", "session_id": "c-1", "reason": "clear", "cwd": self.work},
                   {"hook_event_name": "SessionStart", "session_id": "c-2", "source": "clear", "cwd": self.work}):
            r = subprocess.run([sys.executable, "-I", HOOK], input=json.dumps(ev), capture_output=True,
                               text=True, env=env, cwd=self.work, timeout=30)
            self.assertEqual(r.returncode, 0, r.stderr)
        desk = self.desk()
        self.assertEqual((desk["concierge"], desk["conciergeOrcaSession"], desk["conciergeTitle"]),
                         ("c-2", ME, "最初の話題"))
        self.assertEqual(self.renames(), [])


if __name__ == "__main__":
    unittest.main()
