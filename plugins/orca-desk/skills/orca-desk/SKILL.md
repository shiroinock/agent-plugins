---
name: orca-desk
description: Orca の上で、ユーザーと話すセッションを1つ(窓口)に保ったまま、タスクごとの worktree とセッションで並行作業を進める決まりと手順。窓口・束ね役・タスクの3つの役があり、窓口は指名で、束ね役とタスクは作業場所で hook が決める。窓口が束ね役を立てる、窓口を別のセッションに引き継ぐ、束ね役がタスクを立てて報告をまとめる、外向きの操作の承認を上げ下げする、タスクを片付ける、ときに使う。ユーザーが「タスクにして」「並行で進めて」「束ね役に渡して」「窓口を引き継いで」「orca-desk」と頼んだとき、または役のプロンプトに orca-desk と書かれているときに使う。
---

# orca-desk

ユーザーと話すのは窓口だけにして、作業の文脈と状態はタスクごとに分ける。タスクの細かいやり取りは束ね役で止め、窓口にはまとめた報告と、ユーザーの判断が要るものだけを上げる。

コマンドの `orca` は、手引き(`orca skills get orchestration`)が決めた実行ファイルに読み替える。オーケストレーションの細かい使い方は、その手引きに従う。

## 役

| 役 | 数 | 作業場所 | やること |
|---|---|---|---|
| 窓口 | 1 | どこでもよい(指名したセッション1つ) | ユーザーと話す。依頼をタスクに切って束ね役に渡す。リポジトリを編集しない |
| 束ね役 | 1 | `roles.json` で束ね役にしたフォルダ(例:`~/orca-desk`) | 窓口のワーカー。自分の Run でタスクを立て、質問に答え、報告をまとめる。リポジトリを編集しない |
| タスク | タスクごとに1 | `taskRoots` の下の worktree | 1つのタスクの実務を最後まで持つ。必要なら下にワーカーを立てる |

窓口は、束ね役を立てたセッション(または引き継いだセッション)1つだけ。状態ディレクトリの `desk.json` に、窓口のセッションと、束ね役の dispatch・Run を控える。窓口でないセッションは、同じ場所で開いても役の無いふつうのセッションになる。指名できるのは役の無いセッションだけで、束ね役やタスクのセッションが指名しても断られる。窓口のセッションで `/clear` して session_id が替わっても、窓口のまま(hook が新しい id に付け替える)。窓口のチャットのタブの名前は、指名のときに hook が「窓口」に変える(「窓口:始める」)。そのほかの理由で外れたら、引き継ぎの手順で指名し直す。

束ね役とタスクは、hook が作業場所から決める。hook は起動時と圧縮のあとに役のプロンプトを入れる。窓口と束ね役には、起こされるたびに短い注意も入る(orca-desk が更新されたときの知らせも。「版が上がったとき」)。

## 何を上げるか

| 種類 | タスク | 束ね役 | 窓口 |
|---|---|---|---|
| spec と規則から答えが決まる質問 | 束ね役に `ask` | 自分で `reply` | 何も届かない |
| 自力で直せた失敗、下のワーカーとのやり取り | 自分の中で閉じる | 何も届かない | 何も届かない |
| ユーザーの判断が要るもの(前もって OK の範囲の外の外向きの操作、仕様の選択、方針の衝突、止まって進めないタスク) | 束ね役に `ask` | すぐ窓口に `ask` | すぐユーザーに聞いて `reply` |
| 完了・進捗 | `worker_done` | タスクが終わるたびに、それまでの分をまとめて一通 | 要約してユーザーに伝える |

ユーザーに「状況は?」と聞かれたら、窓口はまず `orca worktree ps --json` でボードを読んで答える(下の「ボード」)。足りなければ、`desk.json` の束ね役の dispatch を `orca orchestration worker-show --dispatch <dispatch>` で見るか、束ね役の Run を `task-list --run <Run>` で読む。読むだけなので、束ね役やタスクの邪魔をしない。

## ボード

タスクの状態は、Orca のワークスペースボード(worktree のカード)にも出す。ユーザーと窓口は、ボードを見ればタスクごとの段階・ひとこと・PR・判断待ちが分かる。カードは `orca worktree set` で書く。

| いつ | 誰が | カードに書くこと |
|---|---|---|
| タスクを立てたとき | 束ね役 | `--display-name`・`--workspace-status todo`・`--parent-worktree`(束ね役のフォルダ) |
| 作業を始めたとき | タスク | `--workspace-status in-progress` |
| 節目(再現・実装・検証・PR・詰まり)ごと | タスク | `--comment "<短い一文>"` |
| PR を出したとき | タスク(`gh pr create` が通ると hook も付ける) | `--workspace-status in-review`・`--pr <番号>` |
| ユーザーの判断待ちの間 | 束ね役 | `--unread`(答えが出たら `--read`) |
| PR がマージされたとき(自動処理の知らせで気付く) | 束ね役 | `--workspace-status completed`(ワーカーも止める。「片付け」) |
| 「状況は?」と聞かれたとき | 窓口 | 書かない。`orca worktree ps --json` で読む |

束ね役:タスクを立てたら

```text
orca worktree ps --json     # 束ね役のフォルダ(path が ~/orca-desk のもの)の address.worktree を控える
orca worktree set --worktree path:<タスクの worktree の絶対パス> --display-name "<repo>: <話題>" --workspace-status todo --parent-worktree <控えた address.worktree> --json
```

親の selector は、`ps` の `address.worktree`(`id:<repoId>::<フォルダのパス>` の形)を使う。`folder:<repoId>` では親として見つからない(`LINEAGE_PARENT_NOT_FOUND`)。判断待ちは `orca worktree set --worktree path:<worktree> --unread`、答えを返したら `--read`、マージを確かめたら `--workspace-status completed`(あわせて「片付け」の手順でワーカーを止める)。

タスク:自分のカードは `--worktree current` で指す。

