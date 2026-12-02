"""desk-hook.py が、取り返しのつかない外向きの操作(硬い柵)だけを止めることの試験。

repo のルートで `python3 -m unittest discover -s plugins/orca-desk/tests -v`。
0.4.0 から、hook が止めるのは次だけ。ほかの gh の書き込み(issue・コメント・run rerun・pr ready・ラベルなど)と
読むだけの gh は、一覧に頼らずに通し、settings.json の allow / deny と auto mode に任せる。

- 既定ブランチへの push、force push、ブランチ・タグの削除、タグの push、一括の push
- マージ(gh pr merge、gh api のマージ、graphql の mergePullRequest など)と、マージ予約のラベル
- 他人のリポジトリ・フォークから upstream への push・PR
- 既定ブランチを書き換える gh(repo sync・merge-upstream)と、gh 越しの ref・ファイルの書き換え(push と同じ)
- 中身を確かめられない包み(bash -c・xargs・パイプでシェルへ・GH_REPO= など・gh の別名や拡張)
"""
import json
import os
import unittest

from test_desk_hook_pr_edit import HookCase

# 0.3 では上げていたが、0.4.0 からは hook では止めないもの。
PASS = [
    # 読むだけ(一覧に無いものも)
    "gh repo list",
    "gh repo list shiroinock --limit 100 --json name",
    "gh pr view 3 --comments",
    "gh run view 123 --log-failed",
    "gh api repos/me/mine/pulls/3/comments",
    "gh api -X GET search/issues -f q=x",
    "gh api graphql -f query='query { viewer { login } }'",
    "gh gist list",
    "gh label edit bug --description x",
    "gh label create needs-review",
    "gh alias list",
    "gh api --paginate repos/me/mine/issues",
    "gh api -i repos/me/mine",
    # 引用符の中の変数・コマンド置換を、値として安全な位置や読むだけのコマンドで使う
    'gh pr create --title x --body "$(cat body.md)"',
    "gh pr create --title x --body \"$(cat <<'EOF'\n本文(括弧 ) を含む\nEOF\n)\"",
    'gh pr view "$n" --json title',
    'for n in 1 2; do gh pr view "$n"; done',
    'gh api "repos/me/mine/issues/$N/comments"',
    'gh pr edit 3 --body-file "$F"',
    'gh pr comment 3 --body "$MSG"',
    "gh pr view 3 --json body --jq '.body'",
    "gh config get git_protocol",
    "gh cache list",
    "gh --version",
    # 取り返しのつく書き込み
    "gh issue create --title x --body y",
    "gh issue edit 40 --body-file body.md",
    "gh issue comment 40 --body x",
    "gh issue close 40",
    "gh pr comment 3 --body x",
    "gh pr ready 3",
    "gh pr ready 3 --undo",
    "gh pr close 3",
    "gh pr review 3 --comment -b x",
    "gh run rerun 123",
    "gh run rerun 123 --failed",
    "gh workflow run ci.yml",
    "gh label create x",
    "gh release view v1",
    "gh release delete v1 -y",
    "gh pr close 3 --comment x",
    "gh pr comment 3 --body x -R other/theirs",
    "gh api -X POST repos/me/mine/issues/3/comments -f body=x",
    "gh api repos/{owner}/{repo}/issues/3/labels -f 'labels[]=bug'",
    "gh api graphql -f query='mutation { addComment(input: {subjectId: \"x\", body: \"y\"}) { clientMutationId } }'",
    "gh api -X POST repos/me/mine/pulls -f head=x -f base=main",
    "gh api -X POST repos/{owner}/{repo}/pulls -f head=x -f base=main",
    # codex-review:よく似た別のラベル、issue の本文の書き換え
    "gh pr edit 42 --add-label マージ予約候補",
    "gh api repos/me/mine/issues/3/labels -f 'labels[]=マージ予約候補'",
    "gh api -X PATCH repos/me/mine/issues/3 -f body=\"$BODY\"",
    "gh api graphql -f query='query($n: Int!) { repository(owner: \"me\", name: \"mine\") { pullRequest(number: $n) { title } } }' -F n=3",
    # 前もって OK の push
    "git push origin feature",
    # #45 のレビュー(27dbab7):置換の中の heredoc の本文に ' があっても、PR の作成は通す
    "gh pr create --title x --body \"$(cat <<'EOF'\nThis doesn't break\nEOF\n)\"",
    "gh pr edit 3 --title \"$T\"",
    "nix run nixpkgs#gh -- pr view \"$N\"",
    # #45 のレビュー(b1bd2a5):ふだんの形は通す
    "gh pr edit 3 --title \"-$T\"",
    "gh pr create --title x \\\n  --body \"$B\"",
    "gh api --hostname github.com -X POST repos/me/mine/pulls -f head=x -f base=main",
    # #45 のレビュー(15e4f7e):安全なオプションを = で書いた値の展開、issue の作成
    "gh pr create --title x --body=\"$(cat body.md)\"",
    "gh pr edit 3 --title=\"$T\"",
    "gh api repos/me/mine/issues -f title=x -f 'labels[]=bug'",
    # #45 のレビュー(36f79b1):値を取るオプションのあとの安全なオプション
    "gh pr create --base main --title \"$T\" --body \"$B\"",
    "gh pr edit 3 --add-label bug --body \"$B\"",
    "gh pr create --draft --title \"$T\"",
    "gh pr edit 3 -F \"$F\"",
    "gh pr create -t x -F \"$F\"",
    # #45 のレビュー(c327487):読むだけの gh の引用符の外の展開、リダイレクトの先
    "for n in 1 2 3; do gh pr view $n; done",
    "gh run view $RUN_ID --log-failed",
    "gh pr view 3 --json files --jq .files[].path",
    "gh api repos/me/mine/pulls/3/comments --paginate > \"$OUT\"",
    "gh pr create --title x --body y > \"$LOG\" 2>&1",
    # #45 のレビュー(7f7d997):読むだけの gh search・ruleset の展開、引数に gh・git を書いただけのコマンド
    "gh search issues \"$Q\"",
    "gh search prs $Q",
    "gh ruleset view $ID",
    "grep -rn gh \"$DIR\"",
    "rg -n git \"$F\"",
    # #45 のレビュー(2bc217f):git だけに editor を渡すのは止めない
    "GIT_EDITOR=true git rebase --continue",
    "EDITOR=vim git commit",
    "gh agent-task list",
    "gh api 'repos/{owner}/{repo}/branches/{branch}'",
    "gh issue edit 5 --add-assignee @me",
    "gh api -X POST repos/me/mine/issues/5/assignees -f 'assignees[]=me'",
    "gh issue develop 3 --list",
    "gh issue develop 3 --list=true",
    "gh repo set-default --view",
    "gh pr checkout 3 && git status",
    "gh repo set-default --view && git push origin feature",
    "git commit -m clone && git push origin feature",
    "git add submodule && git push origin feature",
    "git submodule status && git push origin feature",
    'gh pr create --title x --body "$B"',
    'gh pr comment 3 --body "$(cat body.md)"',
    'gh pr edit 3 --body "$(cat <<\'EOF\'\nmail@example.com と A[@] の話\nEOF\n)"',
    "git --no-pager log -1",
    "git --no-pager push origin feature",
    "ls ~/src && git status",
    "ls ~ && git status",
    "(cd sub && git status) && gh pr view 3",
    "if (git diff --quiet); then gh pr view 3; fi",
    "A=(x y); git status",
    "diff <(git show HEAD:a) b",
    'gh pr create --title "x (y)" --body "~m (z)"',
    "gh api 'repos/{owner}/{repo}/pulls/3'",
    "gh api repos/{owner}/{repo}/pulls/3",
    "gh api -X POST repos/{owner}/{repo}/issues/3/comments -f body=x",
    "git status < /dev/null && gh pr view 3",
    "gh pr edit 3 --body 'function と setopt と options[x] の話'",
    "if (git diff --quiet); then git push origin feature; fi",
    "{ git status; } 2>&1",
    "git log HEAD~3 --oneline",
    "git push origin feature # 作業ブランチ",
    "gh repo create me/newrepo --private",
]

