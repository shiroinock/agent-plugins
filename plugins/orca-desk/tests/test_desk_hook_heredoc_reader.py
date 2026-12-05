"""heredoc の本文を調べるのは、読み手がシェルのときだけにすることの試験。

repo のルートで `python3 -m unittest discover -s plugins/orca-desk/tests -v`。
python3・node・cat・`gh … --body-file -` など、シェルでないと分かっている読み手に渡した本文はデータなので、
中の `gh pr review -a …`・`git push origin main` を操作と見ない(2026-12-05、ファイルを書き換える python3 への
heredoc の中の試験用の文字列で止まった)。シェルに渡す本文、読み手が包みやパイプで隠れているものは、これまでどおり調べる。
本物の gh・git push は流さない(偽の gh と、hook に字面を渡すだけ)。
"""
import unittest

from test_desk_hook_pr_edit import HookCase

APPROVAL = "PR への承認の出し先を確かめられないか、他人のリポジトリなので、マージと同じく通さない(控えがあっても通さない)"
MERGE = "マージしない"

# 本文に、hook の読み方がずれうる形(`[…<<…]`・`$'…'`)を入れて、全体の字面を調べる道に入るようにしたものも含める。
TRIGGERS = ("", "CASES = [\"x <<EOF\"]\n", "s = $'a'\n")

PASS = [
    "python3 - <<'PY'\nx = 'gh pr review -a https://github.com/stablyai/orca/pull/1'\n{t}PY",
    "python3 - <<'PY'\nx = 'pr review -a https://github.com/stablyai/orca/pull/1'\n{t}PY",
    "python3 - <<'PY'\nx = 'git push origin main'\n{t}PY",
    "python3 - <<'PY'\nx = 'gh pr merge 3'\n{t}PY",
    "python3.12 - <<'PY'\nx = 'gh pr merge 3'\n{t}PY",
    "node <<'EOF'\nconst c = 'gh pr review -a https://github.com/other/theirs/pull/1'\n{t}EOF",
    "ruby <<'EOF'\nputs 'git push origin main'\n{t}EOF",
    "perl <<'EOF'\nprint 'gh pr merge 3'\n{t}EOF",
    "cat > f.txt <<'EOF'\ngh pr review -a https://github.com/other/theirs/pull/1\n{t}EOF",
    "tee f.txt <<'EOF' > /dev/null\ngit push origin main\n{t}EOF",
    "cat <<'EOF' > a && python3 - <<'PY'\ngh pr merge 3\n{t}EOF\nprint('git push origin main')\nPY\ngit status",
    "gh pr comment 3 --body-file - <<'EOF'\n`gh pr review -a https://github.com/other/theirs/pull/1` で止まった\n{t}EOF",
    "gh pr edit 3 -F - <<'EOF'\n`gh pr merge 3` を書いた\n{t}EOF",
]
# 区切りの語を引用符で囲まなくても、展開($・`)が無ければデータ(展開があれば外さない)
PASS_UNQUOTED = ["python3 - <<PY\nx = 'gh pr merge 3'\n{t}PY"]

# (コマンド, 理由に含まれる文字列)
BLOCK = [
    # シェルに渡す本文
    ("bash <<'EOF'\ngh pr review -a https://github.com/other/theirs/pull/1\nEOF", APPROVAL),
    ("sh <<'EOF'\ngit push origin main\nEOF", "main"),
    ("zsh <<'EOF'\ngh pr merge 3\nEOF", MERGE),
    ("sh -s <<'EOF'\ngh pr merge 3\nEOF", MERGE),
    ("source /dev/stdin <<'EOF'\ngh pr merge 3\nEOF", MERGE),
    ("bash <<'EOF'\nx=1\ngh pr merge 3\n[ 1 ]\nEOF", MERGE),
    # 包み・置換で読み手が隠れる
    ("bash -c \"$(cat <<'EOF'\ngh pr merge 3\nEOF\n)\"", MERGE),
    ("eval \"$(cat <<'EOF'\ngh pr merge 3\nEOF\n)\"", MERGE),
    ("bash -c \"$(python3 - <<'PY'\nprint('gh pr merge 3')\nPY\n)\"", MERGE),
    ("timeout 5 python3 - <<'PY'\nx = $'gh pr merge 3'\nPY", MERGE),
    # パイプ・グループ・プロセス置換でシェルに流れる
    ("cat <<'EOF' | bash\ngh pr merge 3\nEOF", MERGE),
    ("python3 - <<'PY' | sh\nprint('gh pr merge 3')\nPY", MERGE),
    ("{ cat <<'EOF'; } | bash\ngh pr merge 3\nEOF", MERGE),
    ("cat <<'EOF' > >(bash)\ngh pr merge 3\nEOF", MERGE),
    ("while read l; do cat <<'EOF'\ngh pr merge 3\n[1<<2]\nEOF\ndone < /dev/null | bash", MERGE),
    ("if true; then cat <<'EOF'\ngh pr merge 3\n[1<<2]\nEOF\nfi | sh", MERGE),
    ("cat <<'EOF'; cat <<'X' | bash\nx\n[1<<2]\nEOF\ngh pr merge 4\nX", MERGE),
    ("cat <<'EOF' \\\n| bash\ngh pr merge 3\n[1<<2]\nEOF", MERGE),
    ("coproc bash\ncat <<'EOF' >&p\ngh pr merge 3\n[1<<2]\nEOF", MERGE),
    # 読み手の名前が変わりうる(関数・alias)、シェルが同じコマンドにある
    ("cat() { bash; }\ncat <<'EOF'\ngh pr merge 3\nEOF", MERGE),
    ("python3 - <<'PY'\nx = $'gh pr merge 3'\nPY\nbash <<< \"$X\"", MERGE),
    # 区切りの語を引用符で囲まない本文の、シェルが流すコマンド置換
    ("python3 - <<PY\nx = '$(gh pr merge 3)'\nPY", MERGE),
    ("cat <<EOF > f\n`gh pr merge 3`\nEOF", MERGE),
]


class HeredocReaderTest(HookCase):

    def test_data_readers_pass(self):
        cases = [(t, TRIGGERS) for t in PASS] + [(t, TRIGGERS[:2]) for t in PASS_UNQUOTED]
        for template, triggers in cases:
            for trigger in triggers:
                command = template.format(t=trigger)
                with self.subTest(command=command):
                    self.assertIsNone(self.hook(command, "mine"))

    def test_shell_readers_block(self):
        for command, reason in BLOCK:
            with self.subTest(command=command):
                self.assertIn(reason, self.hook(command, "mine") or "")


if __name__ == "__main__":
    unittest.main()