```text
orca worktree set --worktree current --workspace-status in-progress --json
orca worktree set --worktree current --comment "実装した。試験を流している" --json
orca worktree set --worktree current --workspace-status in-review --pr <番号> --json
```

hook は、タスクのセッションで `gh pr create` が通ると、出力の PR の URL から番号を取り、そのタスクの worktree のカードを `in-review` にして `--pr` を付ける。orca の実行ファイルは `ORCA_CLI_COMMAND`・`ORCA_CLI_BIN_DIR`・`PATH` の順で探す。見つからない・失敗した・時間切れ(10 秒)のときは黙って終え、コマンドの結果や判定には影響させない。

窓口:`orca worktree ps --json` の `worktrees` のうち、`parentWorktreeId` が束ね役のフォルダのものがタスクのカード。`displayName`・`workspaceStatus`・`comment`・`linkedPR`・`unread` を読んで答える。

## 外向きの操作

外向きの操作は、2つの仕組みで分けて決める。

- **hook(硬い柵)**:取り返しのつかないものだけを止める。止める・止めないを、下の表のとおり hook が判定する。
- **settings.json の allow / deny と auto mode**:それ以外のすべて。hook は通すだけで許可(allow)は返さないので、ふだんの許可の仕組みがそのまま効く。

どちらに止められたかは、断りの文で分かる(hook の文は `orca-desk:` で始まる)。

