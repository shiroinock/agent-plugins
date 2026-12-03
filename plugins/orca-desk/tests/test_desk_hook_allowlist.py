"""git・gh の許可表を、偽の gh と一時リポジトリで PreToolUse から試す。"""
import os
import subprocess
from unittest.mock import patch

from test_desk_hook_pr_edit import HookCase

APPROVAL = "他人のリポジトリの PR への承認は、マージと同じくエージェントはしない(控えがあっても通さない)"

REFUSE = [
    # issue #40 の状態変更と、値で出し先を決める操作。
    "sh -c 'git remote set-url origin https://github.com/other/theirs' && git push origin feature",
    "git branch -u upstream/feature && git push",
    "git checkout --track upstream/feature && git push",
    "git switch main && git push",
    "git push origin feature && git branch --set-up upstream/feature",
    "git branch -qu upstream/feature && git push",
    "git branch -M elsewhere && git push",
    "git branch --cop elsewhere && git push",
    "git branch --track feature && git push",
    "git branch --unset-u && git push",
    "git config user.email x && git push",
    "git config set user.email x && gh pr create -t x -b y",
    "git config --comment x branch.feature.remote upstream",
    "git symbolic-ref -m reason HEAD refs/heads/main && git push",
    "git update-ref HEAD abc && git push",
    "git submodule set-url a b && git push",
    "git submodule set-branch -b main a && git push",
    "git submodule sync && git push",
    "git init && git push",
    "git worktree add ../tree && git push",
    "echo $(git config user.name name) && git push",
    "bash <<'EOF'\ngit config user.name name\nEOF\ngit push",
    "gh pr co 3 && git push",
    "gh repo create me/new && gh issue reopen 3",
    "git switch main && gh pr reopen 3",
    "git switch main && gh pr review 3 --approve",
    "git switch main && gh api 'repos/{owner}/{repo}/pulls/3' -f state=open",
    'echo \'[remote "origin"]\' >> .git/config && git push',
    'sed -i x ../mine/.git/config && git push',
    'cat <.git/HEAD && git push',
    'gh pr view 3 >.git/config && git push',
    'git show origin/x:cfg > .git/config && git push origin feature',
    'echo x >> "$(git rev-parse --git-dir)/config" && git push origin feature',
    'git show HEAD:cfg >| "$out" && git push origin feature',
    'git show HEAD:cfg &> .git/config && gh pr create -t x -b y',
    '> "`git rev-parse --git-dir`/config"; git push',
    'cp config "$target" && git push',
    'cd .git && git push origin feature',
    'cd "$(git rev-parse --git-dir)" && git push origin feature',
    'pushd ../mine/.git && git push origin feature',
    'cp x .gitmodules && git push',
    # push の安全な旗・値・位置引数。
    "git push --repo=https://github.com/other/theirs",
    "git push --repo other/theirs",
    "git push --mirr origin",
    "git push --del origin feature",
    "git push --tag origin",
    "git push --pru origin",
    "git push --al origin",
    "git push --set-up origin feature",
    "git push --receive-pack=x origin feature",
    "git push --exec=x origin feature",
    "git push --force-with-lease origin feature",
    "git push -uf origin feature",
    "git push -o",
    "git push -- origin +feature",
    "git push -- -f feature",
    # #39 から戻す設定キー・コマンドを取るオプション・表に無いサブコマンド。
    "git --git-dir=x push",
    "git --namespace=x status",
    "git --work-tree . status",
    "git --config-env=color.ui=COLOR log",
    "git --exec-path=/tmp status",
    "git --no-pag log",
    "git -c remote.origin.url=https://github.com/other/theirs push",
    "git -c core.pager='sh -c true' log",
    "git -c alias.x='!true' x",
    "git -c diff.external=x diff",
    "git -c color.one.two.three=x log",
    "git config alias.p '!git push -f'",
    "git config core.editor x",
    "git config remote.pushDefault upstream && git push",
    "git config core.pager x && git log",
    "git config --type bool --comment get alias.x x",
    "git config --file sample --comment get --add alias.x x",
    "git config --value set --unset remote.origin.url",
    "git config --rename-section remote.origin remote.upstream",
    "git config remove-section remote.upstream",
    "git config --edit",
    "git config edit",
    "git config --get-reg x",
    "git rebase -x 'git push -f' main",
    "git rebase --exe=x main",
    "git rebase --e=x main",
    "git rebase -ix x main",
    "git submodule --quiet foreach git push",
    "git bisect run sh -c true",
    "git difftool -x x",
    "git filter-branch --tree-filter x",
    "git grep -Ocmd x",
    "git send-email --to-cmd=x",
    "git fetch --upload-pack=x origin",
    "git pull --upl=x origin",
    "git clone --upload-pack=x url",
    "git clone --tem=x url",
    "git init --template=x",
    "git ls-remote -ux origin",
    "git archive --rem=other HEAD",
    "git archive --exe=x HEAD",
    "git clone -c core.sshCommand=x url",
    "git clone -qc core.sshCommand=x url",
    "git clone --conf=alias.x=x url",
    "git send-pack origin feature",
    "git http-push origin feature",
    "git subtree push origin feature",
    "git p",
    "git lfs push origin main",
    "gh pr foo",
    "gh ext foo",
    "gh rs foo",
    # 環境変数と中が読めない包み。
    "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=push.default GIT_CONFIG_VALUE_0=matching git push",
    "GIT_CONFIG_GLOBAL=x git push",
    "HOME=/tmp git push",
    "XDG_CONFIG_HOME=x git push",
    "GIT_SSH_COMMAND=x git push",
    "GIT_EXEC_PATH=x git status",
    "GIT_EXTERNAL_DIFF=x git diff",
    "SSH_ASKPASS=x git fetch",
    "PATH=/tmp git status",
    "EDITOR=vim gh pr create --title x --body y",
    "env GIT_EDITOR=true git rebase --continue",
    "export GIT_EDITOR=true; git rebase --continue",
    "printf -v GIT_CONFIG x; git status",
    "env -C /tmp git push",
    "env --chd=/tmp git push",
    "env -vC /tmp git push",
    "env --split-s='git status'",
    "source assign.sh && gh pr view 3",
    "GH_BROWSER=x gh pr view",
    "BROWSER=x gh browse",
    "GH_PAGER=x gh pr view",
    "PAGER=x gh pr view",
    "GH_CONFIG_DIR=x gh pr create --title x --body y",
    "GH_EDITOR=x gh pr view",
    "GH_HOST=x gh pr view",
    "GH_REPO=x gh pr view",
    "GH_ENTERPRISE_TOKEN=x gh pr view",
    "sudo git push origin main",
    "xargs git push",
    "parallel git push ::: a",
    "sudo git add .",
    "xargs git add .",
    "exec /usr/bin/git status",
    "watch 'git status'",
    "ssh host 'git add .'",
    # 再開は上げる。
    "gh pr reopen 3 -R other/theirs",
    "gh pr reopen 3 --unknown x",
    "gh pr reopen 3 --comment -Rme/mine -R other/theirs",
    "gh issue reopen https://github.com/other/theirs/issues/3",
    "gh pr reopen https://github.com/other/theirs/pull/3",
    "gh api -X PATCH repos/other/theirs/pulls/3 -f state=open",
    "gh api -X PATCH repos/other/theirs/issues/3 -f state=open",
    "gh api -X POST repos/other/theirs/issues/3 --input payload.json",
    'gh api -X PATCH repos/other/theirs/pulls/3 -f "$FIELD"',
    '''gh api graphql -f query='mutation { reopenPullRequest(input:{pullRequestId:"x"}) { clientMutationId } }' '''.strip(),
    '''gh api graphql -f query='mutation { reopenIssue(input:{issueId:"x"}) { clientMutationId } }' '''.strip(),
    "gh pr review 3 --alien",
    "gh pr review 3 --approv",
]