# 止めるもの。2つ目は理由の文に入るはずの言葉。
REFUSE = [
    # push
    ("git push origin main", "既定ブランチ"),
    ("git push origin HEAD:main", "既定ブランチ"),
    ("git push origin feature:refs/heads/main", "既定ブランチ"),
    ("git push --force origin feature", "force"),
    ("git push --force-with-lease origin feature", "force"),
    ("git push -f origin feature", "force"),
    ("git push origin +feature", "force"),
    ("git push origin --delete feature", "削除"),
    ("git push origin :feature", "削除"),
    ("git push --all origin", "一括"),
    ("git push --mirror origin", "一括"),
    ("git push --tags origin", "一括"),
    ("git push upstream feature", "自分のリポジトリ"),
    ("git -C ../forked push origin feature", "自分のリポジトリ"),
    # マージ
    ("gh pr merge 3", "マージしない"),
    ("gh pr merge 3 --auto --merge", "マージしない"),
    ("gh -R me/mine pr merge 3", "マージしない"),
    ("gh api -X PUT repos/me/mine/pulls/3/merge", "マージしない"),
    ("gh api --method=PUT /repos/{owner}/{repo}/pulls/3/merge", "マージしない"),
    ("gh api -XPUT https://api.github.com/repos/me/mine/pulls/3/merge", "マージしない"),
    ("gh api repos/me/mine/merges -f base=main -f head=feature", "マージしない"),
    ("gh api graphql -f query='mutation { mergePullRequest(input: {pullRequestId: \"x\"}) { clientMutationId } }'",
     "マージしない"),
    ("gh api graphql -f query='mutation { enablePullRequestAutoMerge(input: {}) { clientMutationId } }'",
     "マージしない"),
    # マージ予約のラベル
    ("gh pr edit 3 --add-label マージ予約", "マージ予約"),
    ("gh api repos/me/mine/issues/3/labels -f 'labels[]=マージ予約'", "マージ予約"),
    ("gh api repos/me/mine/issues/3/labels --input labels.json", "マージ予約"),
    ("gh api graphql -f query='mutation { addLabelsToLabelable(input: {}) { clientMutationId } }'", "graphql"),
    # 他人のリポジトリ・フォークから upstream への PR
    ("gh pr create -R other/theirs --title x --body y", "自分のリポジトリ"),
    ("gh api -X POST repos/other/theirs/pulls -f head=me:x -f base=main", "自分のリポジトリ"),
    ("gh api -X POST repos/me/forked/pulls -f head=x -f base=main", "自分のリポジトリ"),
    # 取り返しのつかない gh
    ("gh repo sync me/forked", "repo sync"),
    ("gh api -X POST repos/me/forked/merge-upstream -f branch=main", "merge-upstream"),
    ("gh api -X PATCH repos/me/mine/git/refs/heads/main -f sha=abc -F force=true", "ref"),
    ("gh api -X DELETE repos/me/mine/git/refs/heads/feature", "ref"),
    ("gh api -X PUT repos/me/mine/contents/README.md -f message=x -f content=eA==", "ref"),
    ("gh api graphql -f query='mutation { createCommitOnBranch(input: {}) { commit { oid } } }'", "graphql"),
    ("gh api graphql -F query=@mutation.graphql", "graphql"),
    ("gh api -X PUT \"$ENDPOINT\"", "確かめられない"),
    # codex-review:変数の本文、マージキュー、graphql の PR 作成、issue の PATCH のラベル
    ("gh api graphql -f query=\"$Q\"", "graphql"),
    ("gh api graphql -f query=\"$(cat merge.graphql)\"", "graphql"),
    ("gh api graphql -f query='mutation { enqueuePullRequest(input: {}) { clientMutationId } }'", "マージしない"),
    ("gh api graphql -f query='mutation { createPullRequest(input: {}) { clientMutationId } }'", "graphql"),
    ("gh api -X PATCH repos/me/mine/issues/3 -f 'labels[]=マージ予約'", "マージ予約"),
    ("gh api -X PATCH repos/me/mine/issues/3 -f \"labels[]=$L\"", "マージ予約"),
    ("gh api -X PATCH repos/me/mine/issues/3 --input patch.json", "マージ予約"),
    ("gh pr edit 3 --add-label 'bug, マージ予約'", "マージ予約"),
    # #45 のレビュー:graphql の先の書き方・本文の一部が変数・labelIds・変数の書き込み先・gh 越しのブランチとタグ
    ("gh api /graphql -f query='mutation { mergePullRequest(input: {}) { clientMutationId } }'", "マージしない"),
    ("gh api https://api.github.com/graphql -f query='mutation { mergePullRequest(input: {}) { clientMutationId } }'",
     "マージしない"),
    ("gh api GraphQL -f query='mutation { mergePullRequest(input: {}) { clientMutationId } }'", "マージしない"),
    ("gh api -X POST https://ghe.example.com/api/graphql -f query=x", "書き込み先"),
    ('gh api graphql -f query="mutation { $Q"', "シェルが展開"),
    ('gh api graphql -f query="mutation { $(cat q) }"', "graphql"),
    ("gh api graphql -f query=$'mutation { \\x6dergePullRequest(input: {}) { clientMutationId } }'", "展開"),
    ('gh api graphql -f query=$"mutation { x }"', "展開"),
    ("gh api graphql -f query='mutation { updatePullRequest(input: {labelIds: [\"x\"]}) { clientMutationId } }'",
     "graphql"),
    ('gh api -X PUT "repos/$R/pulls/3/merge"', "書き込み先"),
    ('gh api -X PUT "repos/me/mine/pulls/3/merg${E}e"', "書き込み先"),
    # #45 のレビュー(2回目):サブコマンドの別名、まとめた短いオプション、repositories/<id> の先
    ("gh pr new -R other/theirs --title x --body y", "自分のリポジトリ"),
    ("gh pr new --title x --body y --label マージ予約", "マージ予約"),
    ("gh issue new --title x --label マージ予約", "マージ予約"),
    ("gh ext exec merge-all", "拡張"),
    ("gh pr create -dR other/theirs --title x --body y", "自分のリポジトリ"),
    ("gh pr create -dRother/theirs --title x --body y", "自分のリポジトリ"),
    ("gh pr create -dl マージ予約 --title x --body y", "マージ予約"),
    ("gh pr create -dlマージ予約 --title x --body y", "マージ予約"),
    ("gh api -X PUT repositories/123/pulls/3/merge", "マージしない"),
    ("gh api -X PATCH repositories/123/git/refs/heads/main -f sha=x -F force=true", "ref"),
    ("gh api -X POST repositories/123/pulls -f head=x -f base=main", "自分のリポジトリ"),
    ("gh api -X PUT Repos/me/mine/Pulls/3/Merge", "マージしない"),
    ("gh api -X PUT 'repos/me/mine/pulls/3/merge#x'", "マージしない"),
    ("gh api -X PUT repos/me/mine/pulls//3/merge/", "マージしない"),
    ("gh api -X PUT repos/me/mine/pulls/3/%6Derge", "書き込み先"),
    ("gh api -X PUT repos/me/mine/issues/../pulls/3/merge", "書き込み先"),
    # #45 のレビュー(da0e150):cobra・pflag の読み方とのずれ
    ("gh pr -b x merge 3 --squash", "サブコマンドの前"),
    ("gh pr -t x create -R other/theirs -b y", "サブコマンドの前"),
    ("gh pr --add-label マージ予約 edit 3", "サブコマンドの前"),
    ("gh release --target main create v1", "サブコマンドの前"),
    ("gh api -X PATCH -X DELETE repos/me/old", "読み違え"),
    ("gh api -iq .x -X PUT repos/me/mine/pulls/3/merge", "読み違え"),
    ("gh api --some-new-flag x -X PUT repos/me/mine/pulls/3/merge", "読み違え"),
    ("gh api graphql -f a=\\' -f query=\"mutation { $(cat q.graphql) }\"", "シェルが展開"),
    ("gh api graphql {-f\"query=mutation { mergeP\",-fx=}\"ullRequest(input: {}) { clientMutationId } }\"", "展開"),
    ("gh pr edit 3 --add-label '\"マージ予約\"'", "マージ予約"),
    ("gh pr edit 3 --add-label 'bug,\"マージ予約\"'", "マージ予約"),
    ("gh pr create -t x -b y -l '\"マージ予約\"'", "マージ予約"),
    ("gh label edit bug --name マージ予約", "マージ予約"),
    ("gh label create マージ予約", "マージ予約"),
    ("gh api -X PATCH repos/me/mine/labels/bug -f new_name=マージ予約", "マージ予約"),
    ("gh api graphql -f query='mutation { updateLabel(input: {}) { clientMutationId } }'", "graphql"),
    ("gh api -X POST 'repos/{owner}/forked/pulls' -f head=x -f base=main", "自分のリポジトリ"),
    ("gh api -X POST 'repos/other/{repo}/pulls' -f head=x -f base=main", "自分のリポジトリ"),
    ("gh co 3", "別名"),
    ("gh alias set co 'pr merge' --clobber", "alias"),
    ("gh alias import aliases.yml", "alias"),
    ("gh codespace ssh -c x -- git push --force origin main", "codespace"),
    ("gh cs ssh -c x -- gh pr merge 3", "codespace"),
    # #45 のレビュー(8be0c77):シェルの展開でサブコマンド・オプション・書き込み先が変わる、gh config set
    ("gh pr $(echo merge) 3 --squash", "展開"),
    ('gh pr "$S" 3', "展開"),
    ('gh pr close 3 "$D"', "展開"),
    ("gh pr close 3 $D", "展開"),
    ("gh pr edit 3 $(echo --add-label) マージ予約", "展開"),
    ('gh api -X PATCH repos/me/mine/issues/3 -f "$F"', "展開"),
    ("gh api -X PATCH repos/me/mine/issues/3 -f $(echo 'labels[]=マージ予約')", "展開"),
    ("gh api -X PUT 'repos/me/mine/pulls/3/merg'*", "展開"),
    ("gh api graphql -f query=mutation{*}", "展開"),
    ("gh api -p --method=GET -X PUT repos/me/mine/pulls/3/merge", "マージしない"),
    ('git push origin feature "$F"', "展開"),
    ("git push origin $(echo main)", "展開"),
    ("gh config set browser \"bash -c 'gh pr merge 3'\"", "config set"),
    ("gh api 'graphql#x' -f query='mutation { mergePullRequest(input: {}) { clientMutationId } }'", "マージしない"),
    # #45 のレビュー(27dbab7):短いオプションの `-X=v`、置換の中・nix の包み越しの展開、`--title=x "$L"`
    ("gh api -X=PUT repos/me/mine/pulls/3/merge", "マージしない"),
    ("gh api -X=POST repos/other/theirs/pulls -f head=x -f base=main", "出し先"),
    ("gh api graphql -F=query=@merge.graphql", "graphql"),
    ("gh api graphql -f=query=$Q", "展開"),
    ('S=merge; echo $(gh pr "$S" 3)', "展開"),
    ('S=merge; echo "$(gh pr "$S" 3)"', "展開"),
    ('S=merge; nix run nixpkgs#gh -- pr "$S" 3', "展開"),
    ('F=--force; nix run nixpkgs#gitFull -- push origin "$F"', "展開"),
    ('L=--add-label=マージ予約; gh pr edit 3 --title=x "$L"', "展開"),
    ('D=--delete-branch; gh pr close 3 --comment=x "$D"', "展開"),
    ('R=--repo=other/theirs; gh pr create --title=x "$R"', "展開"),
    # #45 のレビュー(b1bd2a5):安全なオプションを値にした形、`-` で始まる展開、行の継ぎ、--hostname
    ('L=--add-label=マージ予約; gh pr edit 3 --body --title "$L"', "展開"),
    ('D=--delete-branch; gh pr close 3 --comment --body "$D"', "展開"),
    ('R=--repo=other/theirs; gh pr create --title --body "$R"', "展開"),
    ('X=d; gh pr close 3 "-$X"', "展開"),
    ('gh pr close 3 "--$X"', "展開"),
    ('gh pr edit 3 "--add-$L"', "展開"),
    ('gh pr create -t x -b y "-$R"', "展開"),
    ('gh pr close 3 \\\n"$D"', "展開"),
    ('gh pr edit 3 --title x \\\n"$L"', "展開"),
    ("gh api --hostname ghe.example.com -X POST repos/me/mine/pulls -f head=x -f base=main", "hostname"),
    ("gh api --hostname=ghe.example.com -X PATCH repos/me/mine/issues/3 -f body=x", "hostname"),
    # #45 のレビュー(15e4f7e):POST /issues のマージ予約、GH_BROWSER・BROWSER
    ("gh api repos/me/mine/issues -f title=x -f 'labels[]=マージ予約'", "マージ予約"),
    ("gh api -X POST repos/me/mine/issues --input issue.json", "マージ予約"),
    ("GH_BROWSER='sh -c \"gh pr merge 3\"' gh browse", "GH_BROWSER"),
    ("export BROWSER=x; gh browse", "BROWSER"),
    ('gh pr create --title x --body="$B" "$L"', "展開"),
    ('P=push; git "$P" --force origin main', "展開"),
    # #45 のレビュー(36f79b1):値を取るオプションの値に安全なオプションの名前を置く形、gh copilot
    ('L=--add-label=マージ予約; gh pr edit 3 --add-label --body "$L"', "展開"),
    ('gh pr create -R --title "$R"', "展開"),
    ('gh pr edit 3 --add-label "-$L"', "展開"),
    ("gh copilot --prompt='gh pr merge 3 を流して' --allow-all-tools", "copilot"),
    ("gh copilot", "copilot"),
    ('P=push; git -C . "$P" --force origin main', "展開"),
    ('git -c x=y "$P" -f origin main', "展開"),
    # #45 のレビュー(c327487):読むだけでないサブコマンドの引用符の外の展開は上げ続ける、gh codespace
    ("gh pr close 3 $D", "展開"),
    ("gh pr $S view 3", "展開"),
    ("gh $C view 3", "展開"),
    ("gh pr edit 3 --title x > \"$OUT\" $L", "展開"),
    ("gh codespace cp -e 'remote:$(gh pr merge 3)' .", "codespace"),
    ("gh cs create -R me/mine", "codespace"),
    # #45 のレビュー(7f7d997):2>&1 などのあとの展開、gh 越しの rebase
    ('S=merge; gh pr 2>&1 "$S" 3', "展開"),
    ('S=erge; gh pr 2>&1 m"$S" 3', "展開"),
    ('S=erge; gh pr 2>/dev/null m"$S" 3', "展開"),
    ("gh api -X PUT repos/me/mine/pulls/3/./merge", "段"),
    ("gh api -X PATCH repos/me/mine/./git/refs/heads/main -f sha=x -F force=true", "段"),
    ("gh api ./graphql -f query='mutation { mergePullRequest(input: {}) { clientMutationId } }'", "段"),
    ("gh api -X PUT repos/me/mine/pulls/3/merge/.", "段"),
    ("K='abels[]=マージ予約'; gh api -X PATCH repos/me/mine/issues/3 -f \"l$K\"", "マージ予約"),
    ("gh repo edit --default-branch feature", "既定ブランチ"),
    ("gh repo edit me/mine --default-branch=feature", "既定ブランチ"),
    ("gh api -X PATCH repos/me/mine -f default_branch=feature", "既定ブランチ"),
    ("gh api -X POST repos/me/mine/branches/main/rename -f new_name=x", "既定ブランチ"),
    ("gh pr mer\\\nge 3", "マージしない"),
    ("gh api -X PUT repos/me/mine/pulls/3/mer\\\nge", "マージしない"),
    ("gh api graphql -f query=\"mutation { merge\\\nPullRequest(input: {}) { clientMutationId } }\"", "マージしない"),
    ("git push origin ma\\\nin", "既定ブランチ"),
    ("gh pr --squash=true merge 3", "マージしない"),
    ("gh pr --delete-branch=true merge 3", "マージしない"),
    ('X=--default-branch=feature; gh repo edit --template "$X"', "展開"),
    ("S=merge; g''h pr \"$S\" 3 --squash", "展開"),
    ('S=merge; g"h" pr "$S" 3', "展開"),
    ('S=merge; g\\\nh pr "$S" 3', "展開"),
    ('gh pr edit 3 --add-label "マージ予約\nx"', "マージ予約"),
    ('gh pr create -t x -b y -l "マージ予約\nx"', "マージ予約"),
    ('gh pr "" merge --squash', "マージしない"),
    ('gh "" pr merge 3', "マージしない"),
    ("gh pr '' edit --add-label マージ予約", "マージ予約"),
    ('gh pr "" update-branch --rebase', "update-branch"),
    ("echo a\\\\\ngh pr merge 3", "マージしない"),
    ("L=--add-label=マージ予約; gh pr edit 3 --title x 2>&1 $L", "展開"),
    ("F=--force; git push origin feature 2>&1 $F", "展開"),
    ('gh pr edit 3 --title x &>/dev/null "$L"', "展開"),
    ("gh pr update-branch 3 --rebase", "update-branch"),
    ("gh api graphql -f query='mutation { updatePullRequestBranch(input: {pullRequestId: \"x\", updateMethod: REBASE}) { clientMutationId } }'", "graphql"),
    # 中身を確かめられない包み
    ("bash -c 'gh repo list'", "シェル"),
    ("echo 3 | xargs gh pr view", "シェル"),
    ("echo 'gh repo list' | bash", "標準入力"),
    ("GH_REPO=other/theirs gh issue list", "GH_REPO"),
    ("gh my-alias 3", "別名"),
    ("gh co-merge 3", "別名"),
    ("gh extension exec merge-all", "拡張"),
    # #45 のレビュー(2bc217f):gh が流す editor を変える環境変数
    ("GH_EDITOR='sh -c \"gh pr merge 3 --squash\"' gh pr comment 3 --editor", "GH_EDITOR"),
    ("EDITOR=x gh issue create --editor", "EDITOR"),
    ("export VISUAL=x; gh pr comment 3 --editor", "VISUAL"),
    ("GIT_EDITOR=x gh pr create --editor", "GIT_EDITOR"),
    # #45 のレビュー(c2b5caa):ほかに PR を立てるコマンド
    ("gh pr revert 12 -R other/theirs", "revert"),
    ("gh pr revert https://github.com/other/theirs/pull/12", "revert"),
    ("gh api graphql -f query='mutation { revertPullRequest(input: {pullRequestId: \"x\"}) { clientMutationId } }'", "graphql"),
    ("gh agent-task create 'fix' -R other/theirs", "agent-task"),
    # #45 の手元の /code-review(c0d6a12):gh が今のブランチの名前で埋める {branch}
    ("gh api -X PUT 'repos/{branch}/merge'", "{branch}"),
    ("gh api -X POST 'repos/{branch}/pulls' -f head=a -f base=main", "{branch}"),
    ("gh api -X PUT repos/:branch/merge", "{branch}"),
    ("gh api -X POST repos/me/mine/issues/3/labels -F 'labels[]={branch}'", "{branch}"),
    ("gh api -X PATCH repos/me/mine/labels/foo -F 'new_name={branch}'", "{branch}"),
    ("gh api -X POST repos/me/mine/issues/3/labels -F 'labels[]=:branch予約'", "{branch}"),
    ("gh api graphql -F query='mutation { {branch}(input: {pullRequestId: \"x\"}) { clientMutationId } }'", "{branch}"),
    # #45 のレビュー(c0d6a12):Copilot を担当者にして PR を立てさせる形
    ("gh issue edit 5 -R other/theirs --add-assignee @copilot", "Copilot"),
    ("gh issue create -R other/theirs -t x -b y --assignee=@copilot", "Copilot"),
    ("gh issue create -t x -b y -a Copilot", "Copilot"),
    ('gh pr edit 3 --add-assignee "$A"', "展開"),
    ("gh api graphql -f query='mutation { replaceActorsForAssignable(input: {assignableId: \"x\", actorIds: [\"y\"]}) { clientMutationId } }'", "graphql"),
    ("gh api graphql -f query='mutation { addAssigneesToAssignable(input: {assignableId: \"x\", assigneeIds: [\"y\"]}) { clientMutationId } }'", "graphql"),
    ("gh api -X POST repos/other/theirs/issues/5/assignees -f 'assignees[]=copilot-swe-agent'", "Copilot"),
    ("gh api -X PATCH repos/me/mine/issues/5 -f 'assignees[]=Copilot'", "Copilot"),
    # #45 のレビュー(bf7ab12):頭の語に混ざった展開、\\ で終わる行の入口
    ('S=merge; $(true)gh pr "$S" 3', "展開"),
    ('S=merge; gh$E pr "$S" 3', "展開"),
    ('S=merge; true a\\\\\ngh pr "$S" 3', "展開"),
    # #45 の手元の /code-review(4c4391b):他人の名前空間への push・ブランチの作成
    ("gh repo create other/newrepo --public --source=. --push", "repo create"),
    ("gh repo new other/newrepo --private --source . --remote up --push", "repo create"),
    ("gh issue develop 3 -R other/theirs --name feature-x --base main", "issue develop"),
    ("gh api graphql -f query='mutation { createLinkedBranch(input: {issueId: \"x\", oid: \"y\"}) { clientMutationId } }'", "graphql"),
    ("gh api -X PATCH repos/me/mine/git/ref/heads/main -f sha=x -F force=true", "ref"),
    # #45 の手元の /code-review(e0fe14b):issue develop の --list=false、他人の PR の update-branch
    ("gh issue develop 3 -R other/theirs --list=false", "issue develop"),
    ("gh issue develop 3 -R other/theirs -n -l", "issue develop"),
    ("gh pr update-branch 3 -R other/theirs", "update-branch"),
    ("gh pr update-branch https://github.com/other/theirs/pull/3", "update-branch"),
    ("gh api -X PUT repos/other/theirs/pulls/3/update-branch", "update-branch"),
    # #45 の手元の /code-review(821fc48):head が他人のフォークの PR の update-branch、set-default、push の先を変える gh のあとの push
    ("gh pr update-branch 3", "update-branch"),
    ("gh api -X PUT repos/me/mine/pulls/3/update-branch", "update-branch"),
    ("gh repo set-default other/theirs && gh pr create --title x --body y", "set-default"),
    ("gh pr checkout 3 -R other/theirs && git push", "git push"),
    ("gh pr checkout 3 && git push origin HEAD", "git push"),
    ("gh repo fork --remote && git push", "git push"),
    # #45 の手元の /code-review(2dc81fe):包み越し、置換の中、流す順の変わる形、clone
    ("gh-upstream pr checkout 3 && git push", "git push"),
    ("ghtkn exec -- gh pr checkout 3 && git push", "git push"),
    ("gh pr checkout 3 && ghtkn exec -- git push origin feature", "git push"),
    ('gh pr checkout 3 && echo "$(git push)"', "git push"),
    ("for i in 1 2; do git push; gh pr checkout 3; done", "git push"),
    ("git push origin feature && gh pr checkout 3", "git push"),
    ("gh repo clone other/theirs sub && cd sub && git push origin feature", "git push"),
    ("git clone https://github.com/other/theirs sub && git -C sub push origin feature", "git push"),
    # #45 の手元の /code-review(66e8343):repo create --clone、clone のあとの pr create・{owner}/{repo}、submodule・worktree
    ("gh repo create other/docs --private --clone && cd docs && git push -u origin HEAD", "git push"),
    ("gh repo create other/docs --private --clone=true && cd docs && git push -u origin HEAD", "git push"),
    ("gh repo clone other/theirs empty && cd empty && gh pr create -t x -b y --head me:feature", "gh pr create"),
    ("gh repo fork other/theirs --clone -- empty && cd empty && gh pr create -t x -b y", "gh pr create"),
    ("gh repo clone other/theirs empty && cd empty && gh api -X POST 'repos/{owner}/{repo}/pulls' -f head=me:feature -f base=main", "gh pr create"),
    ("git submodule add https://github.com/other/theirs sub && cd sub && git push", "git push"),
    ("git worktree add ../w origin/main && cd ../w && git push origin HEAD", "git push"),
    # #45 の手元の /code-review(e100364):repo create の束ねた -c
    ("gh repo create other/x -cd foo && cd x && git push origin HEAD:feat", "git push"),
    ("gh repo new other/x -cs . && cd x && gh pr create -t a -b b", "gh pr create"),
    # #45 の手元の /code-review(f4ba757):"$@"、repo create の -c、--recover、git の前置きのオプション
    ('set -- x --add-label マージ予約; gh issue edit 3 --title "$@"', "展開"),
    ('set -- x -R other/theirs; gh issue create -t y --body "$@"', "展開"),
    ('A=(x --add-label マージ予約); gh issue edit 3 --title "${A[@]}"', "展開"),
    ('P=--push; gh repo create other/x --public --source=. -c "$P"', "展開"),
    ("gh issue create --recover f.json", "recover"),
    ("gh pr create --recover=f.json", "recover"),
    ("git --git-dir .git push --force origin main", "--git-dir"),
    ("git --namespace n clone https://github.com/other/theirs empty && git -C empty push origin HEAD", "git push"),
    # #45 の手元の /code-review(42c3068):-R の値の展開、分かれる展開のほかの形、issue develop の -c、git の前置き
    ('set -- me/mine pr merge 3; gh -R "$@"', "展開"),
    ('gh --repo "${A[@]}"', "展開"),
    ('A=(x --add-label マージ予約); gh issue edit 3 --title "${A[@]:0}"', "展開"),
    ('gh issue edit 3 --title "${(@)A}"', "展開"),
    ('gh issue edit 3 --title "$A[@]"', "展開"),
    ('R="A[@]"; gh issue edit 3 --title "${!R}"', "展開"),
    ('X=--list=false; gh issue develop 3 -R other/theirs --list -c "$X"', "展開"),
    ('set -- x=y push --force origin main; git -c "$@"', "展開"),
    ('git -C "$D" push origin feature', "展開"),
    ("git --git-dir=../theirs/.git push origin feature", "--git-dir"),
    ("git --git-dir ../theirs/.git push origin feature", "--git-dir"),
    ("git --attr-source HEAD push --force origin main", "force"),
    ("git --frobnicate HEAD push origin feature", "前置き"),
    # #45 の手元の /code-review(6b4eb8d):zsh の $=X・$~X・$^X、$(:) で挟む形、シェルの前置きの語
    ("M=merge; gh pr $=M 3", "展開"),
    ("M=merge; gh pr $~M 3", "展開"),
    ("M=merge; gh pr $^M 3", "展開"),
    ('M=merge; gh pr "$=M" 3', "展開"),
    ("L='x --add-label マージ予約'; gh pr edit 3 -t x $=L", "展開"),
    ("L='-R other/theirs'; gh pr create -t x -b y \"$=L\"", "展開"),
    ('gh pr edit 3 --title "${=L}"', "展開"),
    ("P=push; git $=P --force origin main", "展開"),
    ('set -- . -X PUT; gh api repos/me/mine/pulls/3/merge -q "$(:)$@$(:)"', "展開"),
    ('set -- x -R other/theirs -b y; gh pr create --title "$(:)$@$(:)"', "展開"),
    ("noglob gh pr merge 3", "マージ"),
    ("nocorrect gh pr merge 3", "マージ"),
    ("- gh pr merge 3", "マージ"),
    ("repeat 1 gh pr merge 3", "マージ"),
    ("coproc gh pr merge 3", "マージ"),
    ("noglob git push origin HEAD:main", "既定"),
    ("repeat 1 git push origin HEAD:main", "既定"),
    # #45 の手元の /code-review(56ef141):zsh の名前付きディレクトリ・bash の ~-、zsh のグロブ修飾子・グロブの組
    ("hash -d m=merge; gh pr ~m 3", "展開"),
    ("hash -d m=マージ予約; gh pr edit 3 --add-label ~m", "展開"),
    ("hash -d m=repos/me/mine/pulls/3/merge; gh api -X PUT ~m", "展開"),
    ("OLDPWD=merge; gh pr ~- 3", "展開"),
    ("hash -d m=main; git push origin ~m", "展開"),
    ("touch x; gh pr x(e:'reply=(merge)':) 3", "展開"),
    ("gh pr .(:s/./merge/) 3", "展開"),
    ("touch merge; gh pr (merge|zz) 3", "展開"),
    ("touch x; gh pr edit 3 --add-label x(e:'reply=(マージ予約)':)", "展開"),
    ("touch x; git push origin x(e:'reply=(--force main)':)", "展開"),
    # #45 の手元の /code-review(441a11d):範囲のブレース、置換・heredoc の中、extendedglob、予約語に見える引数
    ("gh pr {m..m}erge 3", "展開"),
    ("git push origin HEAD:{m..m}ain", "展開"),
    ("setopt braceccl; gh pr {m}erge 3", "展開"),
    ('hash -d m=main; x="$(git push origin ~m)"', "展開"),
    ('hash -d m=merge; echo "$(gh pr ~m 3)"', "展開"),
    ('echo "`gh pr ~m 3`"', "展開"),
    ("cat <<EOF\n$(gh pr ~m 3)\nEOF", "展開"),
    ('x="$(gh pr x(:s/x/merge/) 3)"', "展開"),
    ("setopt extendedglob; gh pr mer^x 3", "展開"),
    ("gh pr ^zz 3", "展開"),
    ("gh pr mergee# 3", "展開"),
    ("git push origin time (main|zz)", "展開"),
    # #45 の手元の /code-review(b276be6):1字のブレース、シェルの読み方を変えるほかの形、<m-n> のグロブ
    ("options[braceccl]=on; gh pr merg{e} 3", "展開"),
    ("gh pr merg{e} 3", "展開"),
    ("gh api -X PUT repos/me/mine/pulls/3/merg{e}", "展開"),
    ("gh pr edit 3 --add-label マージ予{約}", "展開"),
    ("git push origin HEAD:mai{n}", "展開"),
    ("git push --forc{e} origin feature", "展開"),
    ("set -eo braceccl; gh pr view 3", "展開"),
    ("options+=(nullglob on); gh pr view 3", "展開"),
    ("gh api repos/me/mine/pulls/<3-3>/merge -X PUT", "展開"),
    ("gh api -X POST repos/other/theirs/pull<1-2>s -f head=x -f base=main", "展開"),
    ("git push origin HEAD:x<1-2> --force", "展開"),
    ("gh pr edit 3 <1-2> --add-label マージ予約", "展開"),
    # #45 の手元の /code-review(71c73af):プロセス置換、git の語の {branch}、$'…'、算術の <<、function
    ("gh pr edit 3 --title <(true) --add-label マージ予約", "展開"),
    ("gh label edit bug -d <(:) --name マージ予約", "展開"),
    ("gh api repos/me/mine/pulls/3/merge -q <(:) -X PUT", "展開"),
    ("git push origin HEAD:x -o <(true) HEAD:main", "展開"),
    ("set -A options braceccl on; git push origin HEAD:mai{branch}", "展開"),
    ("git push origin HEAD:mai{branch}", "展開"),
    ("true $'a\\'' ; gh pr merge 3 # '", "展開"),
    ("echo $((1<<EOF))\ngh pr merge 3\nEOF", "展開"),
    ("function f { gh pr merge 3 }; f", "展開"),
]


class FenceTest(HookCase):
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


class ApprovalTest(HookCase):
    """控えは、硬い柵で上げたものにだけ効く。マージは控えがあっても断る。"""

    def approve(self, command):
        d = os.path.join(self.state, "approvals")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "a.json"), "w") as f:
            json.dump({"id": "a", "worktree": os.path.join(self.ws, "mine"), "command": command,
                       "approvedBy": "user"}, f)

    def test_fence_once(self):
        command = "git push origin main"
        self.approve(command)
        self.assertIsNone(self.hook(command, "mine"))
        self.assertIsNotNone(self.hook(command, "mine"))  # 控えは1回で消える

    def test_merge_never(self):
        for command in ("gh pr merge 3", "gh api -X PUT repos/me/mine/pulls/3/merge"):
            with self.subTest(command=command):
                self.approve(command)
                self.assertIsNotNone(self.hook(command, "mine"))
                os.remove(os.path.join(self.state, "approvals", "a.json"))


if __name__ == "__main__":
    unittest.main()
