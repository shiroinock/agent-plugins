# agent-plugins

Claude Code と Codex の両方で使えるプラグインのマーケットプレイス。

| プラグイン | 中身 |
|---|---|
| [smart-pr](plugins/smart-pr) | PR を出す前の下ごしらえ(規約の確認、重複チェック、セルフレビュー、チェック、before/after、テンプレどおりの本文)を一続きでやるスキル |

## 入れ方

Claude Code:

```
claude plugin marketplace add shiroinock/agent-plugins
claude plugin install smart-pr@shiroinock
```

Claude Code のセッションの中からなら:

```
/plugin marketplace add shiroinock/agent-plugins
/plugin install smart-pr@shiroinock
```

Codex:

```
codex plugin marketplace add shiroinock/agent-plugins
codex plugin add smart-pr@shiroinock
```

更新するときは、マーケットプレイスを取り直してから、プラグインを更新する。

```
# Claude Code(反映には再起動が要る)
claude plugin marketplace update shiroinock
claude plugin update smart-pr@shiroinock

# Codex
codex plugin marketplace upgrade shiroinock
codex plugin add smart-pr@shiroinock
```

## 構成

- `.claude-plugin/marketplace.json`:Claude Code のマーケットプレイス
- `.agents/plugins/marketplace.json`:Codex のマーケットプレイス
- `plugins/<名前>/.claude-plugin/plugin.json` と `.codex-plugin/plugin.json`:それぞれのマニフェスト
- `plugins/<名前>/skills/<名前>/SKILL.md`:スキル本体(両方で共有)