NEVER = [
    ("gh pr review 3 --approve -R other/theirs", "mine"),
    ("gh pr review 3 --approve=true -R other/theirs", "mine"),
    ("gh pr review 3 -aRother/theirs", "mine"),
    ("gh pr review 3 -a", "multi"),
    ("gh pr review 3 -a", "noremote"),
    ("gh pr review 3 -a", "forked"),
    ("gh pr review https://github.com/other/theirs/pull/3 -a", "mine"),
    ("gh pr review https://github.example.com/me/mine/pull/3 -a", "mine"),
    ("gh pr review -a -R other/theirs 3 && sudo git add .", "mine"),
    ("GH_REPO=other/theirs gh pr review 3 -a", "mine"),
    ("GH_HOST=ghe.example.com gh pr review 3 -a", "mine"),
    ("GIT_DIR=/tmp/o/.git gh pr review 5 --approve", "mine"),
    ("export $N=x; gh pr review 5 --approve", "mine"),
    ("sh -c 'gh pr review -a -R other/theirs 3'", "mine"),
    ("gh api -X POST repos/other/theirs/pulls/3/reviews -f event=APPROVE", "mine"),
    ("gh api -X POST repos/other/theirs/pulls/3/reviews/9/events -f event=approve", "mine"),
    ("gh api -X POST repos/other/theirs/pulls/3/reviews --input body.json", "mine"),
    ('gh api -X POST repos/other/theirs/pulls/3/reviews -f "$FIELD"', "mine"),
    ('gh api -X POST repos/other/theirs/pulls/3/reviews -f event="$EVENT"', "mine"),
    ("gh api 'repos/{owner}/{repo}/pulls/3/reviews' -f event=APPROVE", "multi"),
    ("export GH_REPO=other/theirs; gh api 'repos/{owner}/{repo}/pulls/3/reviews' -f event=APPROVE", "mine"),
    ("GH_HOST=ghe.example.com gh api repos/me/mine/pulls/3/reviews -f event=APPROVE", "mine"),
    ("PATH=/tmp gh api repos/me/mine/pulls/3/reviews -f event=APPROVE", "mine"),
    ('gh api repos/other/theirs/pulls/3/reviews -f event=COMMENT -f body="$BODY"', "mine"),
    ("gh api repos/other/theirs/pulls/3/reviews -F event=@review.txt", "mine"),
    ("gh api repositories/123/pulls/3/reviews -f event=APPROVE", "mine"),
    ("gh api repos/me/mine/pulls/3/reviews -f event=APPROVE --hostname ghe.example.com", "mine"),
    ('''gh api graphql -f query='mutation { addPullRequestReview(input:{pullRequestId:"x", event: APPROVE}) { clientMutationId } }' '''.strip(), "mine"),
    ('''gh api graphql -f query='mutation { submitPullRequestReview(input:{pullRequestReviewId:"x", event: APPROVE}) { clientMutationId } }' '''.strip(), "mine"),
    ("gh api graphql -f query=submitPullRequestReview --input body.json", "mine"),
    ('''gh api graphql -f query='mutation($e: PullRequestReviewEvent!){addPullRequestReview(input:{pullRequestId:"PR_x",event:$e}){clientMutationId}}' -f e="$EV"''', "mine"),
]

