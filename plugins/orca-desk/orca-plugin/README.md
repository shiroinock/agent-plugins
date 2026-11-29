# orca-desk 受け箱

orca-desk の受け箱。設計は [../docs/inbox-design.md](../docs/inbox-design.md)。チケットは「何をどこで開くか」を指し、パネルのボタンで Orca のタブに開く。ファイルや画面へのコメントは、開いた先の行コメント・注釈で付ける(設計の 8)。

- `src/panel.tsx`:右のサイドバーのパネル(一覧・詳細・開く先のボタン・やり取りの糸・答えの欄)
- `src/worker.ts`:ワーカー。チケットのファイルを読み、開く先を `orca file open`・`orca tab create`・`workspace.open` で開く。ユーザーの答えを `orca orchestration send`・`reply` で届ける。下の帯の数と通知
- `lib/store.mjs`:チケットのファイルの読み書き(CLI とワーカーで共通)
- `bin/inbox.mjs`:書き込みの口の CLI(`node bin/inbox.mjs add|say|close|list|show`)

## 試す

```sh
orca plugin validate .
orca plugin test .
orca plugin check .
orca plugin dev load .     # 承認を求められる。中身(trusted-worker、terminal:send、workspace:write など)を見てから --approve
orca plugin install .      # 正式に入れる。キーは local.desk-inbox
```

id は `desk-inbox`。`orca-` で始まる id は Orca の公式のカタログからしか入れられない(`plugin_blocked`)ため、使わない。

チケットは `$ORCA_DESK_STATE`(無ければ `$XDG_STATE_HOME/orca-desk`、既定は `~/.local/state/orca-desk`)の下の `inbox/` に置く。
