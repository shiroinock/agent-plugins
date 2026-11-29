"""マージの知らせの宛先(束ね役のセッション)の試験。

repo のルートで `python3 -m unittest discover -s plugins/orca-desk/tests -v`。
merged-cards は test_merged_cards の Base(偽の orca・gh、一時の状態ディレクトリ)で流す。
claim-concierge は desk-hook.py に PostToolUse の出来事を渡して流し、一時の状態ディレクトリの desk.json を見る。
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

from test_merged_cards import COORD, Base, card

HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "hooks", "desk-hook.py")
SID = "d6343be8-80b5-4d8d-a80d-e9b1c9528a13"
SID2 = "11111111-2222-3333-4444-555555555555"


def show(session=None, incarnation=None):
    """worker-show --json --full の出力の形(Orca 1.4 のもの)。"""
    effects = [{"kind": "worktree", "action": "reused", "id": "x"}]
    if session:
        effects.append({"kind": "terminal", "role": "agent", "action": "created",
                        "id": "structworker_x", "sessionId": session, "surface": "background"})
    return {"id": "r", "ok": True, "result": {
        "dispatch": {"id": COORD, "status": "completed", "processIncarnation": incarnation},
        "worker": {"dispatchId": COORD, "state": "succeeded", "effects": effects}}}


class TargetTest(Base):
    def desk(self, **values):
        with open(os.path.join(self.state, "desk.json"), "w") as f:
            json.dump(values, f)

    def shows(self):
        return [a for a in self.orca_calls() if a[:2] == ["orchestration", "worker-show"]]

    def sent_to(self):
        return [self.opt(a, "--to") for a in self.sends()]

    def test_desk_session_is_used(self):
        self.desk(coordinator=COORD, coordinatorSession=f"orca_session_id:{SID}")
        self.board(card("x: A", 15))
        r = self.run_mc("--notify")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.sent_to(), [f"orca_session_id:{SID}"])
        self.assertEqual(self.shows(), [])  # 控えがあれば worker-show は引かない

    def test_bare_uuid_is_normalized(self):
        self.desk(coordinator=COORD, coordinatorSession=SID)
        self.board(card("x: A", 15))
        self.assertEqual(self.run_mc("--notify").returncode, 0)
        self.assertEqual(self.sent_to(), [f"orca_session_id:{SID}"])

    def test_session_only_desk(self):
        self.desk(coordinatorSession=f"orca_session_id:{SID}")
        self.board(card("x: A", 15))
        self.assertEqual(self.run_mc("--notify").returncode, 0)
        self.assertEqual(self.sent_to(), [f"orca_session_id:{SID}"])

    def test_old_desk_resolves_from_dispatch(self):
        """セッションの控えが無い古い desk.json は、dispatch の worker-show から引く。"""
        self.show = show(session=SID)
        self.board(card("x: A", 15), card("x: B", 16))
        r = self.run_mc("--notify")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.sent_to(), [f"orca_session_id:{SID}"] * 2)
        self.assertEqual(len(self.shows()), 1)  # 1回だけ引く
        self.assertEqual(self.opt(self.shows()[0], "--dispatch"), COORD)
        self.assertIn("--full", self.shows()[0])

    def test_old_desk_resolves_from_incarnation(self):
        self.show = show(incarnation=f"structured:{SID}")
        self.board(card("x: A", 15))
        self.assertEqual(self.run_mc("--notify").returncode, 0)
        self.assertEqual(self.sent_to(), [f"orca_session_id:{SID}"])

    def test_unresolvable_falls_back_to_dispatch(self):
        """引けなければ、これまでどおり dispatch あて。断られたら 3 で、控えない。"""
        self.board(card("x: A", 15))
        r = self.run_mc("--notify", fail=f"dispatch:{COORD}")
        self.assertEqual(r.returncode, 3)
        self.assertEqual(self.sent_to(), [f"dispatch:{COORD}"])
        self.assertEqual(self.notified(), {})

    def test_bad_show_output_falls_back(self):
        self.show = {"ok": True, "result": {"worker": {"effects": [{"kind": "terminal", "role": "agent",
                                                                     "sessionId": "not-a-uuid"}]}}}
        self.board(card("x: A", 15))
        self.assertEqual(self.run_mc("--notify").returncode, 0)
        self.assertEqual(self.sent_to(), [f"dispatch:{COORD}"])

    def test_bad_session_without_dispatch_is_3(self):
        self.desk(coordinatorSession="orca_session_id:$(touch PWNED)")
        self.board(card("x: A", 15))
        r = self.run_mc("--notify")
        self.assertEqual(r.returncode, 3)
        self.assertEqual(self.sends(), [])
        self.assertEqual(self.notified(), {})

    def test_precheck_shows_session(self):
        self.desk(coordinator=COORD, coordinatorSession=f"orca_session_id:{SID}")
        self.board(card("x: A", 15))
        r = self.run_mc()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout.splitlines()[0])["to"], f"orca_session_id:{SID}")
        self.assertEqual(self.sends(), [])

    def test_no_hit_does_not_look_up(self):
        self.show = show(session=SID)
        self.board(card("x: open", 4, state="open"))
        self.assertEqual(self.run_mc("--notify").returncode, 0)
        self.assertEqual(self.orca_calls(), [])


class ClaimTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = os.path.join(os.path.realpath(self.tmp.name), "state")
        self.work = os.path.join(os.path.realpath(self.tmp.name), "work")
        os.makedirs(self.state)
        os.makedirs(self.work)

    def tearDown(self):
        self.tmp.cleanup()

    def claim(self, command, sid="concierge-1"):
        ev = {"hook_event_name": "PostToolUse", "tool_name": "Bash", "session_id": sid, "cwd": self.work,
              "tool_input": {"command": command}, "tool_response": {"stdout": ""}}
        env = {k: v for k, v in os.environ.items() if not k.startswith(("ORCA_", "CLAUDE_"))}
        env.update(ORCA_DESK_STATE=self.state, HOME=os.path.realpath(self.tmp.name), PATH="/nonexistent")
        r = subprocess.run([sys.executable, "-I", HOOK], input=json.dumps(ev), capture_output=True,
                           text=True, env=env, cwd=self.work, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(os.path.join(self.state, "desk.json")) as f:
            return json.load(f)

    def test_start_records_session(self):
        desk = self.claim(f": orca-desk claim-concierge --run run_1 --coordinator {COORD} "
                          f"--coordinator-session orca_session_id:{SID}")
        self.assertEqual((desk["run"], desk["coordinator"], desk["coordinatorSession"], desk["concierge"]),
                         ("run_1", COORD, f"orca_session_id:{SID}", "concierge-1"))

    def test_bare_uuid_and_bad_values(self):
        self.assertEqual(self.claim(f": orca-desk claim-concierge --run r --coordinator-session {SID}")
                         ["coordinatorSession"], f"orca_session_id:{SID}")
        desk = self.claim(": orca-desk claim-concierge --run r --coordinator-session bogus")
        self.assertEqual(desk["coordinatorSession"], f"orca_session_id:{SID}")  # 形が違えば書き換えない

    def test_handover_keeps_session(self):
        self.claim(f": orca-desk claim-concierge --run r --coordinator {COORD} --coordinator-session {SID}")
        desk = self.claim(": orca-desk claim-concierge --run r", sid="concierge-2")
        self.assertEqual((desk["coordinator"], desk["coordinatorSession"], desk["concierge"]),
                         (COORD, f"orca_session_id:{SID}", "concierge-2"))

    def test_handover_adds_session_to_old_desk(self):
        self.claim(f": orca-desk claim-concierge --run r --coordinator {COORD}")
        desk = self.claim(f": orca-desk claim-concierge --run r --coordinator-session orca_session_id:{SID}",
                          sid="concierge-2")
        self.assertEqual((desk["coordinator"], desk["coordinatorSession"]), (COORD, f"orca_session_id:{SID}"))

    def test_new_coordinator_without_session_drops_old(self):
        self.claim(f": orca-desk claim-concierge --run r --coordinator {COORD} --coordinator-session {SID}")
        desk = self.claim(": orca-desk claim-concierge --run r --coordinator ctx_new")
        self.assertEqual(desk["coordinator"], "ctx_new")
        self.assertIsNone(desk["coordinatorSession"])
        desk = self.claim(f": orca-desk claim-concierge --run r --coordinator ctx_new2 --coordinator-session {SID2}")
        self.assertEqual(desk["coordinatorSession"], f"orca_session_id:{SID2}")


if __name__ == "__main__":
    unittest.main()
