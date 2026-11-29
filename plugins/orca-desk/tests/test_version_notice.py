"""desk-hook.py の、orca-desk の新しい版の知らせ(UserPromptSubmit)の試験。

repo のルートで `python3 -m unittest discover -s plugins/orca-desk/tests -v`。
プラグインを一時の場所(…/cache/<マーケットプレイス>/orca-desk/<版>)に写して、自分の版を変えて流す。
HOME・CLAUDE_CONFIG_DIR・状態ディレクトリは一時の場所に向け、本物の installed_plugins.json には触れない。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

PLUGIN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")


def entry(version, scope="user", **extra):
    return dict({"scope": scope, "installPath": f"/x/{version}", "version": version}, **extra)


class VersionNoticeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.realpath(self.tmp.name)
        self.state = os.path.join(self.root, "state")
        self.home = os.path.join(self.root, "home")
        self.work = os.path.join(self.root, "work")
        for d in (self.state, self.home, self.work):
            os.makedirs(d)
        self.plugin("mkt", "0.3.6")

    def tearDown(self):
        self.tmp.cleanup()

    def plugin(self, market, version):
        """プラグインを写し、その hook を使う。"""
        dst = os.path.join(self.root, "cache", market, "orca-desk", version)
        for sub in ("hooks", "roles"):
            shutil.copytree(os.path.join(PLUGIN, sub), os.path.join(dst, sub))
        os.makedirs(os.path.join(dst, ".claude-plugin"))
        with open(os.path.join(dst, ".claude-plugin", "plugin.json"), "w") as f:
            json.dump({"name": "orca-desk", "version": version}, f)
        self.hook_path = os.path.join(dst, "hooks", "desk-hook.py")

    def installed(self, plugins, base=None):
        d = os.path.join(base or os.path.join(self.home, ".claude"), "plugins")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "installed_plugins.json"), "w") as f:
            f.write(plugins if isinstance(plugins, str) else json.dumps({"version": 2, "plugins": plugins}))

    def hook(self, role, sid="s1", event="UserPromptSubmit", config_dir=None):
        ev = {"hook_event_name": event, "session_id": sid, "cwd": self.work, "prompt": "x"}
        env = {k: v for k, v in os.environ.items() if not k.startswith(("ORCA_", "CLAUDE_"))}
        env.update(ORCA_DESK_STATE=self.state, HOME=self.home)
        if role:
            env["ORCA_DESK_ROLE"] = role
        if config_dir:
            env["CLAUDE_CONFIG_DIR"] = config_dir
        r = subprocess.run([sys.executable, "-I", self.hook_path], input=json.dumps(ev), capture_output=True,
                           text=True, env=env, cwd=self.work, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stderr, "")
        return json.loads(r.stdout)["hookSpecificOutput"].get("additionalContext", "") if r.stdout.strip() else ""

    def notice(self, out):
        return "[orca-desk の更新]" in out

    def test_newer_coordinator(self):
        self.installed({"orca-desk@mkt": [entry("0.3.7")]})
        out = self.hook("coordinator")
        self.assertIn("orca-desk の新しい版 0.3.7 がある。いまは 0.3.6。", out)
        self.assertIn("束ね役を立て直してほしい", out)
        self.assertIn("[orca-desk 束ね役の注意]", out)  # いつもの注意は残る

    def test_newer_concierge(self):
        self.installed({"orca-desk@mkt": [entry("0.3.7")]})
        out = self.hook("concierge")
        self.assertIn("orca-desk の新しい版 0.3.7 がある。いまは 0.3.6。", out)
        self.assertIn("/reload-plugins", out)
        self.assertIn("[orca-desk 窓口の注意]", out)

    def test_same_or_older(self):
        for v in ("0.3.6", "0.3.5", "0.2.10"):
            with self.subTest(version=v):
                self.installed({"orca-desk@mkt": [entry(v)]})
                out = self.hook("coordinator", sid="s-" + v)
                self.assertFalse(self.notice(out))
                self.assertIn("[orca-desk 束ね役の注意]", out)

    def test_numeric_compare(self):
        self.installed({"orca-desk@mkt": [entry("0.3.10")]})
        self.assertIn("新しい版 0.3.10", self.hook("coordinator"))

    def test_missing_file(self):
        out = self.hook("coordinator")
        self.assertFalse(self.notice(out))
        self.assertIn("[orca-desk 束ね役の注意]", out)

    def test_bad_shapes(self):
        bad = ["{", "[]", json.dumps({"plugins": []}), json.dumps({"plugins": {"orca-desk@mkt": "0.3.7"}}),
               json.dumps({"plugins": {"orca-desk@mkt": [{"scope": "user"}]}}),
               json.dumps({"plugins": {"orca-desk@mkt": [entry("v0.3.7")]}}),
               json.dumps({"plugins": {"orca-desk@mkt": [entry(7)]}}),
               json.dumps({"plugins": {"other@mkt": [entry("9.9.9")]}})]
        for i, body in enumerate(bad):
            with self.subTest(body=body):
                self.installed(body)
                out = self.hook("coordinator", sid=f"s{i}")
                self.assertFalse(self.notice(out))
                self.assertIn("[orca-desk 束ね役の注意]", out)

    def test_not_for_task_or_no_role(self):
        self.installed({"orca-desk@mkt": [entry("0.3.7")]})
        self.assertEqual(self.hook("task"), "")
        self.assertEqual(self.hook(""), "")
        self.assertFalse(os.path.exists(os.path.join(self.state, "version-notices.json")))

    def test_once_per_session_and_pair(self):
        self.installed({"orca-desk@mkt": [entry("0.3.7")]})
        self.assertTrue(self.notice(self.hook("coordinator")))
        second = self.hook("coordinator")
        self.assertFalse(self.notice(second))
        self.assertIn("[orca-desk 束ね役の注意]", second)
        self.assertTrue(self.notice(self.hook("coordinator", sid="s2")))  # 別のセッションには出る
        self.installed({"orca-desk@mkt": [entry("0.3.8")]})
        self.assertIn("新しい版 0.3.8", self.hook("coordinator"))  # 版の組が変われば、もう1回
        self.assertFalse(self.notice(self.hook("coordinator")))

    def test_claude_config_dir(self):
        cfg = os.path.join(self.root, "cfg")
        self.installed({"orca-desk@mkt": [entry("0.3.6")]})  # ~/.claude の方は同じ版
        self.installed({"orca-desk@mkt": [entry("0.4.0")]}, base=cfg)
        self.assertIn("新しい版 0.4.0", self.hook("coordinator", config_dir=cfg))
        self.assertFalse(self.notice(self.hook("coordinator", sid="s2")))  # 無ければ ~/.claude

    def test_marketplace_not_hardcoded(self):
        self.plugin("someone-else", "1.0.0")
        self.installed({"orca-desk@someone-else": [entry("1.1.0")]})
        self.assertIn("新しい版 1.1.0", self.hook("coordinator"))

    def test_several_marketplaces(self):
        both = {"orca-desk@other": [entry("9.0.0")], "orca-desk@mkt": [entry("0.3.7")]}
        self.installed(both)
        self.assertIn("新しい版 0.3.7", self.hook("coordinator"))  # 自分のマーケットプレイスのもの
        self.installed({"orca-desk@a": [entry("0.3.7")], "orca-desk@b": [entry("0.3.8")]})
        self.assertFalse(self.notice(self.hook("coordinator", sid="s2")))  # どれか決まらなければ黙る

    def test_scopes(self):
        proj = entry("0.5.0", scope="project", projectPath=self.work)
        elsewhere = entry("0.9.0", scope="local", projectPath=os.path.join(self.root, "elsewhere"))
        self.installed({"orca-desk@mkt": [entry("0.3.7"), elsewhere]})
        self.assertIn("新しい版 0.3.7", self.hook("coordinator"))  # 作業場所の外のスコープは見ない
        self.installed({"orca-desk@mkt": [entry("0.3.7"), proj]})
        self.assertFalse(self.notice(self.hook("coordinator", sid="s2")))  # 版が揃わなければ黙る
        self.installed({"orca-desk@mkt": [proj]})
        self.assertIn("新しい版 0.5.0", self.hook("coordinator", sid="s3"))

    def test_bad_state_dir_does_not_break_guard(self):
        """控えが書けなくても、ほかの働き(柵)はそのまま。"""
        self.installed({"orca-desk@mkt": [entry("0.3.7")]})
        with open(os.path.join(self.state, "version-notices.json"), "w") as f:
            f.write("[1, 2]")
        self.assertTrue(self.notice(self.hook("coordinator")))
        ev = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "session_id": "t", "cwd": self.work,
              "tool_input": {"command": "gh pr merge 3"}}
        env = dict(os.environ, ORCA_DESK_STATE=self.state, HOME=self.home, ORCA_DESK_ROLE="task")
        r = subprocess.run([sys.executable, "-I", self.hook_path], input=json.dumps(ev), capture_output=True,
                           text=True, env=env, cwd=self.work, timeout=30)
        self.assertEqual(json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")


if __name__ == "__main__":
    unittest.main()
