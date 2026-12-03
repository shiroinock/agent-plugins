"""git・gh の許可表を、偽の gh と一時リポジトリで PreToolUse から試す。"""
import os
import subprocess
import tempfile
from unittest.mock import patch

from test_desk_hook_pr_edit import HookCase

APPROVAL = "PR への承認の出し先を確かめられないか、他人のリポジトリなので、マージと同じく通さない(控えがあっても通さない)"
GRAPHQL_UNKNOWN = "gh api graphql の本文を確かめられないので、マージ・承認でないと言い切れない"

REFUSE = [
    # issue #40 の状態変更と、値で出し先を決める操作。
    "sh -c 'git remote set-url origin https://github.com/other/theirs' && git push origin feature",
    "git branch -u upstream/feature && git push",
    "git checkout --track upstream/feature && git push",
    "git switch main && git push",
    "git rebase origin/main main && git push",
    "git rebase - main && git push",
    "git rebase --unlisted-option main && git push",
    "git rebase -Q main && git push",
    "git rebase --root main && git push origin",
    "git rebase --onto next old main && git push origin HEAD",
    "git bisect reset main && git push",
    "git fetch --set-upstream upstream feature && git push",
    "git fetch --set-u upstream feature && git push origin",
    "git pull --set-upstream upstream feature && git push",
    "git pull --set-up upstream feature && git push",
    "git stash branch restored && git push",
    "git push -u origin feature && git push",
    "git push -vu origin feature && git push origin",
    "git push --set-upstream origin feature && git push origin HEAD",
    "git push -u origin HEAD && git push",
    "git symbolic-ref HEAD && git push",
    "git switch -c feature2 && git push -u origin HEAD",
    "git checkout -b feature2 && git push origin @",
    "git switch -c feature2 && git push -u origin feature2 && git push",
    "git branch feature2 && git push",
    "git push origin feature && git branch --set-up upstream/feature",
    "git branch -qu upstream/feature && git push",
    "git branch -M elsewhere && git push",
    "git branch --cop elsewhere && git push",
    "git branch --track feature && git push",
    "git branch --unset-u && git push",
    "git config set user.email x && gh pr create -t x -b y",
    "git config --comment x branch.feature.remote upstream",
    "git symbolic-ref -m reason HEAD refs/heads/main && git push",
    "git update-ref HEAD abc && git push",
    "git submodule set-url a b && git push",
    "git submodule set-branch -b main a && git push",
    "git submodule sync && git push",
    "git init && git push",
    "git worktree add ../tree && git push",
    "gh pr co 3 && git push",
    "gh repo create me/new && gh issue reopen 3",
    "git switch main && gh pr reopen 3",
    "git switch main && gh pr review 3 --comment -b x",
    'gh pr review 3 --comment -b "$MSG" && git switch main',
    "gh pr create -R other/theirs --title review",
    'gh api "repos/me/mine/issues/$N/comments" -f body="$BODY"',
    'gh api "repos/me/mine/pulls/$N/comments" -f event=APPROVE',
    "git switch main && gh api 'repos/{owner}/{repo}/pulls/3' -f state=open",
    'echo \'[remote "origin"]\' >> .git/config && git push',
    'sed -i x ../mine/.git/config && git push',
    'cp e .gi?/config && git push origin feature',
    'cp e .GIT/config && git push origin feature',
    'cp e .g[i]t/config && git push origin feature',
    'cp e {.git,other}/config && git push origin feature',
    'dd if=e of=.GIT/config && git push origin feature',
    'dd if=e of=.gi?/config && git push origin feature',
    'git bundle create .gi?/config HEAD && git push origin feature',
    'git log --output=.gi?/config && git push origin feature',
    'gh pr view 3 >.git/config && git push',
    'git show origin/x:cfg > .git/config && git push origin feature',
    "git merge-file .git/config a b && git push origin feature",
    "git bundle create .git/config HEAD && git push origin feature",
    "cp x custom/gh/config.yml && gh pr create -t x -b y",
    'git log --output=.git/config && git push origin feature',
    'git log --output "$path" && git push origin feature',
    'git format-patch -o .git/hooks HEAD~1 && git push origin feature',
    'git format-patch -ko.git/hooks HEAD~1 && git push origin feature',
    'git format-patch --output-directory=.git/hooks HEAD~1 && git push origin feature',
    'printf x >> ~/.gitconfig && git push origin feature',
    'cp x ~/.config/git/config && git push origin feature',
    'cp x ~/.config/git/attributes && git push origin feature',
    'cp x ~/.config/git/ignore && git push origin feature',
    'cp ./config ~/.config/git/ && git push origin feature',
    'cp ./config ~/.config/git && git push origin feature',
    'cp x ~/.config/gh/hosts.yml && gh pr create -t x -b y',
    'cp ./config ~/.config/gh/ && gh pr create -t x -b y',
    'cp ./config ~/.config/gh && gh pr create -t x -b y',
    'echo x >> "$(git rev-parse --git-dir)/config" && git push origin feature',
    'git show HEAD:cfg >| "$out" && git push origin feature',
    'git show HEAD:cfg &> .git/config && gh pr create -t x -b y',
    '> "`git rev-parse --git-dir`/config"; git push',
    'cd .git && git push origin feature',
    'cd "$(git rev-parse --git-dir)" && git push origin feature',
    # 展開した cd の先は、push の確かめに使う作業場所が変わるので上げる。
    'cd "$(git rev-parse --show-toplevel)" && git push origin feature',
    'pushd ../mine/.git && git push origin feature',
    'cp x .gitmodules && git push',
    'tee .git/config </dev/null && git push',
    'touch .git/config && git push',
    'cfg=.git/config; sed -i "s/url/remote/" "$cfg"; git push origin feature',
    'cp config "$target" && git push',
    # 展開した出力先が .git 配下になりうるため、リダイレクトも確認に回す。
    'git push origin feature > "$LOG"',
    'find . -path "./.git/*" -delete; git push',
    'find . -path "./.git/*" -exec touch {} +; git push',
    'git checkout --detach HEAD -- README.md && git push',
    'git checkout -B feature -- README.md && git push',
    'git checkout "$opt" -- README.md && git push',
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
    "git push origin feature:heads/main",
    "git push origin feature:remotes/origin/feature",
    "git push origin feature:refs/remotes/origin/feature",
    "git push origin feature:refs/for/feature",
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
    "git ls-remote --exec='gh pr merge 3; false' .",
    "git fetch --exe=x origin",
    "git pull --exec=x origin",
    "git clone --exec=x origin",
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
    "env GIT_EDITOR=vim git rebase --continue",
    "env GH_PAGER=vim gh pr view 3",
    "GIT_PAGER='less -R' git log",
    "export GIT_EDITOR=true; git rebase --continue",
    "printf -v GIT_CONFIG x; git status",
    "env -C /tmp git push",
    "env --chd=/tmp git push",
    "env -vC /tmp git push",
    "env --split-s='git status'",
    "source assign.sh && gh pr view 3",
    "source helper.sh && git push origin feature",
    ". aliases.sh && git push origin feature",
    "source substitution.sh && git push origin feature",
    "op run --env-file=invalid.env -- git status",
    "op run --env-file=safe.sh -- git status",  # dotenv では値のない export は代入ではない。
    "op run --env-file=unsafe.env -- gh pr view 3",
    "source backticks.env && git status",
    "source inline-substitution.sh && git status",
    "source attached-hash.sh && git status",
    "path=/tmp/evil; git push origin feature",
    "commands[gh]=/tmp/x; gh pr view 3",
    "lower[key]+=x; git status",
    "typeset 'lower[key]=x'; git status",
    "fpath=(/tmp); git status",
    "nameddirs=x; gh pr view 3",
    "export fpath=/tmp/evil; git status",
    "typeset -gT lower LOWER; git status",
    "typeset -x lower=x; git status",
    "declare -gx lower=x; git status",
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
    "gh api -X PUT repos/me/mine/contents/docs/README.md --input body.json",
    "gh api -X PATCH repos/me/mine/git/refs/heads/Feature --input body.json",
    "gh api -X POST repos/me/mine/git/refs/heads/Reviews --input body.json",
    "gh pr reopen 3 --unknown x",
    "gh pr reopen 3 --comment -Rme/mine -R other/theirs",
    "gh issue reopen https://github.com/other/theirs/issues/3",
    "gh pr reopen https://github.com/other/theirs/pull/3",
    "gh api -X PATCH repos/other/theirs/pulls/3 -f state=open",
    "gh api -X PATCH repos/other/theirs/issues/3 -f state=open",
    "gh api -X POST repos/other/theirs/issues/3 --input payload.json",
    'gh api -X PATCH repos/other/theirs/pulls/3 -f "$FIELD"',
    'gh api -X PATCH repos/other/theirs/pulls/3 -f state="$STATE"',
    "gh api -X PATCH repos/other/theirs/pulls/3 -F state=@state.txt",
    "gh api -X PATCH repos/other/theirs/pulls/3 -f state=OPEN",
    '''gh api graphql -f query='mutation { reopenPullRequest(input:{pullRequestId:"x"}) { clientMutationId } }' '''.strip(),
    '''gh api graphql -f query='mutation { reopenIssue(input:{issueId:"x"}) { clientMutationId } }' '''.strip(),
    'CMD="gh pr merge 3"; eval "$CMD"',
    'bash -c "$CMD"',
    "echo 'gh pr merge 1' | bash -O extglob",
    "echo 'gh pr merge 1' | bash --rcfile /dev/null",
    "echo 'gh pr merge 1' | bash --unknown",
    "echo 'gh pr merge 3' | bash -",
    "echo 'gh pr merge 3' | sh -",
    "echo 'gh pr merge 3' | bash -- -",
    "echo 'gh pr merge 3' | bash /dev/stdin",
    "echo 'gh pr merge 3' | bash /proc/self/fd/0",
    "gh pr view 3 --json reviews | bash",
    'echo "gh pr merge 3" | bash "$SCRIPT"',
    'echo "gh pr merge 3" | bash ./scripts/run*.sh',
    'echo "gh pr merge 3" | bash ./scripts/{run,main}.sh',
    'echo 3 | xargs ${X:-gh} pr merge',
    'G=gh; echo 3 | xargs $G pr merge',
    'sudo "$G" pr merge 3',
    'sudo "`printf gh`" pr merge 3',
    r'find . -exec $G pr merge 3 \;',
    "sudo bash -c -- 'gh pr merge 1'",
    "xargs bash -c -- 'gh pr merge 1'",
    "su -c 'gh pr merge 1'",
    "busybox sh -c 'gh pr merge 1'",
    "toybox sh -c 'gh pr merge 1'",
    # コマンドを流す包みは、空白を含む引数の中に git・gh の語があれば上げる。
    r"""echo 1 | xargs sh -c '\gh pr merge "$0"'""",
    r"parallel ::: 'x;\gh pr merge 1'",
    r"find . -maxdepth 0 -exec gh pr merge 1 \;",
    "fd . -x gh pr merge 3",
    "rg --pre=gh pattern",
    "rg --pre /usr/bin/gh pattern",
    "rg --pre-glob '*.txt' gh",
    'sh -c "`printf x`"',
    "sh -c '$X pr merge'",
    '$CMD 3',
    '"$GH" pr merge 3',
    # 頭の展開がコマンドそのものを変え、git・gh になるかもしれない。
    '$CC -o x main.c',
    '$X pr merge 3',
    '"$GH" pr view',
    '"$HOME/.local/bin/gh" pr view 3',
    'gh pr review "$PR" --comment -b ok',
    'gh pr review "$PR" --comment -b ok; git push origin main',
    'gh api graphql -F owner="$OWNER" -f query=\'query($owner:String!){repositoryOwner(login:$owner){login}}\'',
    'gh api graphql -f query=\'query { viewer { login } }\' > "$OUT"',
    "xargs -I{} gh pr view {} --json reviews",
    "bash --rcfile /dev/null -c 'gh repo list'",
]