| 操作 | タスクの hook |
|---|---|
| 既定ブランチへの push、force push(`--force`・`-f`・`+ref`)、リモートのブランチ・タグの削除、タグの push、`--all`・`--mirror`・`--prune` の一括の push | 断る。上げる |
| マージ(`gh pr merge`、`gh api` の `pulls/<n>/merge`・`merges`、graphql の `mergePullRequest`・`enablePullRequestAutoMerge`・`enqueuePullRequest`・`mergeBranch`) | いつも断る。控えがあっても通さない。マージ予約からの自動マージに任せる |
| `マージ予約` のラベルを付けるもの(`gh pr edit`・`gh issue edit` の `--add-label`、`gh pr create`・`gh issue create` の `-l`/`--label`、`gh api` の `issues/<n>/labels`、`PATCH issues/<n>` と `POST issues` の `labels`(作った issue は `POST pulls` の `issue=<n>` で PR に変えられる)。付けるラベルやフィールドの名前が変数やファイルで確かめられないもの(`-f "l$K"`)も。ラベルは pflag と同じく CSV として読む(`'"マージ予約"'` も当てる)。`マージ予約候補` のような別のラベルは当てない)、`マージ予約` という名前のラベルを作る・名前を変えるもの(`gh label create`・`gh label edit --name`、`gh api` の `labels`、graphql の `createLabel`・`updateLabel`)、graphql の `addLabelsToLabelable` と `labelIds` を含むもの(`updatePullRequest` など。ラベルを ID で持つので名前を確かめられない) | 断る。上げる(自動マージに乗るので、マージと同じ柵) |
| 他人のリポジトリ・フォークへの push、フォークから upstream への PR、他人のリポジトリへの PR(`gh pr create` と `gh api` の `POST repos/<o>/<r>/pulls`。graphql の `createPullRequest`、元の PR のリポジトリに revert の PR を立てる `gh pr revert` と graphql の `revertPullRequest`、Copilot のエージェントに PR を立てさせる `gh agent-task`(`list`・`view` のほか)と Copilot を担当者にするもの(`gh issue`・`gh pr` の `create`・`edit` の `-a`/`--assignee`/`--add-assignee`、`gh api` の `issues/<n>/assignees` と `issues` の `assignees`、graphql の `replaceActorsForAssignable`・`addAssigneesToAssignable`・`assigneeIds`。担当者が変数で見えないものも)は、出し先を確かめられないのでいつも上げる) | 断る。上げる |
| 既定ブランチ・ref を gh 越しに書き換えるもの(push・force push と同じ):既定ブランチを書き換える `gh repo sync`・`merge-upstream`、既定ブランチを付け替える `gh repo edit --default-branch`・`PATCH repos/<o>/<r>` の `default_branch`・`branches/<b>/rename`、`gh api` での ref・ファイルの書き換え(`git/refs`・`git/ref`・`contents/`、graphql の `updateRef(s)`・`createRef`・`deleteRef`・`createCommitOnBranch`・`createLinkedBranch`)、issue のリポジトリにブランチを作る `gh issue develop`(`--list` のほか。`--list=false` は一覧でない)、PR の head のブランチ(他人のフォークのこともある)に書き込む `gh pr update-branch`(`--rebase` も)・`gh api` の `pulls/<n>/update-branch`・graphql の `updatePullRequestBranch`(head のリポジトリはコマンドから分からないので、いつも)、あとの `gh pr create`・`{owner}/{repo}` の出し先を変える `gh repo set-default <repo>`(`--view`・`--unset` は通す)、同じコマンドの中に push・PR の先を変えるもの(`gh pr checkout`・`gh repo fork`・`gh repo set-default <repo>`・`gh repo clone`・`gh repo create`(`--clone`・`--source`・`--remote` で remote を足しうるので、形を見分けない)・`git clone`・`git submodule add`/`update`/`init`・`git worktree add`。git はサブコマンドの位置で見る。包み越しも)と、流す前の状態で出し先を読む書き込み(`git push`・`gh pr create`・`{owner}/{repo}` を使う `gh api`)の両方があるもの(check_push は流す前の状態で push の先を読むため。ループ・関数・コマンド置換で流す順が変わるので、字面の順は見ない)、作ったリポジトリに push する `gh repo create --push`(作る先を確かめない)、ブランチをほかの名前空間に写す `gh repo create --template`・`gh repo fork --org`・`gh api` の `generate`・`transfer`・organization 付きの `forks`・graphql の `cloneTemplateRepository`・`startRepositoryMigration`・`startOrganizationMigration`、既定の auto_merge で既定ブランチを ref にマージする `gh api` の `deployments` と graphql の `createDeployment`、`target_ref` のブランチにコミットする `gh api` の code scanning の `autofix/commits`、書き込み先に変数や別のホストが入る `gh api`(`--hostname` で github.com 以外を指すものも) | 断る。上げる |
| 中身を確かめられない包み:`bash -c`・`xargs` などに包んだもの、パイプや heredoc でシェルに流したもの、中身を確かめられない `nix run` などの包み越しのもの、`GH_REPO` などの出し先を変える環境変数と、gh が流すランチャーや editor を変える `GH_BROWSER`・`BROWSER`(`gh config set browser` と同じ)・`GH_EDITOR` と、gh が `GH_EDITOR` の代わりに見る `GIT_EDITOR`・`VISUAL`・`EDITOR` を触るコマンドの `gh`(`GIT_EDITOR=true git rebase --continue` や、`BROWSER=none` の `.env` を source した `git push` のような git だけの使い方は通す)、頭の語に展開が混ざった gh・git(`$(true)gh`)で、サブコマンドやオプションに展開があるもの、gh の別名(`gh alias` の別名を流すもの、`co` も。別名を定める `gh alias set`・`gh alias import`)・拡張(`gh extension exec` も)・`gh codespace`(`ssh` のほか `cp`・`create` なども中でコマンドを流しうる)・`gh copilot`(コマンドを流せるエージェントを起こす)、graphql の本文をファイルや変数から読むもの(`--input`・`-F query=@file`、`query=` の値に `{` が見えないもの、単引用符の外にシェルの展開(`$Q`・`$(…)`・`` ` ``・`$'…'`・`$"…"`・`{a,b}` のブレース展開。`\'` は引用符と読まない)があるもの。graphql の変数 `$n` は単引用符の中に書く) | 断る。上げる |
| 上のどれでもない `git push`(自分のリポジトリの作業ブランチ)と `gh pr create`(自分のリポジトリあて) | 通す |
| それ以外の `gh` すべて(読むだけのもの、issue・コメント・レビューの投稿、`gh pr edit`(タイトル・本文・ラベル・向き先・レビュアー)、`gh pr ready`・`gh run rerun`・`gh pr close`(`--delete-branch` も)・`gh label`・`gh release`・`gh repo delete`・`gh api` の書き込みなど) | 通す(hook では止めない。settings.json と auto mode が決める) |

出し先の確かめ方:`gh pr create` は、`-R`/`--repo` の値(github.com のものだけ)と、gh が選びうるリポジトリ(すべてのリモートと `gh repo set-default` の値)が、どれも自分のリポジトリ(`config.json` の `owner` のもので、フォークでない)のときだけ通す。引数を全部は読まないので、`-R` があっても既定のリポジトリも見る(`upstream` のリモートがある clone や、git の外からの `-R` 付きの `pr create` は上げる)。`gh api` の `POST …/pulls` は、パスの owner/repo(`{owner}/{repo}` なら gh が選びうるリポジトリ。置き換えと実名を混ぜたもの(`repos/{owner}/forked`)は上げる)で見る。コマンドの語で `GH_REPO`・`GH_HOST` などを触り(前置きの `VAR=`、`env` の引数、`ghtkn exec -e` の名前、`export`・`declare`・`unset`・`read` などの組み込みの引数、`for` の変数。コマンド置換の中とシェルに読ませる heredoc の本文も)、かつ git・gh を流すなら、サブコマンドにかかわらず上げる。引用符の中・heredoc の本文・ほかのコマンドの引数(`orca orchestration send --body "…"` や `git commit -m "…"` など)に名前が出てくるだけなら見ない。シェルのプロファイルで export した `GH_REPO` など(`nix develop` の shellHook、`direnv` の `.envrc`、mise の設定が入れるものも)は hook から見えない。

gh の判定は、読むだけのコマンドの一覧に頼らない。gh の組み込みのコマンドの名前(`pr`・`issue`・`api` など)だけを持ち、それに無い語(別名・拡張)は `gh pr merge` を流せるので上げる。サブコマンドの別名(`pr new`・`issue new`・`ext exec`)は元の名前にそろえ、サブコマンドの前に `-R`/`--repo` のほかのオプションがあるもの(`gh pr -b x merge 3`)は上げる。シェルの展開がサブコマンドやオプションを変えうる gh・`git push` は上げる:`git push` の区切りの展開と git のサブコマンドの位置の展開はどれも上げ、gh の区切りではサブコマンドの2語(とその前)の展開と、読むだけのサブコマンド(`pr view`・`search issues` など)でなければ、引用符の外の展開と、展開から始まる語・`-` で始まり展開を含む語(`"$X"`・`"-$X"`)を上げる。ただし、値として安全なオプション(`--body`・`--title`・`--jq`・`--body-file` など)の値は通す(`--body "$(cat …)"`・`--body="$(cat …)"`)。オプションと値は前から組にして読む(`--title=x "$L"`・`--body --title "$L"`・`--add-label --body "$L"` の `"$L"` は新しい語)。展開の判定は、コマンド置換の中と、包みを外した git・gh(`nix run nixpkgs#gh -- …`)にもかけ、リダイレクトの先(`> "$OUT"`・`2>&1`)と、引数に gh・git を書いただけのコマンド(`grep -rn gh "$DIR"`)は見ない。`gh api` は pflag と同じに読む(`-X` は最後の値、`-X=PUT` の `=` は1つ落とす、まとめた短いオプション)。表に無いオプション、値を取らない旗から始まるまとめた形(`-iq .x`)、`-X` が2つ以上のものは上げる。`repositories/<id>/…` は `repos/<o>/<r>/…` と同じ先と見て、パスの大文字・小文字、重なった `/`、`?`・`#` のあとをそろえ、`%` や `.`・`..` の段を含む書き込み先(`pulls/3/./merge`・`./graphql`)は上げる。zsh・bash で語を作り替えうる字は、形を一つずつ数えずに字の組で見る:gh・`git push` の語の、引用符の外の中身のあるブレース(`{a,b}`・`{m..m}`・zsh の braceccl の `merg{e}`。gh api の区切りの `{owner}`・`{repo}`・`{branch}` は除く)、zsh の数の範囲のグロブ `<m-n>` とプロセス置換 `<(…)`・`>(…)`・`=(…)`(リダイレクトと読まない)、語の中と引数の位置の `(…)`(zsh のグロブ修飾子 `x(e:…:)`・グロブの組 `(a|b)`。コマンドの頭と予約語のあとのサブシェルは除く)、`~名前`・語の途中の `~`(`~` と `~/…` は除く)、`^`、語の途中の `#`。コマンド置換の中と heredoc の本文も同じに見る。`setopt`・`emulate`・`shopt`・`set -o`(束ねた `set -eo` も)・`set -A options`・zsh の `options[…]=`・`options+=`・`print -v`・名前に展開のある `typeset` でシェルの読み方を変えたコマンドの git・gh も上げる。hook の読み方がシェルとずれるもの(ANSI-C の引用 `$'…'`、`((…))`・`$[…]`・`${…}` の中の `<<`、関数の定義 `function f { … }`・空の `()`・zsh の `functions[f]=`、case・for の `(`、引用符・括弧・`\` を含むコメント、区切りが1語でない heredoc(`<<"E"OF`・`<<EOF-x`))を持つ git・gh も上げる。形を一つずつ数えずに、まとめて上げる。`export $n=…`・`export GH_{REPO,X}=…` のように名前に展開・ブレース・グロブのあるものは、読めない環境変数として扱う。`set -a`(`set -e -a`・`set -o allexport` など、set のどのオプションの語でも)と `${NAME:=…}`・`${(P)n=…}`・`strftime` の代入を持つ git・gh も上げる。`printf -v` の名前が展開のもの、`declare -n` の名前の参照は、読めない環境変数として扱う。heredoc の始まりは、引用の状態をコマンド全体で(`\` と複数行の引用も)追って見る。`gh api` の書き込み先は、読める形のものだけを柵の端点と比べる:`repos/<o>/<r>` の後ろの段がすべて `[A-Za-z0-9_-]+` で(ラベルの名前と contents のパスは値なので見ない)、柵の端点の名前(`pulls`・`merge-upstream`・`refs` など)で始まる段はその名前ちょうど。そうでないもの(`pulls.json`・`issues;/3/labels`・`pulls_`)は上げる(`pulls/<n>/merge…` はマージとして断る)。graphql は綴りがちょうど `graphql` のものだけで、`graphql.json`・`v3/graphql`・`v3/repos/…` のような綴りは上げる。名前が `\w+` でない代入の形(`env "A B=1" gh …`)は、読めないコマンドとして上げる(どれも引用符の外の字で見る。設定の名前は、空白の無い引用と `\` を外して読む)。`gh api` の `codespaces` への書き込みも、`gh codespace` と同じく上げる。引用符の中でも語に分かれる展開(bash の `"$@"`・`"${A[@]}"`・`"${A[@]:0}"`・`"${!R}"`、zsh の `"$A[@]"`・`"${(@)A}"`・`"$=L"`・`"${=L}"`。釣り合いの取れた `$(…)` の中は見ない。zsh の `$=X`・`$~X`・`$^X` も展開と見る)を持つ gh(読むだけのもののほか)、サブコマンドの前(`-R` の値も)に展開がある gh、安全な値として飛ばすのは本文・題・jq を取ると分かっているサブコマンド(`pr`・`issue` の `create`・`edit`・`comment`・`close`、`pr review`、`release create`・`edit`、`api`)だけ、git の前置きのオプションの値の展開(`git -c "$@"`)、`--git-dir`・`--work-tree` や表に無い長い前置きのオプションの付いた `git push`、ファイルからラベル・担当者を戻す `gh pr create`・`gh issue create` の `--recover` も上げる。`gh api` の書き込みと graphql で `{branch}`・`:branch` を使うものは上げる(gh が今のブランチの名前で埋めるので、`me/mine/pulls/3` や `マージ予約` という名前のブランチで、叩く先やラベルを変えられる)。

hook は事故を防ぐ柵で、抜け道を全部ふさぐものではない。硬い柵(既定ブランチへの push・force push、マージ、他人のリポジトリと upstream への push・PR)をすり抜けられる形だけを直し、それ以外の読み違い(柵の外の操作が止まる・止まらない、読むだけのものが止まるなど)は #40 で扱う。

### 前もって OK の範囲(エージェントの決まり)

hook が通すものでも、ユーザーの OK が要るかどうかは変わらない。hook が止めなくなったものも、エージェントは次の決まりで動く。

- 前もって OK(自分で流す):自分のリポジトリの作業ブランチへの push、そのリポジトリへの PR の作成、その PR のタイトルと本文の書き換え(`gh pr edit` の `--title`・`--body`・`--body-file`、`-t`・`-b`・`-F` だけ)、その PR のレビューを頼み直す `gh run rerun`(最新の review の実行)と draft→Ready、読むだけの gh。
- 範囲の外(タスクは、流す前に束ね役に `ask` でコマンドをそのまま添えて上げ、ユーザーの OK が返ってから流す。hook が止めないものは控え無しでそのまま流し、hook が止めるものは束ね役が控えを書く):issue の作成・編集・コメント、PR へのコメント・レビューの投稿、PR のラベル(`マージ予約` を含む)・向き先・レビュアーの変更、`pr close`、リリース、他人のリポジトリへの書き込み(コメントも)、`gh api` の書き込み、上の表で hook が止めるもの。マージはしない。
- settings.json の deny や auto mode に止められたら、言い換えたり別の形で流し直したりせずに、そのコマンドをそのまま添えて `ask` で上げる。OK が下りても、auto mode の判定は控えでは変わらないので、窓口がユーザーに許可の仕方を相談する。

hook は Bash のコマンドを `;`・`&&`・`|`・改行で区切り、各区切りの先頭の語で見る。引用符の中の文字列には反応しない。`gh-upstream`(dotfiles の、gh の OAuth のログインで流す明示のコマンド。ふだんの gh は ghtkn の App で流す)は、先頭の語でも、包みやシェルに渡した文字列の中でも、gh と同じに判定する(push・PR の出し先を見て、マージは断る)。前の区切りの `cd` は追う。`timeout`・`nice`・`env`(`-S` の中身も)・zsh の `noglob`・`nocorrect`・`-`・`repeat N`・`coproc` などの前置き、`if`・`then`・`{` などの予約語、`2>&1` などのリダイレクトは外して見る。中のコマンドを流す包みも外し、中で流れるコマンドを、じかに流したときと同じ判定にかける:`nix run <flake>#<パッケージ> [-- 引数]`(パッケージの名前が実行ファイル。`gitFull` などは git、`gh`・`github-cli` は gh と見る)、`nix shell`・`nix develop` の `-c`/`--command` のあと、`npx`・`npm exec`・`pnpm dlx`・`pnpm exec`・`yarn dlx`・`bunx`・`bun x`・`uvx`・`uv run`・`pipx run`・`op run --`・`mise x --`・`direnv exec .`・`,`(comma)・`poetry run`・`pdm run`・`hatch run`・`rye run`・`pixi run`・`bundle exec`・`devbox run`・`dotenvx run --`・`ghtkn exec --`。`ghtkn exec`(ghtkn 0.4.3)は `-e`/`--env`・`-m`/`--min-expiration`・`--continue-on-error` と大域の `-c`/`--config`・`--log-level` だけを読み、表に無いオプション、`--` の前の位置引数、`--` が無い形、`--` のあとが `-` で始まる形、サブコマンドの前の1つのダッシュの長い語(`-config x` は pflag では `-c onfig` だが、読み違いを避ける)で git・gh の語が出てくれば上げる。`-e NAME[:app]` で入れる名前(`\w+` で読めなければ上げる)は前置きの `VAR=` と同じに見る:`GH_TOKEN`・`GITHUB_TOKEN` はトークンを渡すだけで出し先を変えないので通し、`GH_REPO`・`GH_HOST` などの出し先を変える名前なら上げる。`GH_TOKEN=$(ghtkn get …) gh …` は、置換の中の `ghtkn get` は外向きでないので通し、外の gh をふだんどおり判定する。`ghtkn` のほかのサブコマンド(`auth`・`agent`・`git-credential`・`get`・`revoke` など)は git・gh を流さず、リポジトリへの書き込みもしないので通す(表に無いサブコマンドの語は、大域のオプションの読み違いかもしれないので、git・gh が出てくれば上げる)。`ghtkn get`・`ghtkn git-credential get` はトークンを標準出力に出すので、エージェントは流さない(hook はこれを止めない。値は `ghtkn exec` で子プロセスに渡す)。包みの作業場所を変えるオプション(`uv --directory`・`pnpm -C`/`--filter`・`npm --prefix`・`mise -C`、`direnv exec <別の場所>`)や、表に無いオプションのあとに位置引数が続く形で git・gh が出てくれば上げる。`op run`・`uv run` の `--env-file` と、`source`・`.` で読むファイルは、作業場所から開いて名前だけを見る(値は読まない。読めない、または同じコマンドで `cd` したあとの相対パスなら上げる)。`op run --environment`・`dotenvx run` は読み込む環境が見えないので、git・gh を流せば上げる。文字列で渡す形(`nix-shell --run '…'`、`npx -c '…'` など)は `bash -c` と同じに、`-c` の無い `nix shell`・`nix develop`・`nix-shell` は標準入力を読むシェルと同じに見る。中身を確かめられない包み(ref から実行ファイルが決まらない `nix run github:cli/cli`・`--expr`、`--` の無い `mise x` など)で git・gh の語が出てくれば上げる。控えとの照合も、この判定で止まる区切りの範囲で比べる。コマンド置換(`` ` ``・`$(…)`)の中も同じように見る。役はセッションの始まりに決めて控えるので、途中で `cd` しても、圧縮や再開のあとも外れない。hook が落ちたときは、外向きの操作を通さない側に倒す。ただし時間切れ(60 秒)のときは Claude Code がそのまま通すので、抜け道を全部ふさぐものではなく、事故を防ぐ柵として使う。

### 承認の控え

hook が上げた操作(上の表の「断る。上げる」の硬い柵)にユーザーの OK が下りたら、束ね役が控えを書いてから、タスクに `reply` で返す。控えは hook の柵を1回だけ開けるもので、マージは控えがあっても通さない。hook が止めない操作(settings.json と auto mode が決めるもの)には控えを書かない。

- 置き場所:`<状態ディレクトリ>/approvals/<id>.json`
- 中身:`{"id": "<id>", "worktree": "<タスクの worktree の絶対パス>", "dispatch": "<タスクの dispatch id>", "command": "<タスクが添えたコマンド>", "approvedBy": "user", "at": "<日時>"}`
- タスクの hook は、そのタスクの worktree あての控えで、外向きの操作の部分が同じコマンドだけを1回通し、使った控えを消す。`2>&1` の付け足しや `cd … &&` の前置きは比べない。本文や出し先が違えば別のコマンドと見る。使うトークンが違うとき(`gh` と `gh-upstream`、外した包みの有無とその前置き(`ghtkn exec -e` の app、`op run --env-file` のファイルなど))も別と見る。環境変数を触るコマンド(`GH_TOKEN=$(ghtkn get …)`・`ghtkn exec -e` など)は、値ごと字面で比べる(末尾のリダイレクトのほか。`cd … &&` の前置きも比べる)。
- 控えで通すときも、hook は許可(allow)を返さない。コマンドのほかの部分は、ふだんの許可の仕組みにそのまま任せる。

状態ディレクトリは `$ORCA_DESK_STATE`、無ければ `$XDG_STATE_HOME/orca-desk`(既定は `~/.local/state/orca-desk`)。

## はじめの用意(1回だけ)

1. 束ね役のフォルダを作り、Orca にフォルダのプロジェクトとして足す:`mkdir -p ~/orca-desk` と `orca repo add --path ~/orca-desk --kind folder`
2. 状態ディレクトリに2つのファイルを置く:
   - `config.json`:`{"owner": "<GitHub のオーナー>", "taskRoots": ["~/orca/workspaces"]}`。`taskRoots` は Orca が worktree を切る場所(Orca の設定の workspaces のディレクトリ)
   - `roles.json`:`{"~/orca-desk": "coordinator"}`。パスはぴったり同じときだけ当たる(下のフォルダには広がらない)。窓口はここに書かない(指名で決める)
3. Codex をタスクの下のワーカーにするなら、このプラグインの `codex/orca.rules` を `~/.codex/rules/orca.rules` に置く。置かないと、Codex のワーカーが報告を送る `orca orchestration` のコマンドで、sandbox の許可待ちになって止まる。設定を緩める操作なので、ユーザーが自分で置く。
   - 確認なしに流すのは、`orca orchestration` の `send`・`ask`・`check`・`reply` だけ(`orca` と Orca.app の中の実行ファイルの両方)。`worker-start`・`dispatch`・`worker-stop`・`reset`・`gate-resolve` などのほかの操作は、これまでどおり確認を取る。
   - 規則はコマンドの先頭の語で当たる。Codex がコマンドをシェルで包む(`/bin/zsh -lc "…"` など)と規則に当たらず、`send` などでも確認が出ることがある。
4. PR のマージを束ね役に知らせる自動処理を作る。Orca は PR がマージされても束ね役を起こさないので、15 分ごとにボードを見て、マージ済みなのに `completed` でないタスクのカードがあれば、束ね役に `orca orchestration send` で知らせる。GitHub の出来事をきっかけにする自動処理(`github.pr_merged` など)は Orca Cloud が要るので使わない。

   ```sh
   STATE="${ORCA_DESK_STATE:-${XDG_STATE_HOME:-$HOME/.local/state}/orca-desk}"
   MC="$STATE/bin/merged-cards"
   ls -l "$MC"    # 無ければ Claude のセッションを1つ開き直す(SessionStart の hook が写す)
   "$MC" --help | grep -q -- --notify    # 通らなければ古い版。プラグインを上げてセッションを開き直す
   RUN="ORCA_CLI_COMMAND=$(command -v orca) GH_CLI_COMMAND=$(command -v gh) $MC"
   mkdir -p ~/orca-desk-notify
   orca repo add --path ~/orca-desk-notify --kind folder
   (cd ~/orca-desk-notify && claude)    # 一度だけ開いて、このフォルダを信頼する。済んだら閉じる
   orca automations create --name "orca-desk マージの知らせ" --trigger "*/15 * * * *" \
     --provider claude --workspace "path:$HOME/orca-desk-notify" --reuse-session \
     --precheck "$RUN" \
     --prompt "orca-desk のマージの知らせ。次のコマンドを1回だけ流す: $RUN --notify
   出力や終わりのコードにかかわらず、流し直さずに止まる。これ以外の操作(カードの書き換え、ワーカーの停止、orca orchestration send、git、gh、ファイルの編集など)はしない。" \
     --json
   ```

   - `merged-cards` は `orca worktree ps --json` を読み、タスクのカード(`parentWorktreeId` の `::` の後ろのパスが、`roles.json` で `coordinator` にしたパスと同じもの)で、PR がマージ済みなのに `workspaceStatus` が `completed` でないものを探す。
     - 親だけで決め、`taskRoots` は見ない。Orca の worktree はみな `taskRoots` の下にあるので、ユーザーが自分で始めたワークスペースまで当たってしまうため(`taskRoots` は、hook がタスクの役を決めるのにだけ使う)。
     - 親の付け忘れのカード(親が無い・束ね役のフォルダでない)は拾わない。束ね役は、タスクを立てたら必ず親を付ける(「ボード」)。付け忘れに気付いたら、`--parent-worktree` を付け直せば次の回から拾う。
     - PR の状態は `linkedPR.state` から読む。Orca は `linkedPR` を null にして `linkedItems` に PR(`{provider: github, type: pr, number}`)だけを置くことがあるので、そのときは番号がいちばん大きい PR を `gh pr view <番号> -R <owner/repo> --json state,url` で確かめる(gh は読むだけ)。owner/repo は `linkedItems` の `url`、無ければ worktree の `git remote get-url origin` から取る。
     - リポジトリが取れない・gh が無い・gh が失敗したカードは、黙って飛ばさず `判定できなかった: …` を標準エラーに出す。ほかに当たりが無ければ 4 で終わる(その回はエージェントを立てない)。判定できなかったカードの知らせ済みの控えは消さない。
     - 引数なし(前の確かめ):まだ知らせていないものを1行1件の JSON で出す。あれば 0、無ければ 1、ボードが読めない・`desk.json` に束ね役が無いときは 2、当たりが無く判定できなかったカードがあれば 4 で終わる。0 以外なら、その回はエージェントを立てない。
     - `--notify`(エージェントが流す):1件ずつ束ね役に `PR #<番号> がマージされた(<表示名>)` を `orca orchestration send --type status` で送る。宛先は束ね役のセッション(`orca_session_id:…`)。`desk.json` の `coordinatorSession`、無ければ `coordinator` の dispatch を `worker-show --json --full` で読んで引く。自動処理のセッションは Run に結び付いていないので、最初のタスクを終えた dispatch あてに送ると `consumer_fenced` で断られる(終わった dispatch への send は続きの worker-start になり、Run の束ね役か動いている dispatch のワーカーしか流せない)。どちらからも引けなければ dispatch あてに送り、断られたら 3 で終わる。send は引数の配列で呼び(シェルを通さない)、件名・本文はスクリプトの中で組む。表示名や PR のタイトルに引用符・`$()`・改行などが入っても、コマンドは崩れない。エージェントは外から来た文字列でコマンドを組まない。
   - 同じマージは1回だけ知らせる。送れたものだけを `<状態ディレクトリ>/notified-merges.json` に控え、次からは出さない。送れなかったものは控えないので、次の回に送り直す(`--notify` は 3 で終わる)。カードが `completed` になるかボードから消えたら、控えからも外す。
   - 試験は `python3 -m unittest discover -s plugins/orca-desk/tests -v`(repo のルートで)。偽の orca で send を受け、本物のボードや束ね役には触れない。
   - 流す場所は、役の付かない専用のフォルダにする。`~/orca-desk` で流すと、hook がそのエージェントに束ね役の役を付ける(`roles.json` に当たる)。ホームのフォルダは Claude の信頼の確認が毎回出て、そこで止まる。`--reuse-session` で、回ごとに端末が増えないようにする。
   - スクリプトは、プラグインの中でなく `<状態ディレクトリ>/bin/merged-cards` を指す。プラグインの版が上がるとキャッシュのパスが変わるため。hook が SessionStart のたびに、使っている版のスクリプトをそこへ写す(中身が同じなら何もしない)。
   - Orca が流すシェルでは `orca` も `gh` も `PATH` に無いことがあるので、作るときの場所を `ORCA_CLI_COMMAND`・`GH_CLI_COMMAND` で渡す(前の確かめとエージェントの両方)。無ければ `PATH` から探す。
   - `orca automations run <id>` で手で流すと、前の確かめは飛ばされる。そのときも `--notify` は、知らせることが無ければ何も送らない。

## 窓口:始める

ユーザーに orca-desk を始めるよう頼まれたら、まず `desk.json` を読む。

- **`desk.json` があり、束ね役が生きている**(`orca agent show <coordinatorSession> --json` の `places` が空でない。`coordinatorSession` が無い古い `desk.json` なら、`worker-show --dispatch <coordinator> --json --full` の `worker.effects` の `sessionId` で見る):別のセッションが窓口。勝手に引き継がず、「窓口は別のセッションにある。引き継ぐか」をユーザーに聞く。束ね役の dispatch は最初のタスク(spec)を終えると `succeeded` になるので、dispatch の状態では生き死にを決めない。
- **無い、または束ね役が閉じている**:新しく始める。

```text
orca orchestration run-create --environment local --objective "orca-desk"
orca orchestration worker-start --environment local --worktree path:<束ね役のフォルダの絶対パス> --agent claude --keep-open --task-title "束ね役" --spec-file <spec> --json
: orca-desk claim-concierge --run <run_id> --coordinator <dispatch_id> --coordinator-session orca_session_id:<sessionId>
```

`<sessionId>` は、`worker-start --json` の出力(足りなければ `orca orchestration worker-show --dispatch <dispatch_id> --json --full`)の `worker.effects` のうち `kind` が `terminal` のものの `sessionId`。束ね役のセッションは dispatch と違って終わらないので、マージの知らせ(`merged-cards`)はこのセッションに送る。最後の行は何もしないコマンド(`:`)で、ほかのコマンドと混ぜずにそれだけで流す。hook がこれを見て、このセッションを窓口として `desk.json` に控える(`run`・`coordinator`・`coordinatorSession`・`concierge`)。hook は指名を控えたあと、このチャットのタブの名前を「窓口」に変える(`orca chat rename --session <ORCA_AGENT_SESSION_ID> --name 窓口`。orca は `ORCA_CLI_COMMAND`・`ORCA_CLI_BIN_DIR`・`PATH` の順で探す)。変える前の名前は `desk.json` の `conciergeTitle` に、チャットは `conciergeOrcaSession` に控える(引き継ぎで戻すため)。Orca の外のセッション(`ORCA_AGENT_SESSION_ID` が無い)や、orca が無い・失敗・時間切れ(1回 5 秒)のときは、名前は変えずに黙って終える。指名そのものは通る。同じチャットで指名し直したとき(束ね役の立て直しなど)は、控えた元の名前を保つ。

spec には、最初のタスクたち(リポジトリ、やること、完了の条件)と、「`orca-desk` スキルを読んでから始める」を書く。立てたら、窓口はターンを終える。

束ね役がいれば、新しいタスクは `orca orchestration send --to dispatch:<束ね役の dispatch>` で渡す。

## 窓口:引き継ぐ

窓口のセッションを閉じる・作り直すときは、新しいセッションで引き継ぐ。ユーザーに「窓口を引き継いで」と頼まれたら:

```text
orca orchestration run-use --id <desk.json の run>
: orca-desk claim-concierge --run <desk.json の run>
```

`run-use` で、束ね役の質問と報告の行き先が新しいセッションに移り、前のセッションはその Run から外れる。`claim-concierge` で `desk.json` の窓口が新しいセッションに替わり、前のセッションは次の hook から窓口でなくなる。束ね役はそのままなので、`desk.json` の `coordinator`・`coordinatorSession` は残る。

タブの名前:新しいセッションのタブは「窓口」になる(「窓口:始める」と同じ)。前の窓口のタブは、指名のときに控えた名前に戻す。戻すのは、前の窓口のチャットがまだ開いていて(`orca agent show` の `places` が空でない)、名前が「窓口」のままのときだけ。閉じていれば何もしない。手で別の名前に変えていれば、それを保つ。元の名前を控えていない(0.3.9 までに指名した、指名の前から「窓口」だった)ときも何もしないので、前の窓口のタブは手で直す。`/clear` で窓口を付け替えたときは、同じチャット(Orca のセッション ID は /clear をまたいで変わらない)なので、名前はそのまま。

`desk.json` に `coordinatorSession` が無い(0.3.7 までに始めた)ときは、引き継ぎのついでに控える。`merged-cards` は無くても dispatch から引くが、控えておけば worker-show が読めないときも届く。

```text
: orca-desk claim-concierge --run <desk.json の run> --coordinator-session orca_session_id:<束ね役の sessionId>
```

## 版が上がったとき

orca-desk が更新されても、開いているセッションに一斉に新しい版を流しには行かない。古い版のまま動いているセッションは、版の区切りで入れ替える。

hook は、窓口と束ね役の UserPromptSubmit で、自分の版(この hook が入っているプラグインの `.claude-plugin/plugin.json` の `version`)と、インストール済みの版(`$CLAUDE_CONFIG_DIR`、無ければ `~/.claude` の下の `plugins/installed_plugins.json` の `orca-desk@<マーケットプレイス>`)を比べる。インストール済みの方が新しければ、「orca-desk の新しい版 <新> がある。いまは <旧>。」と役ごとの動き方を、いつもの注意のあとに足す。

- 同じセッション・同じ版の組では1回だけ出す(控えは状態ディレクトリの `version-notices.json`)。さらに新しい版が出れば、もう1回出る。
- タスクと、役の無いセッションには出さない。
- `orca-desk@` で始まるキーがいくつかあるときは、hook のキャッシュの場所(`…/cache/<マーケットプレイス>/orca-desk/<版>`)と同じマーケットプレイスのものを使う。1つのキーにスコープがいくつかあるときは、`user` のものと、作業場所が `projectPath` の下にあるものを見て、版が1つに揃うときだけ使う。
- ファイルが無い・読めない・形が違う・版が数字と点の形でない・決まらないときは、黙って何も足さない。外向きの操作の柵など、hook のほかの働きには影響させない。

| 役 | 動き方 |
|---|---|
| タスク | 何もしない。新しく立てたタスクは新しい版で始まる |
| 束ね役 | 抱えているタスクが無い、手の空いたときに、窓口に `ask` で「束ね役を立て直してほしい」と上げる。タスクを抱えている間は、そのまま古い版で続ける |
| 窓口 | 区切りのよいところで、ユーザーに `/reload-plugins` を頼む。束ね役から立て直しを頼まれたら、下の手順で立て直す |

窓口:束ね役を立て直す

```text
orca orchestration worker-stop --dispatch <desk.json の coordinator>
orca orchestration worker-start --environment local --worktree path:<束ね役のフォルダの絶対パス> --agent claude --keep-open --task-title "束ね役" --spec-file <spec> --json
: orca-desk claim-concierge --run <desk.json の run> --coordinator <新しい dispatch_id> --coordinator-session orca_session_id:<新しい sessionId>
```

spec には「`orca-desk` スキルを読んでから始める」と、まだ窓口に送っていない報告や、続けて渡すタスクがあればそれを書く。最後の行は「窓口:始める」と同じく、それだけで流す(`desk.json` の束ね役が新しい dispatch とセッションに替わる。`--coordinator` だけを渡すと、前の束ね役の `coordinatorSession` は消え、`merged-cards` が新しい dispatch から引き直す)。

急ぎの例外:柵の抜け穴を塞ぐなど、安全にかかわる hook の直しは、区切りを待たずにすぐ立て直す。急ぎかどうかは、PR の段階で窓口が決める(PR の本文に、安全にかかわる急ぎのものかどうかを書く)。急ぎなら、マージのあと窓口はすぐにユーザーに `/reload-plugins` を頼み、束ね役がタスクを抱えていても立て直す。抱えているタスクは、新しい束ね役の spec に引き継ぐ。動いているタスクのセッションも、柵が効かないままでは困るなら、ユーザーと相談して立て直す。

## 束ね役:タスクを立てる

1. 最初に自分の Run を作る:`orca orchestration run-create --environment local --objective "<まとめの目的>"`
2. タスクごとに、新しい worktree にワーカーを立て、カードに表示名・`todo`・親を付ける(「ボード」):

   ```text
   orca orchestration worker-start --environment local --worktree new-top-level --repo id:<repoId> --name <repo>-<話題> --agent claude --keep-open --spec-file <spec>
   ```

   `<repoId>` は `orca repo list --json` で引く。リポジトリが Orca に無ければ、足してよいか窓口に上げる。
3. spec は1つで完結させる:対象、やること、編集してよい範囲、完了の証拠、成果物(PR の URL など)。PR にするなら「smart-pr の手順で」と書く。
4. 同じファイルを触るタスクを同時に走らせない。

## タスク:下にワーカーを立てる

Codex のレビュー(codex-review)などを下に立てるときは、先に自分の Run を作る。作らないと、下のワーカーが束ね役の Run に入ってしまう。下のワーカーの spec には「外向きの操作はしない。結果はタスクに返す」と書く。下のワーカーには orca-desk の hook が掛からないことがある(Codex など)。

## 片付け

タスクの PR がマージされたら、束ね役が片付ける。窓口には聞かない(どれも手元の操作で、外に何も出ないため)。

マージは、「はじめの用意」の自動処理が `PR #<番号> がマージされた(<表示名>)` という知らせ(type `status`)で束ね役に伝える。知らせが来たら、そのタスクを次の手順で片付ける。知らせの前に片付け済みなら、何もしない。

1. worktree に未コミット・未 push の変更が無いことを確かめる:`git -C <worktree> status --porcelain` が空で、`git -C <worktree> log @{u}..` も空(上流が無ければ、ブランチが PR に出した先と同じ commit を指していること)。あれば、片付けずに窓口へ上げる。
2. タスクのワーカーを止める。`worker_done` を送り終えたワーカーは `orca orchestration worker-release --dispatch <dispatch>`、まだ動いているものは `orca orchestration worker-stop --dispatch <dispatch>`。
3. カードを `--workspace-status completed` にする。
4. worktree そのものは消さない。Orca のワークスペースの片付けの規則が、マージ済みの PR のワークスペースを「merged」として当て、しばらく使われなければ決まった間隔で消す。

規則が無効の環境もある。`orca workspace cleanup report --json` の `result.nextRunAt` が `null` なら、規則は動いていない。そのときは、これまでどおり worktree を消してよいかを次のまとめの報告で窓口に聞き、OK が出てから消す。規則は Orca の設定にあり、CLI からは変えられない(`cleanup` は preview・report・run だけ)。
