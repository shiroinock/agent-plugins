# agent-plugins

![藍色の丸いロボットが部品の本体を抱え、緑色の角ばったロボットがそのケーブルの先の端子を、二段式の台の空いた口に差し込もうとしているイラスト](assets/header.png)

Claude Code と Codex で使えるプラグインのマーケットプレイス。どちらで使えるかはプラグインごとに違う(下の表を参照)。

| プラグイン | 中身 |
|---|---|
| [smart-pr](plugins/smart-pr) | PR を出す前の下ごしらえ(規約の確認、重複チェック、セルフレビュー、チェック、before/after、テンプレどおりの本文)を一続きでやるスキル |
| [codex-review](plugins/codex-review) | PR を出す前に Codex に1回だけレビューさせ、指摘を Claude が採用・却下・保留で判定するスキル(Claude Code 専用) |
| [codex-image](plugins/codex-image) | Claude にできないラスター画像の生成を Codex に任せるスキル。コンセプト12案のシートから選び、選んだ案だけを本生成する(Claude Code 専用) |
| [orca-desk](plugins/orca-desk) | Orca の上で、ユーザーと話すセッションを1つ(窓口)に保ったまま、タスクごとの worktree とセッションで並行作業を進める。役のプロンプト・hook・手順のスキル(Claude Code 専用)。はじめの用意は[スキル](plugins/orca-desk/skills/orca-desk/SKILL.md)の「はじめの用意」 |
| [shot-annotate](plugins/shot-annotate) | PR に貼る before/after のスクショに、変わった範囲の枠と番号を付ける CLI(Nix で動く)と、その使い方のスキル。枠ごとの拡大画像と、本文に貼る画像の置き場の行(Markdown の断片)も出す(Claude Code 専用) |
| [os-differences](plugins/os-differences) | Linux と macOS で結果が違うところ(OS そのものの違いと、CLI の GNU 版・BSD 版の違い)を、書く前に、触る分野の分だけ読むスキル |
| [term-check](plugins/term-check) | 日本語の文から「使わないと決めた言葉」を、形態素解析で見つける CLI(Nix で動く)。プラグインとしてはまだ登録していない |

