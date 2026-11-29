"""desk-hook.py の、ghtkn(0.4.3)越しの git・gh の判定の試験。

repo のルートで `python3 -m unittest discover -s plugins/orca-desk/tests -v`。
`ghtkn exec [-e NAME[:app]]... -- <cmd>` は包みとして外し、<cmd> をじかに流したときと同じ判定にかける。
表に無いオプション、`--` の前の位置引数、`--` が無い形で git・gh が出てくれば上げる。-e で入れる名前は
前置きの `VAR=` と同じに見る(GH_TOKEN・GITHUB_TOKEN は通し、GH_REPO・GH_HOST などは上げる)。
ghtkn のほかのサブコマンド(get・git-credential・auth・agent など)は git・gh を流さないので、そのまま通す。
"""
import unittest

from test_desk_hook_pr_edit import HookCase

PASS = [
    "ghtkn exec -- gh pr view 3",
    "ghtkn exec -e GH_TOKEN -- gh pr view 3",
    "ghtkn exec -e GH_TOKEN:shiroinock/write -- gh pr create --title x --body y",
    "ghtkn exec --env=GITHUB_TOKEN -- git push origin feature",
    "ghtkn exec -eGH_TOKEN -m 1h -- gh pr edit 3 --title x",
    "ghtkn exec -e PINACT_GITHUB_TOKEN:a/read -e GH_TOKEN:a/write --continue-on-error -- gh pr checks 3",
    "ghtkn -c ghtkn.yaml exec -e GH_TOKEN -- gh pr view 3",
    "ghtkn --log-level debug exec --min-expiration=30m -- gh issue list",
    "nix run nixpkgs#ghtkn -- exec -e GH_TOKEN -- gh pr view 3",
    "ghtkn exec -- make test",
    # -e は stringArray でカンマで分けないので、入るのは GH_TOKEN だけ(app の名前が "a,GH_REPO")
    "ghtkn exec -e GH_TOKEN:a,GH_REPO -- gh pr view 3",
    "ghtkn exec -- terraform plan",
    # ghtkn get の値を流す形:中の ghtkn get は外向きでない。外の gh はふだんどおり
    "GH_TOKEN=$(ghtkn get) gh pr view 3",
    "GH_TOKEN=$(ghtkn get shiroinock/write) git push origin feature",
    # ghtkn のほかのサブコマンド
    "ghtkn auth",
    "ghtkn agent start",
    "ghtkn agent stop",
    "ghtkn git-credential get",
    "git --no-pager -c user.name=x push origin feature",
    "ghtkn info",
    "ghtkn docs list",
    "ghtkn version",
]