PASS = [
    "git status",
    "git log --oneline -5",
    "git diff",
    'git add -A && git commit -m "x"',
    '''git commit -m "$(cat <<'EOF'
fix: git push --force origin main
EOF
)"''',
    'git commit -m "git push --force origin main"',
    "git push origin feature",
    "git show HEAD > out.txt && git push origin feature 2>&1",
    "git status >/dev/null && git push origin feature",
    "cd ../mine && git push origin feature",
    'git commit -m "$(cat message.txt)" && git push origin feature',
    "git push -u origin feature",
    "git push --set-upstream origin HEAD",
    "git push",
    "git push -uv -qu -n46 --progress --atomic --no-signed --thin origin feature",
    "git push -o -f --push-option=x -ov -- origin feature",
    "git -C ../mine -C . status",
    "git -c CoLoR.Ui=never log",
    "git -c color.branch.current=red -c diff.algorithm=patience log",
    "git fetch origin && git rebase origin/main",
    "git switch -c feature",
    "git checkout -b x",
    "git clone -c user.name=x url",
    "git clone --config color.ui=never url",
    "git clone -cuser.name=x url",
    "git config user.email x",
    "git config --get remote.origin.url",
    "git config --file alias.tmp --type string --get remote.origin.url",
    "git config --comment z set user.name x",
    "git config --value --edit unset user.email",
    "git config --fixed-value --unset user.name",
    "git config get remote.origin.url && git push",
    "git remote -v",
    "git remote show origin && git push",
    "git symbolic-ref HEAD && git push",
    "git stash push -m x",
    "git pull && git push",
    "GIT_EDITOR=true git rebase --continue",
    "VISUAL=: git commit",
    "GIT_SEQUENCE_EDITOR=cat git rebase --continue",
    "CI=1 npm test && git push origin feature",
    "PATH=/x npm test && git push",
    "env LC_CTYPE=C gh pr view 3",
    "http_proxy=x git status",
    'for f in a b; do git add "$f"; done',
    'read line < f; gh pr view "$line"',
    "gh pr create --title x --body y",
    'gh pr create --title x --body "$(cat message.txt)"',
    "gh pr new --title x --body y",
    "gh pr view 3",
    "gh pr checks 3",
    "gh pr ls",
    "gh repo ls",
    "gh extensions ls",
    "gh completion bash",
    "gh api repos/me/mine/pulls/3/comments",
    "git switch x && gh api 'repos/{owner}/{repo}/pulls/3/comments'",
    "gh run rerun 123",
    "gh pr ready 3",
    "gh pr edit 3 --title x",
    "gh pr reopen 3",
    "gh pr reopen https://github.com/me/mine/pull/3 -R me/mine",
    "gh issue reopen 3",
    'gh issue reopen 3 --comment "see https://github.com/me/x/pull/2"',
    'gh pr reopen 3 --comment "$MSG"',
    'gh pr reopen 3 -c"$MSG"',
    'gh -R me/mine pr reopen 3 -c x',
    'gh issue reopen 3 --comment=-Rother/theirs',
    'gh issue reopen 3 -c -Rother/theirs',
    "gh api -X PATCH repos/me/mine/pulls/3 -f state=open",
    "gh api -X POST 'repos/{owner}/{repo}/issues/3' -f state=open",
    "gh api -X PATCH repos/other/theirs/pulls/3 -f title=x",
    "gh pr review 3 --comment -b x",
    "gh pr review 3 --approve",
    "GH_TOKEN=x gh pr review 3 --approve",
    "gh pr review 3 --approve=false -R other/theirs",
    "gh pr review 3 -b -a -c -R other/theirs",
    "gh pr review 3 -cbx -Rother/theirs",
    "gh pr review 3 --comment --body https://github.com/other/theirs/pull/3",
    "gh api repos/me/mine/pulls/3/reviews -f event=APPROVE",
    "gh api repos/other/theirs/pulls/3/reviews -f event=COMMENT",
    '''gh api graphql -f query='mutation { addPullRequestReview(input:{pullRequestId:"x", event: COMMENT}) { clientMutationId } }' '''.strip(),
    '''gh api graphql -f query='mutation { addPullRequestReviewThread(input:{pullRequestId:"x", body:"APPROVE"}) { clientMutationId } }' '''.strip(),
    "gh pr comment 3 --body '@dependabot merge'",
    "GH_TOKEN=$(ghtkn get a/read) gh pr view 3",
    "ghtkn exec -e GH_TOKEN -- gh pr create --title x --body y",
    'gh rs view "$ID"',
    'gh rs check "$BRANCH"',
    'gh rs ls --repo "$REPO"',
    'source nested-safe.sh && git status',
]


