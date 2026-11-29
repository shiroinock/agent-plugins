# orca-desk 受け箱(spike)

orca-desk の受け箱の試しのコード。設計は [../docs/inbox-design.md](../docs/inbox-design.md)。設計はユーザーが確かめた。作り込みは、設計の「設計を見て決めたこと」に沿って別の PR で進める。

- `src/panel.tsx`:右のサイドバーのパネル(一覧・詳細・やり取りの糸・答えの欄)
- `src/worker.ts`:ワーカー。チケットのファイルを読み、ユーザーの答えを `orca orchestration send`・`reply` で届ける。下の帯の数と通知
- `lib/store.mjs`:チケットのファイルの読み書き(CLI とワーカーで共通)
- `bin/inbox.mjs`:書き込みの口の CLI(`node bin/inbox.mjs add|say|close|list|show`)

## 試す

```sh
orca plugin validate .
orca plugin test .
orca plugin check .
orca plugin dev load .     # 承認を求められる。中身(trusted-worker、terminal:send など)を見てから --approve
```

チケットは `$ORCA_DESK_STATE`(無ければ `$XDG_STATE_HOME/orca-desk`、既定は `~/.local/state/orca-desk`)の下の `inbox/` に置く。