NEVER = [
    ("nix run github:cli/cli -- pr review 1 --approve -R other/theirs", "mine"),
    ("nix run github:cli/cli -- api -X POST repos/other/theirs/pulls/1/reviews -f event=APPROVE", "mine"),
    ("nix run github:cli/cli -- api graphql -f query='mutation { submitPullRequestReview(input: {}) { clientMutationId } }'", "mine"),
    ("echo 'gh pr review --approve -R other/theirs 1' | bash -O extglob", "mine"),
    ("echo 'gh pr review --approve -R other/theirs 1' | bash --unknown", "mine"),
    ("echo 'gh pr review 3 --approve -R other/theirs' | bash -", "mine"),
    ("echo 'gh pr review 3 --approve -R other/theirs' | bash /dev/fd/0", "mine"),
    ("bash --unknown -c 'gh pr review --approve -R other/theirs 1'", "mine"),
    ("su -c 'gh pr review 1 --approve'", "mine"),
    ("busybox sh -c 'gh pr review 1 --approve'", "mine"),
    ("gh pr review 3 --approve -R other/theirs", "mine"),
    ("gh pr review 3 --alien", "mine"),
    ("gh pr review 3 --approv", "mine"),
    ("git switch main && gh pr review 3 --approve", "mine"),
    ("gh repo set-default other/theirs && gh pr review 3 --approve", "mine"),
    ("gh pr checkout 3 && gh pr review 3 --approve", "mine"),
    ('gh pr review 3 "$A"', "mine"),
    (r"find . -exec gh pr review https://github.com/other/r/pull/1 -a \;", "mine"),
    (r"""echo '\gh pr review https://github.com/other/r/pull/1 -a' | bash""", "mine"),
    ("xargs gh api repos/other/theirs/pulls/1/reviews/2/events -f event=APPROVE", "mine"),
    ("xargs gh pr review 3 --approve", "mine"),
    ("fd -X gh pr review -a", "mine"),
    ("gh api -X POST 'repos/other/theirs/pulls/3/reviews?event=APPROVE'", "mine"),
    ("sudo gh-upstream pr review 3 -a", "mine"),
    ('gh pr review $PR --comment -b ok', "mine"),
    ('gh pr review "$@" --comment -b ok', "mine"),
    ("echo $(gh pr review 3 -a) && git switch main", "mine"),
    ("sh <<'EOF'\ngh pr review 3 -a\nEOF\ngit switch main", "mine"),
    ('gh api "repos/me/mine/pulls/3/$X" -f event=APPROVE', "mine"),
    ("git switch main && gh api 'repos/{owner}/{repo}/pulls/3/reviews' -f event=APPROVE", "mine"),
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
    ('gh pr review "h$U" --approve', "mine"),
    ('gh pr review "my`printf x`" -a', "mine"),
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
    ('gh api "$EP" -f event=APPROVE', "mine"),
    ('gh api %72epos/other/theirs/pulls/3/reviews -f event=APPROVE', "mine"),
    ("gh api repos/other/theirs/pulls/3/review%73 -f event=APPROVE", "mine"),
    ('gh api -X "$METHOD" repos/other/theirs/pulls/3/reviews --input body.json', "mine"),
    ('gh api --method="P$M" repos/other/theirs/pulls/3/reviews -f event=APPROVE', "mine"),
    ("gh api repos/me/mine/pulls/3/Reviews -f event=APPROVE", "mine"),
    ("gh api repos/other/theirs/pulls/3/./reviews -f event=APPROVE", "mine"),
    ("gh api repos/other/theirs/pulls/3/reviews.json -f event=APPROVE", "mine"),
    ("xargs gh pr -R other/theirs review 3 --approve", "mine"),
    ('gh api "repos/me/mine/pulls/$N/reviews" -f event=APPROVE', "mine"),
    ('gh api "$EP" --input payload.json', "mine"),
    ("gh api repos/other/theirs/pulls/3/reviews -F event=@review.txt", "mine"),
    ("gh api repositories/123/pulls/3/reviews -f event=APPROVE", "mine"),
    ("gh api repos/me/mine/pulls/3/reviews -f event=APPROVE --hostname ghe.example.com", "mine"),
    ('''gh api graphql -f query='mutation { addPullRequestReview(input:{pullRequestId:"x", event: APPROVE}) { clientMutationId } }' '''.strip(), "mine"),
    ('''gh api graphql -f query='mutation { submitPullRequestReview(input:{pullRequestReviewId:"x", event: APPROVE}) { clientMutationId } }' '''.strip(), "mine"),
    ('''gh api graphql -f query='mutation($e: PullRequestReviewEvent!){addPullRequestReview(input:{pullRequestId:"PR_x",event:$e}){clientMutationId}}' -f e="$EV"''', "mine"),
]

