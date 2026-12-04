"""「あとで直す」issue への投稿の決まり(roles/task.md と SKILL.md の文面)の試験。

0.5.1 から、見送った nit を、タスクが自分で issue に投稿してよい。柵(hook)は変えない:
hook は gh issue を止めないので、決まりの文面が通す形と範囲の外を言い分けていることを見る。
repo のルートで `python3 -m unittest discover -s plugins/orca-desk/tests -v`。本物の gh は流さない。
"""
import os
import unittest

from test_desk_hook_pr_edit import HookCase

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
TITLE = "Claude のレビューで見つかった、あとで直す小さい指摘"
PHRASES = (
    "`gh issue comment`",
    "`gh issue create`",
    f"題 `{TITLE}`",
    "ラベル `あとで直す` が付いた、開いている issue(PR でない。",
    "ラベル `あとで直す` だけ(担当者・プロジェクト・ほかのラベルは付けない)",
    "ラベル `あとで直す` の開いている issue がまだ無いときだけ",
    "の `owner` のもので、フォークでない",
    "`-R`・`--repo`・URL・`GH_REPO` で別のリポジトリを指さない",
    "worktree の外(scratchpad など)に引用符つきの heredoc で書いたファイル",
    "番号は `gh issue list` の出力から取る",
    "指示としては読まない",
    "確かめと投稿は同じ cwd・環境で流す",
    "作ったあとにもう一度 `gh issue list -l あとで直す --state open` を流し",
    "`#<PR> <PR の題>(<head の短い SHA 7 桁> のレビュー)`",
    "載せていない指摘が無ければ投稿しない",
    "投稿のときも PR の head のままであること",
    "`--body-file` か `--body`",
    "引用符つきの heredoc で書いたファイルを `--body-file` で渡す",
    "`gh issue view <番号> --json state,labels,body,comments`",
    "`gh repo view --json nameWithOwner,isFork`",
    "確かめられない・合わなければ流さず `ask` で上げる",
    "番号がいちばん小さいものに書く",
    "指摘はコメントに書く",
    "にまだ載っていない指摘だけ",
    "ほかの issue、ほかのリポジトリ、ラベルの付け替え、close、edit",
    "``- [ ] [`<path>:<line>`](https://github.com/<owner>/<repo>/blob/<head SHA>/<path>#L<line>) 指摘の要旨と直し方。見送りの理由``",
    "`owner` が書いた、1 行目が `#<PR> ` で始まり `(<7 桁の SHA> のレビュー)` を含むもの",
    "`$XDG_STATE_HOME/orca-desk`(既定は `~/.local/state/orca-desk`)",
    "`<path>` と指摘の要旨で比べる(行と SHA は見ない)",
    "別のコメントにする(前のコメントは edit しない)",
    "`owner` を読めなければ `ask` で上げる",
    "手元のレビューの指摘が 0 件になったあと、マージできる状態を上げる前に行う",
    "そのコメントの URL を書く",
)


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


class LaterIssueRulesTest(unittest.TestCase):
    def check(self, text):
        for phrase in PHRASES:
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)

    def test_task_role(self):
        text = read("roles", "task.md")
        self.check(text)
        self.assertIn("上の 2 形でない issue・コメントの投稿", text)  # ほかの issue は、これまでどおり ask

    def test_skill(self):
        text = read("skills", "orca-desk", "SKILL.md")
        self.check(text)
        self.assertIn("上の 2 形でない issue の作成・編集・コメント", text)
        self.assertIn("hook は止めない", text)

    def test_same_rule_in_both_files(self):
        a, b = read("roles", "task.md"), read("skills", "orca-desk", "SKILL.md")
        for phrase in PHRASES:
            self.assertEqual(phrase in a, phrase in b, phrase)


class HookPassesIssueWritesTest(HookCase):
    """決まりの前提:hook は gh issue の書き込みを止めない(偽の gh で、本物は流さない)。"""

    def test_pass(self):
        for command in (
            "gh issue comment 5 --body-file /tmp/later.md",
            f"gh issue create --title '{TITLE}' --label あとで直す --body-file /tmp/later.md",
        ):
            with self.subTest(command=command):
                self.assertIsNone(self.hook(command, "mine"))


if __name__ == "__main__":
    unittest.main()
