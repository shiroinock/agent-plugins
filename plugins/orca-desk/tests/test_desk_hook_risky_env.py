"""desk-hook.py の、出し先を変える環境変数(GH_REPO など)の判定の試験。

repo のルートで `python3 -m unittest discover -s plugins/orca-desk/tests -v`。
判定は語の単位で見る。前置きの `VAR=`・env の引数・export などの組み込みで名前を触り、かつ git・gh を流す
ときだけ上げる。引用符の中・heredoc の本文・コマンドの引数に名前や git・gh の語が出てきても断らない。
"""
import os
import unittest

from test_desk_hook_pr_edit import HookCase

# 止まり続けるもの(0.3.8 の判定が拾っていた形)。どれも理由の文に環境変数の名前が入る。
REFUSE = [
    # 前置き
    "GH_REPO=other/theirs gh pr edit 3 -t x",
    "GH_HOST=ghe.example.com gh pr view 3",
    "GH_ENTERPRISE_TOKEN=t gh pr create --title x --body y",
    "GIT_DIR=/tmp/x.git git push origin feature",
    "GIT_WORK_TREE=/tmp/w git status",
    "GIT_CONFIG_PARAMETERS=\"'remote.origin.url'='x'\" git push origin feature",
    "GH_REPO+=/x gh pr view 3",
    "FOO=1 GH_REPO=other/theirs gh pr edit 3 -t x",
    "timeout 30 env GH_REPO=other/theirs gh pr view 3",
    "nice -n 5 GIT_DIR=/tmp/x.git git log",
    "command env GH_HOST=h gh pr view 3",
    # env の引数
    "env GH_REPO=other/theirs gh pr edit 3 -t x",
    "env -i GH_REPO=other/theirs gh pr view 3",
    "env -u GH_REPO gh pr view 3",
    "env -uGH_REPO gh pr view 3",
    "env --unset=GH_REPO gh pr view 3",
    "env --unset GH_REPO gh pr view 3",
    "env -S 'GH_REPO=other/theirs gh pr view 3'",
    # export・set -a などで効かせてから流す
    "export GH_REPO=other/theirs && gh pr edit 3 --title x",
    "export GH_HOST=ghe.example.com; gh pr create --title x --body y",
    "GH_REPO=other/theirs; export GH_REPO; gh pr edit 3 -t x",
    "set -a; GH_REPO=other/theirs; gh pr edit 3 -t x",
    "GH_REPO=other/theirs\ngh pr view 3",
    "export -n FOO GH_REPO=x; gh pr view 3",
    "declare -x GH_REPO=other/theirs; gh pr view 3",
    "typeset -x GIT_DIR=/tmp/x.git; git log",
    "readonly GH_REPO=other/theirs; gh pr view 3",
    "local GH_REPO=x; gh pr view 3",
    "unset GH_REPO; gh pr view 3",
    "read GH_REPO < f; export GH_REPO; gh pr view 3",
    "printf -v GH_REPO %s other/theirs; export GH_REPO; gh pr view 3",
    "for GH_REPO in other/theirs; do gh pr view 3; done",
    "if true; then export GH_REPO=x; fi; gh pr view 3",
    "{ export GH_REPO=x; gh pr view 3; }",
    "(export GH_REPO=x; gh pr view 3)",
    "export GH_REPO=x 2>/dev/null && gh pr view 3",
    # コマンド置換・シェルに読ませる heredoc の中
    "echo $(GH_REPO=other/theirs gh pr view 3)",
    "echo `GIT_DIR=/tmp/x.git git log`",
    "export GH_REPO=x; echo $(gh pr view 3)",
    "export GH_REPO=$(echo other/theirs); gh pr view 3",
    "cat <<EOF\n$(GH_REPO=other/theirs gh pr view 3)\nEOF",  # 引用符の無い heredoc は展開される
    # シェルに渡した文字列の中
    "bash -c 'GIT_DIR=/tmp/x.git git status'",
    "eval 'GH_REPO=other/theirs gh pr view 3'",
    # 書いてから source するファイル・読めないファイル
    "cat > .e <<'EOF'\nexport GH_REPO=other/theirs\nEOF\nsource .e; gh pr view 3",
    "echo 'export GH_REPO=other/theirs' > /tmp/e; . /tmp/e; gh pr edit 3 -t x",
    "source risky.sh && gh pr view 3",
    "cd sub && source plain.sh && gh pr view 3",  # cd したあとの相対パスは、どこを開くか追えない
    # git・gh を、シェルや xargs などを通して流すもの
    "GH_REPO=other/theirs xargs gh pr view < ids",
    "export GIT_DIR=/tmp/x.git; xargs git log < ids",
    "export GH_REPO=x; sudo gh pr view 3",
    "/usr/bin/env GH_REPO=x /usr/local/bin/gh pr view 3",
    "GH_REPO=x time gh pr view 3",
    "GH_REPO=x nohup git fetch",
    "source browser.env && gh browse",  # gh が流すランチャーは、gh を流すときは止める
]