codex-review と codex-image は、Claude Code から Codex を動かす。codex-image は [Orca](https://github.com/stablyai/orca) の worker として動かすので、Orca と Codex CLI が要る。codex-review は、Orca の中では worker、外では `codex exec` で動かすので、Codex CLI だけでも使える。Codex 側から使うものではないので、どちらも Codex のマーケットプレイスには載せていない。

## 入れ方

Claude Code:

```
claude plugin marketplace add shiroinock/agent-plugins
claude plugin install smart-pr@shiroinock
claude plugin install codex-review@shiroinock
claude plugin install codex-image@shiroinock
claude plugin install orca-desk@shiroinock
claude plugin install shot-annotate@shiroinock
claude plugin install os-differences@shiroinock
```

Claude Code のセッションの中からなら:

```
/plugin marketplace add shiroinock/agent-plugins
/plugin install smart-pr@shiroinock
/plugin install codex-review@shiroinock
/plugin install codex-image@shiroinock
/plugin install orca-desk@shiroinock
/plugin install shot-annotate@shiroinock
/plugin install os-differences@shiroinock
```

Codex(Codex に対応したプラグインだけ。今は smart-pr と os-differences):

```
codex plugin marketplace add shiroinock/agent-plugins
codex plugin add smart-pr@shiroinock
codex plugin add os-differences@shiroinock
```

更新するときは、マーケットプレイスを取り直してから、プラグインを更新する。

```
# Claude Code(反映には再起動が要る)
claude plugin marketplace update shiroinock
claude plugin update smart-pr@shiroinock
claude plugin update codex-review@shiroinock
claude plugin update codex-image@shiroinock
claude plugin update orca-desk@shiroinock
claude plugin update shot-annotate@shiroinock
claude plugin update os-differences@shiroinock

# Codex
codex plugin marketplace upgrade shiroinock
codex plugin add smart-pr@shiroinock
codex plugin add os-differences@shiroinock
```

## shot-annotate の CLI

プラグインを入れなくても、Nix があれば CLI だけ流せる。

```
nix run github:shiroinock/agent-plugins#shot-annotate -- --before before.png --after after.png --label 1:"説明"
```

依存は nixpkgs の版(`flake.lock`)で固定し、`nix build` / `nix run` で動かす前提(pip 用のロックファイルは置かない)。使い方は[スキル](plugins/shot-annotate/skills/shot-annotate/SKILL.md)を参照。リポジトリのルートの `flake.nix` が `packages.default`・`apps.default`・`devShells.default` を出す。`nix build` は試験も流す。

### `shot-annotate publish`:PR の画像を枝に置いて本文に入れる

`gh pr edit --attach` は GitHub App のトークンでは GitHub の側で断られる(cli/cli #14309・#14495)。そこで画像は、リポジトリの孤立した枝 `pr-images`(main とつながらず、`.github` も無いので push しても Actions は動かない)の `<PR 番号>/<ファイル>` に普通の `git push` で置く。push の資格は、ふだんの git の credential helper が決める。PR の本文は GitHub の API を使わずに組み立て、`gh pr edit --body-file` で書く。

```
gh pr view 123 -R owner/name --json body -q .body > body.md &&
nix run github:shiroinock/agent-plugins#shot-annotate -- publish \
  --repo owner/name --pr 123 \
  --image after.png --caption "after・明るいテーマ" \
  --body-file body.md --body-out body-new.md &&
gh pr edit 123 -R owner/name --body-file body-new.md
```

- 本文(`--body-file`)の `(画像:<説明>)` だけの行(`- `・`* `・`+ `・`1. `・`- [ ] ` のような箇条書きの印が付いていてもよく、印は残す。4 字以上の字下げは、上に箇条書きがあるときだけ残す。引用の `> ` は対象外)を、`![説明](https://github.com/owner/name/blob/pr-images/123/<ファイル>?raw=true)` に差し替える。`--caption` が本文の置き場の行と一致しない画像があると、何も上げずに止まる。`--body-file` を渡さなければ、Markdown を標準出力に出すだけ。検査で止まった回は `--body-out` の古いファイルも消す(`&&` でつなぐので、止まった回に前の本文を PR に送ることは無い)。
- 上げる前の検査(1 つでも当たれば何も上げず、終わりのコード 3 で止まる。理由は規則の名前だけを出し、当たった文字は出さない):
  - 画像の中の文字を OCR(tesseract、日本語と英語。明るい画面と暗い画面の両方)で読み、**禁止の語の一覧**と組み込みの形(`/Users/`・`/home/` のパス、メールアドレス、`ghp_`・`github_pat_`・`sk-`・AWS・Slack のトークン、JWT、秘密鍵、`op://`、`Authorization: Bearer|Basic` のヘッダー(値が伏せ字でも止める。折り返しや OCR の読み違いで値を確かめられないため。画像を切り抜く)、AWS のキーや設定行)に当たらないかを見る。画像の辺が 2000px を超えるときは、重なりのあるタイルに分けて拡大してから読む。大文字小文字・全角半角・カタカナとひらがな・空白・見えない文字・`1`/`l`/`i`/`|`/`0`/`o` の読み違いは同じものとして比べる。
  - 画像のファイル名・説明・出来上がった本文も同じ検査にかける。
  - tesseract が無い・失敗したときは検査できないので上げない。
  - 画像は画素から PNG を作り直して上げる(EXIF・テキストのチャンク・ICC プロファイルは残らない)。ファイル名は `<元の名前を安全な字にしたもの>-<内容のハッシュ>.png`。
- 禁止の語の一覧は、この公開のリポジトリには置かず、`$XDG_CONFIG_HOME/shot-annotate/deny.txt`(無ければ `~/.config/shot-annotate/deny.txt`、`--deny-file` で変えられる)から読む。1 行 1 語で、`#` から始まる行は注釈。ユーザー名や非公開のリポジトリの名前などを自分で入れる。一覧が無いと、組み込みの検査だけで進めてよいと `--allow-missing-deny-file` で言わない限り止まる。
- OCR は読めない字・潰れた字・装飾した字を取りこぼす。検査は最後の砦ではなく、上げる前に画像を目で見る手間の代わりにはならない。
- `--dry-run` は検査と出力だけで push しない。`--remote-url` は push 先を差し替える(試験や、別の資格の URL を使うとき)。
- **`pr-images` の枝は消さない。** 消すと、過去の PR の画像が見えなくなる。

## os-differences の項目を足す・確かめる

載せるのは、Linux と macOS で結果がほんとうに違うことを、短いスクリプトで起こせるものだけ。1件ごとに、次の3つをそろえる。

- `skills/os-differences/references/<分野>.md` の項目(見出しの終わりに `{#<id>}`)
- 違いを起こす `checks/<id>.sh`
- それぞれの OS で動かした結果 `expected/linux/<id>.txt`・`expected/macos/<id>.txt`(推測で書かず、その OS で `check.sh --write` を流して作る)

```
plugins/os-differences/check.sh          # いまの OS の結果を expected と比べる
plugins/os-differences/check.sh --write  # いまの OS の expected を書く
```

Linux の分は `nix flake check` の中で流れる。macOS の分は、macOS に付いてくる道具で、手で流す。

## 構成

- `.claude-plugin/marketplace.json`:Claude Code のマーケットプレイス
- `.agents/plugins/marketplace.json`:Codex のマーケットプレイス
- `plugins/<名前>/.claude-plugin/plugin.json`:Claude Code のマニフェスト
- `plugins/<名前>/.codex-plugin/plugin.json`:Codex のマニフェスト(Codex に対応したプラグインだけ)
- `plugins/<名前>/skills/<名前>/`:スキル本体(両方に対応したプラグインでは共有)

## プラグインを変えるとき

プラグインの中身(スキルなど)を変えたら、同じ PR でそのプラグインのマニフェストの `version` を上げる。`plugins/<名前>/.codex-plugin/plugin.json` もあるプラグインでは、`.claude-plugin/plugin.json` と両方上げて、2つの `version` をいつも同じ値にする。

Claude Code も Codex も、入れたプラグインを `version` ごとにキャッシュする。版を上げずに中身だけ変えると、更新の手順を流しても利用者の手元に新しい中身が届かない。