REFUSE = [
    # 素通りしていた形の回帰
    ("ghtkn exec -e GH_TOKEN:write -- gh pr merge 1", "マージしない"),
    ("ghtkn exec -- gh pr merge 1", "マージしない"),
    ("ghtkn exec -- gh issue create --title x", "gh issue"),
    ("ghtkn exec -e GH_TOKEN -- gh pr edit 3 --add-label マージ予約", "--add-label"),
    ("ghtkn exec -e GH_TOKEN -- gh pr create -R other/theirs --title x --body y", "自分のリポジトリ"),
    ("ghtkn exec -e GH_TOKEN -- gh api -X POST repos/me/mine/issues", "gh api"),
    ("ghtkn exec -- git push --force origin feature", "force"),
    ("ghtkn exec -- git push origin main", "既定ブランチ"),
    ("ghtkn -c x.yaml exec -e GH_TOKEN -- gh pr merge 1", "マージしない"),
    ("nix run nixpkgs#ghtkn -- exec -- gh pr merge 1", "マージしない"),
    ("timeout 60 ghtkn exec -- gh issue create", "gh issue"),
    ("echo $(ghtkn exec -- gh issue create)", "gh issue"),
    ("ghtkn exec -- bash -c 'gh pr merge 3'", "マージしない"),
    ("ghtkn exec -- npx gh issue create", "gh issue"),
    # 出し先を変える環境変数を -e で入れる
    ("ghtkn exec -e GH_REPO -- gh pr view 3", "GH_REPO"),
    ("ghtkn exec -e GH_HOST:app -- gh pr view 3", "GH_REPO"),
    ("ghtkn exec --env=GH_ENTERPRISE_TOKEN -- gh pr view 3", "GH_REPO"),
    ("ghtkn exec -eGIT_DIR -- git push origin feature", "GH_REPO"),
    ("GH_REPO=other/theirs ghtkn exec -- gh pr view 3", "GH_REPO"),
    # 中身を確かめられない形
    ("ghtkn exec gh pr merge 1", "包み"),
    ("ghtkn exec -e GH_TOKEN gh pr view 3", "包み"),
    ("ghtkn exec --some-new-option x -- gh pr view 3", "包み"),
    ("ghtkn --some-new-option x exec -- gh pr view 3", "包み"),
    ("ghtkn exec -hv -- gh pr view 3", "包み"),
    # code-review:1つのダッシュの長い名前・名前として読めない -e・表に無いサブコマンド
    ("ghtkn -config x exec -- gh pr merge 1", "包み"),
    ("ghtkn exec -env=GH_REPO -- gh pr view 3", "包み"),
    ("ghtkn exec -e -- gh pr view 3", "包み"),
    ("ghtkn future-run -- gh pr merge 1", "包み"),
    # #39 のレビュー:表にあるサブコマンドの名前が -config の値かもしれない形、- で始まるコマンド
    ("ghtkn -config get exec -- gh pr merge 1", "包み"),
    ("ghtkn -cx.yaml exec -- gh pr merge 1", "包み"),
    ("ghtkn exec -env -- -- gh pr merge 1", "包み"),
    # #39 のレビュー:GIT_CONFIG で始まる名前で git の設定を足し、push 先をずらす
    ("ghtkn exec -- env GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=remote.origin.pushurl "
     "GIT_CONFIG_VALUE_0=https://github.com/other/theirs git push origin feature", "GIT_CONFIG"),
    ("GIT_CONFIG_GLOBAL=/tmp/cfg git push origin feature", "GIT_CONFIG"),
    ("ghtkn exec -e GIT_CONFIG_PARAMETERS -- git push origin feature", "GIT_CONFIG"),
    # #39 のレビュー:git の大域オプションで push 先をずらす
    ("ghtkn exec -- git --work-tree . push --force origin main", "大域オプション"),
    ("ghtkn exec -- git --git-dir /other/.git push origin feature", "大域オプション"),
    ("ghtkn exec -- git --git-dir=/other/.git push origin feature", "大域オプション"),
    ("ghtkn exec -- git -c remote.origin.pushurl=https://github.com/other/theirs push origin feature", "大域オプション"),
    ("git -c url.https://github.com/other/.insteadOf=https://github.com/me/ push origin feature", "大域オプション"),
    ("git --config-env=remote.origin.pushurl=X push origin feature", "大域オプション"),
    ("git --namespace x push origin feature", "大域オプション"),
    # #39 のレビュー:push の語を出さない形・コマンドを流す -c・git の設定の場所を変える環境変数
    ("git -c alias.p=push p --force origin main", "大域オプション"),
    ("git -c 'alias.m=!gh pr merge 3' m", "大域オプション"),
    ("git -c core.editor='gh pr merge 3;' commit", "大域オプション"),
    ("git -c diff.external='gh pr merge 3 #' diff", "大域オプション"),
    ("git -c credential.helper='!ghtkn git-credential' push origin feature", "大域オプション"),
    ("git --git-dir /other/.git log --oneline", "大域オプション"),
    ("git send-pack --force https://github.com/me/mine.git main", "send-pack"),
    ("git http-push https://github.com/me/mine.git main", "http-push"),
    ("ghtkn exec -- git subtree push --prefix=d origin main", "subtree"),
    ("HOME=/tmp/x git push origin feature", "HOME"),
    ("HOME=/tmp/x ghtkn exec -- git push origin feature", "HOME"),
    ("XDG_CONFIG_HOME=/tmp/x git push origin feature", "XDG_CONFIG_HOME"),
    ("GIT_COMMON_DIR=/tmp/x git push origin feature", "GIT_COMMON_DIR"),
    # ghtkn get の値を流す形でも、外の gh はふだんどおり
    ("GH_TOKEN=$(ghtkn get) gh pr merge 3", "マージしない"),
    ("GH_TOKEN=$(ghtkn get) gh issue create", "gh issue"),
]


class GhtknTest(HookCase):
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

    def test_no_git_gh_word(self):
        # 中身を確かめられなくても、git・gh の語が出てこなければ、ほかの包みと同じく通す
        self.assertIsNone(self.hook("ghtkn exec make test", "mine"))
        self.assertIsNone(self.hook("ghtkn exec -e PINACT_TOKEN --", "mine"))


if __name__ == "__main__":
    unittest.main()