# ほかの判定(シェルの標準入力・シェルに包んだ gh)で止まるもの。理由の文は問わない。
REFUSE_OTHER = [
    "bash <<'EOF'\nGH_REPO=other/theirs gh pr view 3\nEOF",
    "bash -c 'GH_REPO=other/theirs gh pr view 3'",
    "eval 'export GH_REPO=x; gh pr view 3'",
    "cat <<EOF\n$(gh repo sync me/mine)\nEOF",
]

# 誤検知だったもの(0.3.8 では断っていた)。どれも通す。
PASS = [
    # butterflyfish のセッションの引き継ぎで止められた形(本文に GH_REPO と gh・git の語)
    'orca orchestration send --to dispatch:x --type status --subject "引き継ぎ" '
    '--body "GH_REPO を export したまま gh pr create を流すと止まる。git push は通る"',
    "orca orchestration send --body 'GH_REPO=other/theirs gh pr edit 3 -t x を試した'",
    'orca orchestration ask --question "GIT_DIR を付けて git log を流してよいか"',
    # git・gh の引数の中
    'git commit -m "risky_env: GH_REPO を語の単位で見る"',
    "gh pr create --title 'GH_REPO の判定を直す' --body 'GIT_DIR=/tmp/x git log は止まる'",
    "gh pr view 3 --json body --jq '.body | test(\"GH_HOST\")'",
    "git log --grep GH_REPO",
    'gh pr edit 3 --body "export GH_REPO=x; gh pr view 3"',
    # heredoc の本文(シェルに読ませないもの)
    "gh pr edit 3 --body-file - <<'EOF'\nGH_REPO=other/theirs gh pr view 3\nexport GIT_DIR=x\nEOF",
    "cat > note.md <<'EOF'\nexport GH_REPO=x\ngit push\nEOF",
    "git commit -F - <<'EOF'\nGH_HOST を見る\nEOF",
    # 名前を読むだけ・名前を触っても git・gh を流さない
    "grep -rn GH_REPO hooks && git status",
    "echo $GH_REPO; git status",
    'gh pr view 3 -R "$GH_REPO_NAME"',
    "export GIT_DIR=/tmp/x.git; make test",
    "GH_REPO=x orca orchestration send --body 'gh pr view'",
    "MY_GH_REPO=x gh pr view 3",
    # シングルクォートの中のコマンド置換は展開されない
    "orca orchestration send --body '例: $(GH_REPO=other/theirs gh pr view 3) は止まる'",
    "printf '%s\\n' GH_REPO; git status",
    "cat <<'EOF'\n$(GH_REPO=other/theirs gh pr view 3)\nEOF",
    # 引用符の無い heredoc の本文で、エスケープした $( と ` は展開されない
    "gh pr edit 3 --body-file - <<EOF\n\\`code\nEOF",
    "gh pr edit 3 --body-file - <<EOF\n\\$(GH_REPO=other/theirs gh pr view 3)\nEOF",
    "GH_REPOSITORY=x gh pr view 3",
    "source plain.sh && gh pr view 3",  # 出し先を変える環境変数を触らないファイル
    # gh だけが見る変数(BROWSER・GH_EDITOR など)は、git だけを流すなら通す(#45 のレビュー(bf7ab12))
    "source browser.env && git push origin feature",
    "BROWSER=none git push origin feature",
    "GH_EDITOR=vim git commit",
]


class RiskyEnvTest(HookCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        mine = os.path.join(cls.ws, "mine")
        with open(os.path.join(mine, "risky.sh"), "w") as f:
            f.write("export GH_REPO=other/theirs\n")
        with open(os.path.join(mine, "plain.sh"), "w") as f:
            f.write("export PATH=$PATH:/opt/bin\n")
        with open(os.path.join(mine, "browser.env"), "w") as f:
            f.write("BROWSER=none\n")

    def test_refuse(self):
        for command in REFUSE:
            with self.subTest(command=command):
                why = self.hook(command, "mine")
                self.assertIsNotNone(why)
                self.assertIn("GH_REPO", why)

    def test_refuse_other(self):
        for command in REFUSE_OTHER:
            with self.subTest(command=command):
                self.assertIsNotNone(self.hook(command, "mine"))

    def test_pass(self):
        for command in PASS:
            with self.subTest(command=command):
                self.assertIsNone(self.hook(command, "mine"))


if __name__ == "__main__":
    unittest.main()
