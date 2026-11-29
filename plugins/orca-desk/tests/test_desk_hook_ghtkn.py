"""desk-hook.py の、ghtkn(0.4.3)越しの git・gh の判定の試験。

repo のルートで `python3 -m unittest discover -s plugins/orca-desk/tests -v`。
`ghtkn exec [-e NAME[:app]]... -- <cmd>` は包みとして外し、<cmd> をじかに流したときと同じ判定にかける。
表に無いオプション、`--` の前の位置引数、`--` が無い形で git・gh が出てくれば上げる。-e で入れる名前は
前置きの `VAR=` と同じに見る(GH_TOKEN・GITHUB_TOKEN は通し、GH_REPO・GH_HOST などは上げる)。
ghtkn のほかのサブコマンド(get・git-credential・auth・agent など)は git・gh を流さないので、そのまま通す。
"""
import os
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
    "GIT_TERMINAL_PROMPT=0 git push origin feature",
    "GIT_AUTHOR_NAME=x git commit -m y",
    "git config user.name && git push origin feature",
    "git config --get remote.origin.url && git push origin feature",
    "git remote -v && git push origin feature",
    "git config user.name x",
    "git rebase -i HEAD~2",
    "env -C ../other-repo make test",
    "git --version",
    "git -h",
    "git --exec-path",
    "env -i PATH=/usr/bin gh pr view 3",
    "env -u FOO -- gh pr view 3",
    "git config user.email x@example.com",
    "git config remote.origin.pushurl https://github.com/me/mine",
    "git config remote.origin.url https://github.com/me/mine.git",
    "git config get alias.p",
    "git config --type bool get core.bare",  # --type の値を外し、get の動詞と読む
    "git config --get --type bool core.bare",
    "git config list",
    "git config set user.name x",
    "git config --get alias.p",
    "git rebase --continue",
    "git fetch origin",
    # HOME を足しても、値を読むだけのファイルを source するのは通す
    "source home.sh && gh pr view 3",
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
    # #39 のレビュー(5回目):包み越しの send-pack・同じ働きの環境変数・コマンドを流すサブコマンド・
    # 前の区切りでの設定の書き換え・env -C
    ("sudo git send-pack --force https://github.com/me/mine.git main", "シェル"),
    ("echo | xargs git send-pack --force https://github.com/me/mine.git main", "シェル"),
    ("GIT_EDITOR='gh pr merge 3;' git commit", "GIT_"),
    ("GIT_SSH_COMMAND='gh pr merge 3; ssh' git push origin feature", "GIT_"),
    ("ghtkn exec -- env GIT_EXTERNAL_DIFF=x git diff", "GIT_"),
    ("git rebase -x 'gh pr merge 3' HEAD~1", "引数のコマンド"),
    ("git rebase --exec='gh pr merge 3' HEAD~1", "引数のコマンド"),
    ("ghtkn exec -- git rebase -x 'gh pr merge 3' HEAD~1", "引数のコマンド"),
    ("git submodule foreach 'git push --force origin main'", "引数のコマンド"),
    ("git bisect run sh -c 'gh pr merge 3'", "引数のコマンド"),
    ("git difftool -x 'gh issue create' HEAD", "引数のコマンド"),
    ("git filter-branch --tree-filter 'x' HEAD", "引数のコマンド"),
    ("git config remote.origin.pushurl https://github.com/other/theirs && git push origin feature", "書き換え"),
    ("git remote set-url --push origin https://github.com/other/theirs; ghtkn exec -- git push origin feature", "書き換え"),
    ("git config alias.p push && git p --force origin main", "書き換え"),
    ("git config --unset remote.origin.pushurl && git push origin feature", "書き換え"),
    ("env -C ../other-repo git push origin feature", "包み"),
    ("ghtkn exec -- env --chdir=../other-repo git push origin feature", "包み"),
    # #39 のレビュー(6回目)
    ("EDITOR='git push --force origin main; true' git commit", "EDITOR"),
    ("VISUAL=x git commit", "VISUAL"),
    ("SSH_ASKPASS=x git push origin feature", "SSH_ASKPASS"),
    ("git config alias.p push", "git config"),
    ("git config --global alias.m '!gh pr merge 3'", "git config"),
    ("git config core.editor 'gh pr merge 3; true'", "git config"),
    ("git config -f other.cfg user.name x", "git config"),
    ("source repo.sh && gh pr create --title x --body y", "GH_REPO"),
    ("source printf.sh && gh pr view 3", "GH_REPO"),
    ("env -vC ../other git push origin main", "包み"),
    ("env --chd=../other git push origin feature", "包み"),
    ("env --split-s='git push --force origin main'", "包み"),
    ("git rebase -qx 'git push -f origin main' HEAD~1", "引数のコマンド"),
    ("git rebase --exe 'git push -f origin main' HEAD~1", "引数のコマンド"),
    ("git fetch --upload-pack='git push -f origin main;' ../mine", "引数のコマンド"),
    ("git clone -u 'x' ../mine y", "引数のコマンド"),
    ("git push --receive-pack='x' ../mine feature", "引数のコマンド"),
    # #39 のレビュー(7回目):check_push が読まないキーの書き込み・値を取るオプションの読み違い
    ("git config remote.pushDefault upstream", "git config"),
    ("git config remote.origin.push +refs/heads/*:refs/heads/main", "git config"),
    ("git config remote.origin.mirror true", "git config"),
    ("git config remote.origin.receivepack 'gh pr merge 3'", "git config"),
    ("git config push.default upstream", "git config"),
    ("git config branch.feature.merge refs/heads/main", "git config"),
    ("git config --comment get alias.p '!gh pr merge 3'", "git config"),
    ("git config set alias.p push", "git config"),
    # ghtkn get の値を流す形でも、外の gh はふだんどおり
    ("GH_TOKEN=$(ghtkn get) gh pr merge 3", "マージしない"),
    ("GH_TOKEN=$(ghtkn get) gh issue create", "gh issue"),
]


class GhtknTest(HookCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        mine = os.path.join(cls.ws, "mine")
        with open(os.path.join(mine, "home.sh"), "w") as f:
            f.write('export PATH="$HOME/.cargo/bin:$PATH"\n[ -d "$XDG_CONFIG_HOME" ] && echo ok\n')
        with open(os.path.join(mine, "sethome.sh"), "w") as f:
            f.write('HOME=/tmp/x\n')
        with open(os.path.join(mine, "repo.sh"), "w") as f:
            f.write('set -a\n: "${GH_REPO:=other/theirs}"\n')
        with open(os.path.join(mine, "printf.sh"), "w") as f:
            f.write('printf -v GH_REPO %s other/theirs\nexport GH_REPO\n')
        with open(os.path.join(mine, "exporthome.sh"), "w") as f:
            f.write('export GIT_SSH_COMMAND\n')

    def test_sourced_assign(self):
        for command in ("source sethome.sh && git push origin feature", ". exporthome.sh; git push origin feature"):
            with self.subTest(command=command):
                self.assertIsNotNone(self.hook(command, "mine"))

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