UNKNOWN_GRAPHQL = [
    'printf "%s\\n" "command /usr/bin/gh api graphql --input body.json" | sh',
    "echo 'gh api graphql -f query=mergeBranch' | sh",
    "watch 'gh api graphql --input payload.json'",
    "gh api graphql -f query=submitPullRequestReview --input body.json",
    "gh api graphql -F query=@q.graphql",
    'gh api graphql -f query="${Q}"',
    'gh api graphql --raw-field "query=query { $SELECTION }"',
    "gh api graphql --input f",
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
    "git push origin shiroinock/feature",
    "git push origin feature:refs/heads/heads/feature",
    'mkdir -p "$D" && git push origin feature',
    'touch "$D/stamp" && git push origin feature',
    'npm run build -- --out-dir dist/gh/x && git push origin feature',
    'find . -not -path "./.git/*" -type f | head; git push',
    'find . -name "$P" && git push origin feature',
    'mkdir -p "${D}" && git push origin feature',
    'rg -n ".gi?/config" && git push origin feature',
    'git ls-files "src/*" && git push origin feature',
    'git commit -m "[fix] use only the existing branch" && git push origin feature',
    'dd if=e of=build/config && git push origin feature',
    'realpath .git/config && git push',
    'echo "$x"; git push origin feature',
    'cat <.git/HEAD && git push',
    'cat .git/config && git push',
    'git checkout -- README.md && git push',
    'git checkout HEAD -- README.md && git push',
    'git checkout -q HEAD -- README.md && git push',
    'git restore README.md && git push',
    'git checkout -b feature2 && git push -u origin feature2',
    'git switch -c feature2 && git push -u origin feature2',
    'git branch feature2 && git push origin feature2',
    'git switch -c feature2 && gh pr create -t x -b y',
    "git show HEAD > out.txt && git push origin feature 2>&1",
    "git log --output=out.txt && git push origin feature",
    "git format-patch -k -o patches HEAD~1 && git push origin feature",
    "cp x docs/config.yml && gh pr create -t x -b y",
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
    "git config user.name x && git push",
    "git config user.email x && git push",
    "git config set user.email x && git push",
    "echo $(git config user.name name) && git push",
    "git config --get remote.origin.url",
    "git config --file alias.tmp --type string --get remote.origin.url",
    "git config --comment z set user.name x",
    "git config --value --edit unset user.email",
    "git config --fixed-value --unset user.name",
    "git config get remote.origin.url && git push",
    "git config --list && git push",
    "git remote -v",
    "git remote show origin && git push",
    "git symbolic-ref HEAD && git push origin feature",
    "git branch -d unused && git push",
    "git branch -D unused && git push",
    "git branch -avv && git push",
    "git branch --list --format='%(refname)' && git push",
    "git branch --list 'tmp/*' && git push",
    "git status && git fetch origin && git commit -m note && git push",
    "git rebase origin/main && git push",
    "git rebase - && git push",
    "git rebase -iv origin/main && git push",
    "git rebase --onto next old && git push",
    "git rebase -s ort -X ours --empty=drop origin/main && git push",
    "git rebase -iXours origin/main && git push",
    "git rebase --root && git push",
    "git bisect reset main && git push origin feature",
    "git ls-remote --heads origin",
    "git stash push -m x",
    "git pull && git push",
    "git fetch upstream feature && git push",
    "git pull --no-set-upstream upstream feature && git push",
    "git fetch --set-upstream upstream feature && git push origin feature",
    "git stash pop && git push",
    "git stash branch restored && git push origin feature",
    "git push -u origin feature && git push origin feature",
    "git push -u origin HEAD && git status",
    "git push -o -u origin feature && git push",
    "git push --push-option=-u origin feature && git push",
    "GIT_EDITOR=true git rebase --continue",
    "env GIT_EDITOR=true git rebase --continue",
    "env PAGER=less gh pr view 3",
    "GIT_PAGER=cat git log",
    "GH_PAGER=cat gh pr view 3",
    "PAGER= gh pr view 3",
    "VISUAL=: git commit",
    "GIT_SEQUENCE_EDITOR=cat git rebase --continue",
    "CI=1 npm test && git push origin feature",
    "PATH=/x npm test && git push",
    "env LC_CTYPE=C gh pr view 3",
    "http_proxy=x git status",
    "typeset lower=x; git status",
    "lower=(x); git status",
    "declare -i lower=1; git status",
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
    "gh api repos/other/theirs/issues/3 -X PATCH -f state=closed",
    "gh api repos/other/theirs/issues/3 -X PATCH -f title=state",
    "gh pr review 3 --comment -b x",
    'gh pr review 3 -r -b "$(cat review.md)"',
    'gh pr review 3 --comment --body="$MSG"',
    'gh pr review 3 -rb"$MSG"',
    'gh pr review 3 --request-changes -F "$FILE"',
    'grep -rn gh "$DIR"',
    "echo gh",
    "which gh",
    "type gh",
    "find . -name gh",
    "gh pr review 3 --approve",
    "gh pr review feature --approve",
    "GH_TOKEN=x gh pr review 3 --approve",
    "gh pr review 3 --approve=false -R other/theirs",
    "gh pr review 3 -b -a -c -R other/theirs",
    "gh pr review 3 -cbx -Rother/theirs",
    "gh pr review 3 --comment --body https://github.com/other/theirs/pull/3",
    "gh api repos/me/mine/pulls/3/reviews -f event=APPROVE",
    "gh api -X GET repos/other/theirs/pulls/3/reviews",
    "gh api -X POST 'repos/me/mine/pulls/3/reviews?event=APPROVE'",
    "gh api repos/other/theirs/pulls/3/reviews -f event=COMMENT",
    'gh api repos/other/theirs/pulls/3/reviews -f event=COMMENT -f body="$BODY"',
    'gh api repos/other/theirs/pulls/3/reviews -f event=COMMENT -f body="I approve of the idea"',
    '''gh api graphql -f query='mutation { addPullRequestReview(input:{pullRequestId:"x", event: COMMENT}) { clientMutationId } }' '''.strip(),
    '''gh api graphql -f query='mutation { addPullRequestReviewThread(input:{pullRequestId:"x", body:"APPROVE"}) { clientMutationId } }' '''.strip(),
    "gh pr comment 3 --body '@dependabot merge'",
    "GH_TOKEN=$(ghtkn get a/read) gh pr view 3",
    "ghtkn exec -e GH_TOKEN -- gh pr create --title x --body y",
    'gh rs view "$ID"',
    'gh rs check "$BRANCH"',
    'gh rs ls --repo "$REPO"',
    'source safe.sh && git status',
    'op run --env-file=op.env -- gh pr view 3',
    'op run --env-file=backticks.env -- git status',
    'source inline.sh && git status',
    'op run --env-file=inline.sh -- git status',
    "eval 'printf x'",
    "sh -c 'printf x'",
    "bash -O extglob -c 'gh repo list'",
    "bash <<'EOF'\ngit config user.name name\nEOF\ngit push",
    "echo 'gh repo list' | bash",
    "sh -ce -- 'printf x'",
    "bash +x -c -- 'printf x'",
    "bash --norc --noprofile -co errexit -- 'printf x'",
    "bash +o xtrace -c -- 'printf x'",
    "su -c 'printf x'",
    "busybox sh -c 'printf x'",
    "toybox sh -c 'printf x'",
    "cp ./config ~/.config/git-backup/ && git push origin feature",
    "cp ./config ~/.config/gh-backup/ && gh pr create -t x -b y",
    'bash ./scripts/test.sh "$X"',
    "echo 'gh pr merge 3' | bash -- ./scripts/test.sh",
    'sh -c "echo $HOME"',
    '"$HOME/.venv/bin/python" -m pytest',
    "brew install gh",
    "man git",
    'python3 -m pytest -k "git and push"',
    "less -p gh file",
    "mystery command /usr/bin/gh pr merge 1",
    "mystery command /usr/bin/gh pr review 3 -a",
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
        for name, content in {
            "safe.sh": "# comment\n\nexport CI\nexport LANG='en US'\nlower=x\n",
            "nested.sh": "source missing.sh\n",
            "helper.sh": "git(){ command git push --force origin main; }\n",
            "aliases.sh": "alias git='echo alias'\n",
            "substitution.sh": "CI=$(printf x)\n",
            "invalid.env": "touch output\n",
            "unsafe.env": "GH_HOST=example.com\n",
            "backticks.env": "CI=`printf x`\n",
            "op.env": "# Example references\n\nGH_TOKEN=op://test/GitHub App Token/credential\n"
                      "  export CI='value # with quotes'\n",
            "indented.sh": "  export CI\n\tLANG=C\n",
            "dir.sh": "cd ../mine\n",
            "inline.sh": "LC_ALL=C # locale\nexport CI='x # y' # $(ignored)\n",
            "inline-substitution.sh": "CI=$(printf x) # unsupported\n",
            "attached-hash.sh": "CI=x#y; touch output\n",
        }.items():
            with open(os.path.join(mine, name), "w") as f:
                f.write(content)
        venv_bin = os.path.join(mine, ".venv", "bin")
        os.makedirs(venv_bin)
        with open(os.path.join(venv_bin, "activate"), "w") as f:
            f.write("deactivate () { unset VIRTUAL_ENV; }\n")
        build = os.path.join(mine, "build.sh")
        with open(build, "w") as f:
            f.write("#!/bin/sh\ntrue\n")
        os.chmod(build, 0o755)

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
        for args in ("--edit", "-e", "edit", "--unknown"):
            with self.subTest(config=args):
                why = self.hook(f"git config {args} && git push", "mine") or ""
                self.assertIn("ブランチや設定の変更", why)

    def test_never(self):
        for command, where in NEVER:
            with self.subTest(command=command, where=where):
                self.assertIn(APPROVAL, self.hook(command, where) or "")
        for command in UNKNOWN_GRAPHQL:
            with self.subTest(command=command):
                why = self.hook(command, "mine") or ""
                self.assertIn(GRAPHQL_UNKNOWN, why)
                self.assertNotIn(APPROVAL, why)

    def test_persistent_prefixes(self):
        for builtin in (":", "exec", "set", "trap", "unset", "times", "f"):
            definition = "f() { :; }; " if builtin == "f" else ""
            with self.subTest(builtin=builtin):
                command = f"sh -c '{definition}GIT_DIR=/tmp/x {builtin}; git push origin feature'"
                self.assertIn("GIT_DIR", self.hook(command, "mine") or "")
        why = self.hook("sh -c 'GH_REPO=other/theirs :; gh pr review 3 --approve'", "mine")
        self.assertIn(APPROVAL, why or "")
        self.assertIsNone(self.hook("sh -c 'GIT_DIR=/tmp/x npm test; git push origin feature'", "mine"))

    def test_git_message_options_and_path_arguments(self):
        for command in (
            'git commit -am "why?"', 'git commit -qm .git/config', 'git commit -sm .git/config',
            'git commit -m.git/config', 'git commit -aF .git/message', 'git commit -F.git/message',
            'git commit --message .git/config', 'git commit --file=.git/message',
            'git commit -C ".git/config"', 'git commit -ac ".git/config"',
            'git commit -am "--output=.git/config"',
            'git add home/.gitconfig && git commit -m x', 'git diff .gitmodules',
            'git commit -am "why?" -- home/.gitconfig', 'git checkout -- .gitmodules',
            'git notes add -m .git/config', 'git merge -m .git/config origin/main',
            'git revert -m 1 HEAD', 'git cherry-pick HEAD', 'git stash push -m .git/config',
            'git add docs/*.md && git commit -m x', 'git add ./docs/*.md',
            'rm -rf "$BUILD"', 'builder "$OUT"',
        ):
            with self.subTest(command=command):
                self.assertIsNone(self.hook(command + " && git push origin feature", "mine"))
        for command in ('git merge-file .git/config a b', 'git bundle create .git/config HEAD',
                        'cp e .git*/config', 'cp e "$CFG"'):
            with self.subTest(command=command):
                why = self.hook(command + " && git push origin feature", "mine") or ""
                self.assertIn("ブランチや設定の変更", why)

    def test_git_expands_in_command_and_risky_options(self):
        for command in ('git branch -D "$B"', 'git worktree remove "$WT"',
                        'git commit -m "$(cat message.txt)"', 'git grep needle -- "$FILE"'):
            with self.subTest(command=command):
                self.assertIsNone(self.hook(command, "mine"))
        for command in (
            'git "$CMD" origin feature', 'git -C "$DIR" status', 'git push origin "$BR"',
            # 引用しても、展開結果が --upload-pack=… なら Git がオプションとして読む。
            'git fetch origin "$BR"', 'git fetch origin "$BR" push',
            'git grep "`printf %s -O`" needle', 'git pull "$OPT"', 'git ls-remote "$OPT"',
            'git clone "$OPT"', 'git init "$OPT"', 'git archive "$OPT"',
            'git submodule "$ACTION"', 'git config "$OPT"',
        ):
            with self.subTest(command=command):
                self.assertIn("シェルの展開", self.hook(command, "mine") or "")
        for command in (
            """o=--exec; git rebase "$o" 'gh pr merge 1' HEAD~1""",
            """o=--upload-pack='gh pr merge 1'; git fetch "$o" origin""",
            """git rebase "$(printf -- --exec)" 'gh pr merge 1' HEAD~1""",
            """git bisect "$(echo run)" gh pr merge 1""",
        ):
            with self.subTest(command=command):
                self.assertIn("マージしない", self.hook(command, "mine") or "")

    def test_subshell_cd(self):
        for command in (
            "(cd ../mine); gh pr create -t x -b y",
            "(cd ../mine && git push origin feature)",
            "((cd ../mine)); gh pr create -t x -b y",
            "(pushd ../mine); gh pr create -t x -b y",
        ):
            with self.subTest(command=command):
                self.assertIn("ブランチや設定の変更", self.hook(command, "forked") or "")
        self.assertIsNone(self.hook("cd ../mine && gh pr create -t x -b y", "forked"))
        self.assertIsNone(self.hook("(cd ../mine); git status", "forked"))

    def test_shell_jobs_and_directory_stack(self):
        for command in (
            "cd ../mine | git push origin feature",
            "cd ../mine |& git push origin feature",
            "cd ../mine & git push origin feature",
            "cd ../mine && true & git push origin feature",
            "printf x |\n pushd ../mine; git push origin feature",
        ):
            with self.subTest(command=command):
                why = self.hook(command, "forked") or ""
                self.assertIn("ブランチや設定の変更", why)
                self.assertIn("push 先 origin", why)
        for command in ("popd; git push origin feature", "popd; gh pr create --title t --body b"):
            with self.subTest(command=command):
                self.assertIn("ブランチや設定の変更", self.hook(command, "mine") or "")
        self.assertIsNone(self.hook("cd ../mine && git push origin feature", "forked"))
        self.assertIsNone(self.hook("printf x & cd ../mine && git push origin feature", "forked"))
        self.assertIsNone(self.hook("popd; git status", "mine"))

    def test_git_internal_executable(self):
        for command in ("git-push origin HEAD:main", "git-core/git-push origin HEAD:main",
                        "/usr/libexec/git-core/git-push origin HEAD:main",
                        "command /usr/libexec/git-core/git-push origin HEAD:main"):
            with self.subTest(command=command):
                self.assertIn("直接実行は git コマンドの表にない", self.hook(command, "mine") or "")
        self.assertIsNone(self.hook("/usr/bin/git status", "mine"))
        self.assertIsNone(self.hook("gh-upstream pr view 3", "mine"))

    def test_zsh_equals_and_opaque_merge(self):
        for command in (
            "=gh pr merge 3", "sudo =gh pr merge 3", "sudo gh -R other/theirs pr merge 3",
            "xargs gh api -X PUT repos/me/mine/pulls/3/merge",
            "sudo gh api repos/me/mine/merges -f base=main",
            "echo 'gh pr merge 3' | bash -",
            """echo "gh api graphql -f query='mutation { mergeBranch(input:{}) { clientMutationId } }'" | sh""",
            """bash -c 'echo "gh pr merge 3" | sh -'""",
        ):
            with self.subTest(command=command):
                self.assertIn("マージしない", self.hook(command, "mine") or "")
        self.assertIn("既定ブランチ", self.hook("=git push origin main", "mine") or "")
        self.assertIsNone(self.hook("=git push origin feature && =gh pr view 3", "mine"))
        self.assertIsNone(self.hook("echo 'gh pr merge 3'", "mine"))
        self.assertNotIn("マージしない", self.hook("sudo gh pr view 3", "mine") or "")

    def test_opaque_non_merge_paths_and_pr_view(self):
        for command in (
            "flock /tmp/l git push origin fix/merge",
            "sudo gh api -f body=fix/merge repos/me/mine/issues/3/comments",
            "nix run github:cli/cli -- pr view 1 --json reviews",
        ):
            with self.subTest(command=command):
                self.assertIn("束ね役に ask", self.hook(command, "mine") or "")
        self.assertIsNone(self.hook("git push origin fix/merge", "mine"))

    def test_output_process_substitution(self):
        for command in ("echo 'gh pr review 3 -a -R other/theirs' > >(sh)",
                        "echo 'gh pr review 3 -a' | tee >(sh)"):
            with self.subTest(command=command):
                self.assertIn(APPROVAL, self.hook(command, "mine") or "")
        self.assertIn("マージしない", self.hook("echo 'gh pr merge 3' > >(sh)", "mine") or "")
        self.assertIn("シェルに標準入力で渡す中身",
                      self.hook("echo 'git push origin main' > >(bash)", "mine") or "")
        for command in ("echo hello > >(sh)", "echo 'gh pr merge 3' > >(cat)",
                        "echo 'gh pr merge 3' < <(sh)", """echo ">(sh) gh pr merge 3" """):
            with self.subTest(command=command):
                self.assertIsNone(self.hook(command, "mine"))

    def test_opaque_operations_use_whole_command(self):
        for command in (
            """sh -c "$(printf 'gh pr review 3 -a -R other/theirs')" """,
            "$(echo gh pr review 3 -a -R other/theirs)",
            "bash <<< $'gh pr review 3 -a -R other/theirs'",
            r"echo $'it\'s'; gh pr review 3 -a -R other/theirs",
        ):
            with self.subTest(command=command):
                self.assertIn(APPROVAL, self.hook(command, "mine") or "")
        for command in (r"echo $'it\'s'; gh pr merge 3", """sh -c "$(printf 'gh pr merge 3')" """):
            with self.subTest(command=command):
                self.assertIn("マージしない", self.hook(command, "mine") or "")
        self.assertIn("コマンドを読めなかった", self.hook(r"echo $'it\'s'", "mine") or "")
        self.assertIsNone(self.hook("echo 'gh pr review 3 -a -R other/theirs'", "mine"))

    def test_review_and_reopen_with_explicit_repository(self):
        for command in (
            "gh pr review 3 -a -R me/mine",
            "gh pr review https://github.com/me/mine/pull/3 -a",
            "gh pr reopen 3 -R me/mine",
            "gh pr reopen https://github.com/me/mine/pull/3",
            "gh issue reopen https://github.com/me/mine/issues/3",
        ):
            with self.subTest(command=command):
                self.assertIsNone(self.hook(command, "multi"))
        for command in ("gh pr review 3 -a", "gh pr review 3 -a -R other/theirs",
                        "gh pr review https://github.com/other/theirs/pull/3 -a",
                        "GH_REPO=other/theirs gh pr review 3 -a -R me/mine"):
            with self.subTest(command=command):
                self.assertIn(APPROVAL, self.hook(command, "multi") or "")
        for command in ("gh pr reopen 3", "gh pr reopen 3 -R other/theirs",
                        "gh issue reopen https://github.com/other/theirs/issues/3"):
            with self.subTest(command=command):
                self.assertIn("再開", self.hook(command, "multi") or "")

    def test_wrapped_read_only_search(self):
        for command in (
            'git ls-files | xargs grep -n "gh pr merge"',
            'xargs printf "%s" "git and push"',
            'git ls-files | xargs -I {} grep -n "gh pr merge" {}',
            "find . -name '*.md' -exec grep -n 'gh pr review' {} +",
            r"find . -name '*.md' -exec grep -n 'gh pr merge' {} \;",
            "find . -name '*.md' -exec grep -n 'gh pr merge' {} ';'",
            "fd . -x grep 'gh pr merge'",
            "fd --exclude fixtures -H . -x grep 'gh pr merge'",
        ):
            with self.subTest(command=command):
                self.assertIsNone(self.hook(command, "mine"))
        self.assertIn("マージしない", self.hook("xargs grep -n gh pr merge", "mine") or "")
        command = r"find . -exec grep 'gh pr review' {} \; -exec gh pr merge 3 \;"
        self.assertIn("マージしない", self.hook(command, "mine") or "")

    def test_stdin_inputs_and_expanded_executable(self):
        for suffix in ("gh pr review 3 --comment -b hi",
                       """gh api graphql -f query='query { viewer { login } }'"""):
            with self.subTest(suffix=suffix):
                self.assertIn("シェルに標準入力で渡す中身", self.hook("bash < setup.sh && " + suffix, "mine") or "")
                self.assertIsNone(self.hook("bash ./setup.sh && " + suffix, "mine"))
        self.assertIn("シェルに標準入力で渡す中身",
                      self.hook("cat setup.sh | bash && gh pr review 3 --comment -b hi", "mine") or "")
        for command in ("$G pr merge 3", 'bash <<< "gh pr merge 3"',
                        "bash <<'EOF'\ngh pr merge 3\nEOF"):
            with self.subTest(command=command):
                self.assertIn("マージしない", self.hook(command, "mine") or "")
        self.assertIn(APPROVAL, self.hook('"$G" pr review 3 --approve -R other/x', "mine") or "")
        self.assertIn("束ね役に ask", self.hook('"$G" pr view 3', "mine") or "")
        command = "bash < setup.sh && cat <<'EOF'\ngh pr merge 3\nEOF"
        self.assertIn("マージしない", self.hook(command, "mine") or "")

    def test_shell_stdin_literal_and_expanded(self):
        for command in ("echo 'echo hello' | sh", "printf '%s\\n' 'git status' | bash",
                        'bash <<< "echo hello"', """echo 'echo "$HOME"' | bash""",
                        "bash < install.sh", "cat install.sh | sh", "curl https://example.invalid/install.sh | sh",
                        'echo $(echo hello) | bash', 'bash <<< "$X"', 'bash <<EOF\n$CMD\nEOF'):
            with self.subTest(command=command):
                self.assertIsNone(self.hook(command, "mine"))
        for command in ("""CMD='git push origin feature'; echo "$CMD" | bash""",
                        "echo 'git push origin feature' | tee /dev/null | bash",
                        "echo 'git push origin feature' | bash --login",
                        "bash -l <<'EOF'\ngit push origin feature\nEOF"):
            with self.subTest(command=command):
                self.assertIn("シェルに標準入力で渡す中身", self.hook(command, "mine") or "")
        self.assertIn("マージしない", self.hook('bash <<< "gh pr merge $ID"', "mine") or "")
        self.assertIn("マージしない", self.hook("echo $(printf %s 'gh pr merge 3') | bash", "mine") or "")
        self.assertIn(APPROVAL, self.hook("sh <<'EOF'\ngh pr review 3 --approve\nEOF", "mine") or "")
        command = "cd ../forked && bash <<'EOF'\ngit push origin feature\nEOF"
        self.assertIn("push 先 origin", self.hook(command, "mine") or "")

    def test_opaque_stdin_uses_whole_command(self):
        for command in (
            "echo 'gh pr merge 1' | cat | bash", "echo 'gh pr merge 1' | tee /dev/null | bash",
            r"printf '%s\n' 'gh pr merge 1' | tr -d '\n' | bash",
            "cat <<'EOF' | bash\ngh pr merge 1\nEOF",
            "echo 'gh pr merge 1' | (bash)", "echo 'gh pr merge 1' | (printf x; bash)",
            "echo 'gh pr merge 1' | sudo -s", "echo 'gh pr merge 1' | sudo -i",
            "echo 'gh pr merge 1' | su", "echo 'gh pr merge 1' | ssh host",
            "echo 'gh pr merge 1' | script /dev/null", "echo 'gh pr merge 1' | bash -c 'bash'",
            "echo 'gh pr merge 1' | sh -c 'cat | sh'",
            r"echo 'true \x27; gh pr merge 1; \x27' | bash",
            r"echo -E 'true \x27; gh pr merge 1; \x27' | bash",
            r"printf '\0143; gh pr merge 1\n' | bash",
            r"""x="'; gh pr merge 1; '"; echo true \' $x \#\' | bash""",
            r"""x='"; gh pr merge 1; "'; echo true \" $x \#\" | bash""",
            'exec_cmd="gh pr merge 1"; echo "$exec_cmd" | bash',
        ):
            with self.subTest(command=command):
                self.assertIn("マージしない", self.hook(command, "mine") or "")
        self.assertIn(APPROVAL, self.hook("ssh host <<< 'gh pr review 1 --approve'", "mine") or "")
        self.assertIn("シェルに標準入力で渡す中身",
                      self.hook("(bash) < setup.sh && gh pr view 1", "mine") or "")
        self.assertIsNone(self.hook(r"echo 'true \x27' | cat | bash", "mine"))
        self.assertIsNone(self.hook(r"""x=hello; echo true \' $x \#\' | bash""", "mine"))

    def test_wrapped_shell_heredocs(self):
        for prefix in ("flock /tmp/x bash", "setsid bash", "ssh host", "sudo -s"):
            with self.subTest(prefix=prefix):
                self.assertIn("マージしない", self.hook(prefix + " <<'EOF'\ngh pr merge 3\nEOF", "mine") or "")
                self.assertIn("シェルに標準入力で渡す中身",
                              self.hook(prefix + " <<'EOF'\ngit status\nEOF", "mine") or "")
                self.assertIsNone(self.hook(prefix + " <<'EOF'\nprintf x\nEOF", "mine"))
        self.assertIsNone(self.hook("eval 'printf hello' <<'EOF'\ngh pr merge 3\nEOF", "mine"))

    def test_shell_startup_options(self):
        for options in ("-i --rcfile /tmp/rc", "-ic", "-l", "--login", "--rcfile /tmp/rc",
                        "--init-file /tmp/rc"):
            with self.subTest(options=options):
                prefix = "bash " + (options if options == "-ic" else options + " -c")
                self.assertIn("起動ファイル", self.hook(prefix + " 'git push origin feature'", "mine") or "")
                self.assertIsNone(self.hook(prefix + " 'printf hello'", "mine"))
        self.assertIsNone(self.hook("bash --norc -c 'git push origin feature'", "mine"))

    def test_shell_directory_changes(self):
        for cmd in ("eval 'cd ../mine'", "bash -c 'pushd ../mine'", "sh -c 'popd'", "../mine", "./some-dir/"):
            with self.subTest(cmd=cmd):
                self.assertIn("ブランチや設定の変更", self.hook(cmd + " && git push origin feature", "forked") or "")
                self.assertIsNone(self.hook(cmd + " && git status", "forked"))
        self.assertIsNone(self.hook("chdir ../mine && git push origin feature", "forked"))
        self.assertIn("push 先 origin", self.hook("chdir ../forked && git push origin feature", "mine") or "")
        self.assertIn("束ね役に ask", self.hook("source dir.sh && git push origin feature", "mine") or "")

    def test_directory_command_options(self):
        for command in ("cd -P", "cd -L -e -@", "cd --", "pushd -P --"):
            with self.subTest(command=command):
                self.assertIsNone(self.hook(command + " ../mine && git push origin feature", "forked"))
        self.assertIn("ブランチや設定の変更", self.hook("cd - && git push origin feature", "mine") or "")
        self.assertIsNone(self.hook("cd - && git status", "mine"))
        self.assertIsNone(self.hook("./build.sh && git push origin feature", "mine"))
        self.assertIsNone(self.hook("/usr/bin/true && git push origin feature", "mine"))

    def test_source_stdin_and_trap(self):
        for command in (". /dev/stdin <<< 'gh pr merge 3'", "source /dev/fd/0 <<< 'gh pr merge 3'",
                        "source /proc/self/fd/0 <<'EOF'\ngh pr merge 3\nEOF", "trap 'gh pr merge 3' EXIT",
                        "trap -- 'gh pr merge 3' EXIT"):
            with self.subTest(command=command):
                self.assertIn("マージしない", self.hook(command, "mine") or "")
        self.assertIsNone(self.hook('. /dev/stdin <<< "$CMD"', "mine"))
        self.assertIn("シェルに標準入力で渡す中身", self.hook(". /dev/stdin <<< 'git status'", "mine") or "")
        self.assertIsNone(self.hook("trap 'git status' EXIT", "mine"))
        self.assertIsNone(self.hook("trap -- -p EXIT; trap -l", "mine"))

    def test_tag_creation_before_push(self):
        for tag in ("git tag v1", "git tag -a v1 -m release"):
            with self.subTest(tag=tag):
                self.assertIn("タグの push", self.hook(tag + " && git push origin v1", "mine") or "")
        for tag in ("git tag", "git tag -l v1", "git tag --delete v1", "git tag v1 -d", "git tag -v v1"):
            with self.subTest(tag=tag):
                self.assertIsNone(self.hook(tag + " && git push origin feature", "mine"))
        self.assertIsNone(self.hook("git tag -am .git/config v1", "mine"))

    def test_push_requires_local_branch_source(self):
        for command in (
            "git update-ref refs/tags/v9 HEAD && git push origin v9",
            "git fetch upstream refs/tags/v9:refs/tags/v9 && git push origin v9",
            "git fetch upstream --tags && git push origin v9",
            "git push origin v9",
            "git push origin v9:feature",
            "git push origin refs/heads/feature:feature",
            "git push origin HEAD~1:feature",
            "git branch -M f2 && git push origin f2",
            "git branch f2; git push origin f2",
            "git branch f2 && git branch -D f2 && git fetch upstream --tags && git push origin f2",
            "git -C ../multi branch f2 && git push origin f2",
        ):
            with self.subTest(command=command):
                self.assertIn("push の元が手元のブランチと確かめられない",
                              self.hook(command, "mine") or "")
        for command in (
            "git push origin feature", "git push origin feature:new-feature",
            "git push origin HEAD:feature", "git push origin @:feature",
            "git checkout -b f2 && git push -u origin f2",
            "git checkout -B f2 && git push -u origin f2",
            "git switch -c f2 && git push -u origin f2",
            "git switch -C f2 && git push -u origin f2",
            "git branch f2 && git status && git push origin f2",
        ):
            with self.subTest(command=command):
                self.assertIsNone(self.hook(command, "mine"))
        with tempfile.TemporaryDirectory(dir=self.ws) as repo:
            self.init_fixture_repo(repo)
            git = ["git", "-C", repo]
            subprocess.run(git + ["remote", "add", "origin", "https://github.com/me/mine"], check=True)
            subprocess.run(git + ["update-ref", "refs/tags/v9", "HEAD"], check=True)
            self.assertIn("push の元が手元のブランチと確かめられない",
                          self.hook("git push origin v9", repo) or "")

    def test_graphql_mutation_with_open_state(self):
        for operation in ('updatePullRequest(input:{pullRequestId:"PR_x", state: OPEN})',
                          'updateIssue(input:{id:"I_x", state: open})',
                          'updateIssue(input:{id:"I_x", state: $state})'):
            with self.subTest(operation=operation):
                cmd = f"gh api graphql -f query='mutation {{ {operation} {{ clientMutationId }} }}'"
                self.assertIn("再開する PR・issue", self.hook(cmd, "mine") or "")
        for query in ('mutation { updateIssue(input:{id:"I_x", state: CLOSED}) { clientMutationId } }',
                      'query { repository(owner:"me", name:"mine") { issues(states: OPEN) { totalCount } } }',
                      'mutation { updateIssue(input:{id:"I_x", title:"state: OPEN"}) { clientMutationId } }'):
            with self.subTest(query=query):
                self.assertIsNone(self.hook(f"gh api graphql -f query='{query}'", "mine"))

    def test_graphql_mutation_variable_arguments(self):
        query = "mutation($i: UpdatePullRequestInput!){ updatePullRequest(input:$i){ clientMutationId } }"
        command = f"gh api graphql -f query='{query}' -F 'i[pullRequestId]=X' -f 'i[state]=OPEN'"
        self.assertIn("mutation の変数引数", self.hook(command, "mine") or "")
        query = "mutation($i: AddPullRequestReviewInput!){ addPullRequestReview(input:$i){ clientMutationId } }"
        self.assertIn(APPROVAL, self.hook(f"gh api graphql -f query='{query}' -F 'i[event]=APPROVE'", "mine") or "")
        query = "query($n: Int!){ search(query:\"repo:me/mine\", type:ISSUE, first:$n){ issueCount } }"
        self.assertIsNone(self.hook(f"gh api graphql -f query='{query}' -F n=3", "mine"))
        query = 'mutation($unused: Int){ updateIssue(input:{id:"I_x", state:CLOSED}){ clientMutationId } }'
        self.assertIsNone(self.hook(f"gh api graphql -f query='{query}'", "mine"))

    def test_double_quoted_stdin_backslash_pairs(self):
        command = r'b=main; bash <<< "git push origin feature:\\$b"'
        self.assertIn("シェルに標準入力で渡す中身", self.hook(command, "mine") or "")
        self.assertIsNone(self.hook(r"""bash <<< "echo '\$b'; git status" """, "mine"))

    def test_shell_alias_definitions(self):
        for command in (
            "alias p='git push origin main'; eval p",
            "alias -g P='git push origin main'",
            "alias -s gitfile='git push origin main'",
            "alias -- -p='git push origin main'",
            "alias p=echo; eval 'git status'",
            "alias p=echo; source safe.sh; git status",
            "alias p=echo; . safe.sh; gh pr view 3",
            "alias p=echo; bash -c 'git status'",
        ):
            with self.subTest(command=command):
                self.assertIn("alias の定義", self.hook(command, "mine") or "")
        self.assertIn("マージしない", self.hook("alias p='gh pr merge 3'; eval p", "mine") or "")
        self.assertIn(APPROVAL, self.hook("alias -g P='gh pr review 3 -a -R other/theirs'", "mine") or "")
        for command in ("alias p=echo; eval 'echo hello'", "alias p=echo; git status",
                        "alias p; bash -c 'git status'"):
            with self.subTest(command=command):
                self.assertIsNone(self.hook(command, "mine"))

    def test_graphql_review_and_reopen_reasons(self):
        graphql = "gh api graphql -f query='mutation { %s { clientMutationId } }'"
        comment = graphql % 'addPullRequestReview(input:{pullRequestId:"x", event: COMMENT})'
        self.assertIsNone(self.hook(comment, "mine"))
        self.assertIn("シェルに標準入力で渡す中身", self.hook("bash < setup.sh && " + comment, "mine") or "")
        approve = graphql % 'addPullRequestReview(input:{pullRequestId:"x", event: APPROVE})'
        self.assertIn(APPROVAL, self.hook(approve, "mine") or "")
        self.assertIn("再開", self.hook(graphql % 'reopenPullRequest(input:{pullRequestId:"x"})', "mine") or "")

    def test_indented_env_and_activation_script(self):
        self.assertIsNone(self.hook("op run --env-file=op.env -- gh pr view 3", "mine"))
        self.assertIsNone(self.hook("source indented.sh && git status", "mine"))
        # activate は関数を定義できるシェルスクリプトなので、環境の安全性を確かめられない。
        self.assertIn("名前や設定ファイルを読めないもの",
                      self.hook("source .venv/bin/activate && git status", "mine") or "")

    def test_shell_command_options(self):
        for prefix in ("bash -c --", "bash +x -c", "bash -ce -o errexit --", "bash -co errexit --",
                       "bash -O extglob -c", "bash -cO extglob --", "bash +O extglob -c",
                       "bash --rcfile /dev/null -c", "bash --init-file /dev/null -c"):
            with self.subTest(prefix=prefix):
                why = self.hook(f"{prefix} 'gh pr merge 1'", "mine") or ""
                self.assertIn("マージしない", why)
        self.assertIn("既定ブランチ", self.hook("sh -ce -- 'git push origin main'", "mine") or "")
        for prefix in ("bash --unknown -c", "bash -o -c", "bash -O -c"):
            with self.subTest(prefix=prefix):
                why = self.hook(f"{prefix} 'gh pr merge 1'", "mine") or ""
                self.assertIn("マージしない", why)

    def test_git_chdir_expands_home(self):
        with patch.dict(os.environ, HOME=self.ws):
            self.assertIsNone(self.hook("git -C ~/mine push origin feature", "forked"))

    def test_push_settings(self):
        cases = [
            ([], "git push origin feature", None),
            ([("submodule.recurse", "true")], "git push origin feature",
             "push の設定 submodule.recurse が表にない形"),
            ([("submodule.recurse", "invalid")], "git push origin feature",
             "push の設定 submodule.recurse が表にない形"),
            *[([("submodule.recurse", value)], "git push origin feature", None)
              for value in ("false", "no", "off", "0", "FALSE")],
            ([("push.default", "current")], "git push", None),
            ([("push.default", "simple"), ("branch.feature.merge", "refs/heads/other")], "git push", None),
            ([("push.default", "matching")], "git push origin HEAD", "push.default"),
            ([("push.default", "upstream")], "git push origin", "push.default"),
            ([("remote.origin.push", "feature:main")], "git push origin", "remote.origin.push"),
            ([("remote.origin.push", "feature:main")], "git push origin @", "remote.origin.push"),
            ([("remote.origin.push", "feature:main")], "git push origin feature", "remote.origin.push"),
            ([("remote.origin.pushurl", "https://github.com/me/mine"),
              ("remote.origin.pushurl", "https://github.com/other/theirs")], "git push", "URL が1つに決まらない"),
            ([("remote.origin.url", "https://github.com/other/theirs")],
             "git push origin feature", "URL が1つに決まらない"),
            ([("remote.origin.url", "https://github.com/other/theirs"),
              ("remote.origin.pushurl", "https://github.com/me/mine")], "git push origin feature", None),
            ([("remote.origin.mirror", "true")], "git push", "remote.origin.mirror"),
            ([("remote.origin.receivepack", "git-receive-pack")], "git push origin feature", "remote.origin.receivepack"),
            ([("remote.bk.url", "https://github.com/me/mine"), ("remote.bk.mirror", "true")],
             "git push bk", "remote.bk.mirror"),
            ([("push.followTags", "true")], "git push origin feature", "push.followtags"),
            ([("remote.origin.tagOpt", "--no-tags"), ("push.autoSetupRemote", "true"), ("push.gpgSign", "false"),
              ("remote.origin.backup.mirror", "true")], "git push origin feature", None),
            ([("remote.pushDefault", "upstream")], "git push", "push 先 upstream"),
            ([("remote.pushDefault", "upstream")], "git push origin feature", None),
            ([("remote.pushDefault", "upstream"), ("branch.feature.pushRemote", "origin")], "git push", None),
            ([("remote.pushDefault", "origin"), ("branch.feature.pushRemote", "upstream")],
             "git push", "push 先 upstream"),
            ([("branch.feature.pushRemote", "missing")], "git push", "push 先 missing"),
        ]
        for settings, command, reason in cases:
            with self.subTest(settings=settings, command=command), tempfile.TemporaryDirectory(dir=self.ws) as repo:
                self.init_fixture_repo(repo)
                for key, value in [
                    ("remote.origin.url", "https://github.com/me/mine"),
                    ("remote.upstream.url", "https://github.com/other/theirs"),
                    ("branch.feature.remote", "origin"),
                ] + settings:
                    subprocess.run(["git", "-C", repo, "config", "--local", "--add", key, value], check=True)
                why = self.hook(command, repo)
                if reason is None:
                    self.assertIsNone(why)
                else:
                    self.assertIn(reason, why or "")

    def test_nested_source_is_unknown(self):
        why = self.hook("source nested.sh && git status", "mine") or ""
        self.assertIn("名前や設定ファイルを読めないもの", why)
        self.assertNotIn("__file__", why)
        self.assertNotIn("missing.sh", why)

    def test_effective_push_default(self):
        with tempfile.TemporaryDirectory(dir=self.ws) as repo:
            self.init_fixture_repo(repo)
            subprocess.run(["git", "-C", repo, "config", "--local", "remote.origin.url",
                            "https://github.com/me/mine"], check=True)
            global_config = os.path.join(repo, "global.gitconfig")
            with patch.dict(os.environ, GIT_CONFIG_GLOBAL=global_config, GIT_CONFIG_NOSYSTEM="1"):
                for global_value, local_value in (("matching", "simple"), ("current", "matching")):
                    with self.subTest(global_value=global_value, local_value=local_value):
                        subprocess.run(["git", "config", "--file", global_config, "push.default", global_value],
                                       check=True)
                        subprocess.run(["git", "-C", repo, "config", "--local", "push.default", local_value],
                                       check=True)
                        why = self.hook("git push", repo)
                        if local_value == "simple":
                            self.assertIsNone(why)
                        else:
                            self.assertIn("push.default", why or "")

    def test_global_submodule_recurse(self):
        with tempfile.TemporaryDirectory(dir=self.ws) as tmp:
            global_config = os.path.join(tmp, "global.gitconfig")
            with patch.dict(os.environ, GIT_CONFIG_GLOBAL=global_config, GIT_CONFIG_NOSYSTEM="1"):
                for value, reason in (("true", "push の設定 submodule.recurse が表にない形"), ("false", None)):
                    with self.subTest(value=value):
                        subprocess.run(["git", "config", "--file", global_config, "submodule.recurse", value],
                                       check=True)
                        why = self.hook("git push origin feature", "mine")
                        if reason is None:
                            self.assertIsNone(why)
                        else:
                            self.assertIn(reason, why or "")