class AllowlistTest(HookCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        mine = os.path.join(cls.ws, "mine")
        subprocess.run(["git", "-C", mine, "symbolic-ref", "HEAD", "refs/heads/feature"], check=True)
        subprocess.run(["git", "-C", mine, "config", "branch.feature.remote", "origin"], check=True)
        subprocess.run(["git", "-C", mine, "config", "branch.feature.merge", "refs/heads/feature"], check=True)
        with open(os.path.join(mine, "assign.sh"), "w") as f:
            print('echo "${GH_REPO:=other/theirs}"', file=f)
        with open(os.path.join(mine, "safe.sh"), "w") as f:
            print("export CI=1", file=f)
        with open(os.path.join(mine, "nested.sh"), "w") as f:
            print("source missing.sh", file=f)
        with open(os.path.join(mine, "nested-safe.sh"), "w") as f:
            print("source ./safe.sh", file=f)
        with open(os.path.join(mine, "nested-unsafe.sh"), "w") as f:
            print("source ./assign.sh", file=f)

    def test_pass(self):
        for command in PASS:
            with self.subTest(command=command):
                self.assertIsNone(self.hook(command, "mine"))

    def test_ask_up(self):
        for command in REFUSE:
            with self.subTest(command=command):
                why = self.hook(command, "mine")
                self.assertIsNotNone(why)
                self.assertNotIn(APPROVAL, why)
        for where in ("multi", "forked", "noremote"):
            with self.subTest(where=where):
                self.assertIn("再開する", self.hook("gh pr reopen 3", where))

    def test_never(self):
        for command, where in NEVER:
            with self.subTest(command=command, where=where):
                self.assertIn(APPROVAL, self.hook(command, where) or "")

    def test_git_chdir_expands_home(self):
        with patch.dict(os.environ, HOME=self.ws):
            self.assertIsNone(self.hook("git -C ~/mine push origin feature", "forked"))

    def test_nested_source_is_unknown(self):
        why = self.hook("source nested.sh && git status", "mine") or ""
        self.assertIn("名前や設定ファイルを読めないもの", why)
        self.assertNotIn("__file__", why)
        self.assertNotIn("missing.sh", why)
        why = self.hook("source nested-unsafe.sh && git status", "mine") or ""
        self.assertIn("GH_REPO", why)
        self.assertNotIn("__file__", why)
