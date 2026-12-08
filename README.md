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

codex-review と codex-image は、Claude Code から [Orca](https://github.com/stablyai/orca) の worker として Codex を動かす。Codex 側から使うものではないので、Codex のマーケットプレイスには載せていない。使うには Orca と Codex CLI が要る。

## 入れ方

Claude Code:

```
claude plugin marketplace add shiroinock/agent-plugins
claude plugin install smart-pr@shiroinock
claude plugin install codex-review@shiroinock
claude plugin install codex-image@shiroinock
claude plugin install orca-desk@shiroinock
claude plugin install shot-annotate@shiroinock
```

Claude Code のセッションの中からなら:

```
/plugin marketplace add shiroinock/agent-plugins
/plugin install smart-pr@shiroinock
/plugin install codex-review@shiroinock
/plugin install codex-image@shiroinock
/plugin install orca-desk@shiroinock
/plugin install shot-annotate@shiroinock
```

Codex(Codex に対応したプラグインだけ。今は smart-pr):

```
codex plugin marketplace add shiroinock/agent-plugins
codex plugin add smart-pr@shiroinock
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

# Codex
codex plugin marketplace upgrade shiroinock
codex plugin add smart-pr@shiroinock
```

## shot-annotate の CLI

プラグインを入れなくても、Nix があれば CLI だけ流せる。

```
nix run github:shiroinock/agent-plugins#shot-annotate -- --before before.png --after after.png --label 1:"説明"
```

依存は nixpkgs の版(`flake.lock`)で固定し、`nix build` / `nix run` で動かす前提(pip 用のロックファイルは置かない)。使い方は[スキル](plugins/shot-annotate/skills/shot-annotate/SKILL.md)を参照。リポジトリのルートの `flake.nix` が `packages.default`・`apps.default`・`devShells.default` を出す。`nix build` は試験も流す。

## 構成

- `.claude-plugin/marketplace.json`:Claude Code のマーケットプレイス
- `.agents/plugins/marketplace.json`:Codex のマーケットプレイス
- `plugins/<名前>/.claude-plugin/plugin.json`:Claude Code のマニフェスト
- `plugins/<名前>/.codex-plugin/plugin.json`:Codex のマニフェスト(Codex に対応したプラグインだけ)
- `plugins/<名前>/skills/<名前>/`:スキル本体(両方に対応したプラグインでは共有)

## プラグインを変えるとき

プラグインの中身(スキルなど)を変えたら、同じ PR でそのプラグインのマニフェストの `version` を上げる。`plugins/<名前>/.codex-plugin/plugin.json` もあるプラグインでは、`.claude-plugin/plugin.json` と両方上げて、2つの `version` をいつも同じ値にする。

Claude Code も Codex も、入れたプラグインを `version` ごとにキャッシュする。版を上げずに中身だけ変えると、更新の手順を流しても利用者の手元に新しい中身が届かない。
