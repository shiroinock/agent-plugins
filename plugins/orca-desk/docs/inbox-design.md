# orca-desk 受け箱の設計

ユーザーの TODO(決める・読む・打つ・渡す)を、チケットとして手元に貯めて、順に片付けるための Orca のプラグイン。

- いまは、束ね役から上がった判断を、窓口がチャットで1問ずつ聞いている。
- 数が増えると、チャットでは追いきれない。
- 画像やリンクを添えたい。あとから見返したい。コメントで追加の対応を頼みたい。

受け箱は、これをファイルのチケットと、Orca のサイドバーのパネルで受ける。

試しのコード(spike)は [`../orca-plugin/`](../orca-plugin/) に置いた。設計はユーザーが確かめた(「設計を見て決めたこと」)。作り込みは、この決めたことに沿って進める。

![受け箱のパネル。急ぎ・決める・あなた待ちの印、本文、画像を開くボタン、リンク、出どころと届け先、やり取りの糸(1回目は届かなかった、2回目は届けた、試しの送り先の返事)、選択肢のボタンとコメントの欄](inbox-panel.png)

## 決めごと(ユーザーが決めたこと)

- Orca cloud は使わない(`orca artifacts share` などを使わない)。データはすべて手元に置く。
- 手元で動く Orca のプラグインにする。サイドバーのパネルと、裏で動くワーカーで作る。
- チケットは一方通行にしない。やり取りの糸にする。
  - ユーザーの書き込みは、担当のエージェントに届き、エージェントが起きる。
  - エージェントの返事は、同じチケットに戻る。
  - コメントで追加の対応を頼める。
- 画像とリンクを入れられる。リンクは `shell.openExternal` で開く。

## 設計を見て決めたこと

ユーザーが、この設計の「7. 決めきれなかったこと」に答えた。下の各節の「案」は、ここで決まった。

| | 決めたこと | 節 |
|---|---|---|
| 届け先 | 窓口に届ける。窓口が束ね役に `orchestration reply --id <origin.messageId>` で返す | 3 |
| 承認 | 外向きの操作の承認は、当面チケットで出さない。いまどおりチャットで窓口が聞き、束ね役が控えを書く | 5 |
| チャットとチケットの分け方 | 5 の表のとおり。急ぎ(`now`)はチケットに積み、チャットにも一言出す | 5 |
| 届けるための端末 | 専用のフォルダ `~/orca-desk-inbox` に開く(役の付かないフォルダ。Orca にフォルダのプロジェクトとして足す) | 3 |
| 置き場所と版 | `plugins/orca-desk/orca-plugin/` に置き、orca-desk と同じ版で出す | — |
| 済んだチケット | 畳んで残す。消さない | 1 |

## 1. チケットの形

置き場所は orca-desk の状態ディレクトリの下、`<状態ディレクトリ>/inbox/<id>/` にする。状態ディレクトリは hook と同じ決め方で、`$ORCA_DESK_STATE`、無ければ `$XDG_STATE_HOME/orca-desk`(既定は `~/.local/state/orca-desk`)。

```text
<状態ディレクトリ>/inbox/
  config.json                 # 受け箱の設定(届けに使うワークスペースなど)
  t-20261129-fb3b05/
    ticket.json               # チケットの全部(頭とやり取りの列)
    files/header-small.png    # チケットに入れた画像(写しを置く)
    out/3-<時刻>.body|.out|.code   # 届けたときの本文・orca の出力・終わりのコード
    .lock/                    # 書き込みの間だけある錠(mkdir)
```

プラグインの private storage(`storage:own`)には、通知済みの控えだけを置く。チケットは置かない。ファイルにしておけば、エージェントと窓口が CLI で読み書きできる。

`ticket.json`(`schema: 1`):

| 欄 | 中身 |
|---|---|
| `id` | `t-<年月日>-<6桁の16進>`。形を正規表現で確かめ、パスの組み立てにはこの形のものしか使わない |
| `kind` | `decide`(決める)・`read`(読む)・`type`(打つ)・`hand`(渡す) |
| `urgency` | `now`(急ぎ)・`today`(今日)・`later`(あとで)。一覧はこの順、同じなら古い順 |
| `title`・`body` | 始まりの問い。本文は Markdown |
| `images` | `[{file: "files/<名前>", alt}]`。チケットのフォルダからの相対パス |
| `links` | `[{url, label}]`。`http:`・`https:`・`mailto:` だけ(`shell.openExternal` が開けるもの) |
| `targets` | 開く先(「8. 開く先とコメント」)。`[{kind: "file", path, startLine?, endLine?} \| {kind: "image", path} \| {kind: "workspace", path} \| {kind: "pr", repo, number, url}]`。パスは正規化した絶対パス。中身は写さず、指すだけ |
| `choices` | `[{id, label}]`。パネルのボタンになる。無ければコメントだけ |
| `status` | `user`(あなた待ち)・`agent`(エージェント待ち)・`done`(済み) |
| `origin` | 出どころ。`run`・`dispatch`・`taskId`・`messageId` |
| `deliverTo` | 答えの届け先。`{kind: "send", to: "dispatch:ctx_…" \| "orca_session_id:…"}` か `{kind: "reply", id: "<message id>"}`。チケットを作るときに決め、あとから変えない |
| `thread` | やり取りの列。`{seq, at, by, text, choice?, images?, delivery?}`。`by` は `user`・`窓口`・`束ね役`・`task_…` など |
| `createdAt`・`updatedAt` | ISO 8601 |

ユーザーの書き込みには `delivery` が付く。`pending`(届け中)・`sent`(届けた。`messageId` 付き)・`failed`(届かなかった。`error` 付き)。

状態は書き込みで動く。ユーザーが書けば `agent`、ほかの誰かが書けば `user`、閉じれば `done`。CLI の `--status` で上書きもできる。ユーザーの書き込みが届かなかった(`failed`)ときは、受け取った人がいないので `user` に戻す(あなた待ちの数と知らせに戻る)。

済んだ(`done`)チケットは消さない。パネルでは畳んで一覧の下に置き、開けば糸をそのまま読める。

## 2. 書き込みの口

### CLI

プラグインに同梱する([`bin/inbox.mjs`](../orca-plugin/bin/inbox.mjs))。Node の標準だけで動き、ワーカーと同じ [`lib/store.mjs`](../orca-plugin/lib/store.mjs) を使う。

```sh
inbox add   --kind decide --urgency now --title "…" [--body-file f.md] [--image a.png]... \
            [--link "URL ラベル"]... [--choice id=ラベル]... --deliver-to dispatch:ctx_<id>|reply:<msg>|session:<orca_session_id:…> \
            [--open-file /abs/path[#L10[-L20]]]... [--open-image /abs/a.png]... [--open-workspace /abs/dir]... [--pr owner/repo#12]... \
            [--run <run>] [--dispatch <id>] [--task <id>] [--message <id>] --by 窓口
inbox say   <id> --by <名前> --text "…" [--image a.png]... [--status user|agent|done]
inbox close <id> --by <名前> [--text "…"]
inbox list  [--status user|agent|done] [--json]
inbox show  <id>
```

- `--by user` は断る。ユーザーの書き込みはパネルからだけ。ただし、これは事故を防ぐ柵で、守りの境界ではない(「5. 承認」)。
- 1つのチケットの書き込みは、`mkdir` の錠で1人ずつにする。`ticket.json` は一時ファイルに書いてから `rename` で入れ替える。CLI とワーカーが同時に書いても、途中のファイルを読まない。
- 作り込みでは、`merged-cards` と同じように、hook が `<状態ディレクトリ>/bin/inbox` へ写す。プラグインの版が上がるとキャッシュのパスが変わるので、エージェントには写した先を教える。いまの spike は、届ける本文にプラグインの中のパスを書いている。

### 画像は写しを置く

`--image <パス>` は、画像をチケットの `files/` に写す。元のパスは控えない。

- 元のファイルは、worktree の片付けやスクラッチパッドの掃除で消える。あとから見返せない。
- パネルは手元のファイルを読めない。ワーカーがファイルを渡すので、渡してよい範囲を「チケットの `files/` の中」に絞れる。パスで参照する形だと、ワーカーが任意のパスを読むことになる。
- png・jpg・gif・webp だけ。1枚 5 MiB まで。名前は英数字と `._-` に直す。
- 開くとき(`imagePath`)も、`files/` の中で拡張子が画像のものだけを通す。`ticket.json` と `files/` は同じユーザーのエージェントが直接書けるので、画像でないもの(`.command`・`.app` など)を OS に開かせない。シンボリックリンクも断る(`lstat` でふつうのファイルだけ。写しにリンクは生まれないので、正しい使い方は壊れない)。

**分かったこと**:Orca 1.4.281 の components の `Image` は、プラグインのフォルダの中のファイルしか出さない作りで、URL と data: を受けない(`PluginDeclarativeImage.tsx`。不具合ではない)。data: URL を渡すと「このバージョンの Orca では Image を利用できません」と出る(`ui.has('Image')` は true を返す)。そこでパネルには画像を出さず、「画像を開く」ボタンで、届けに使うワークスペースのブラウザのタブに開く(spike は OS の既定のビューアだった)。原寸で見るのと注釈は、そのタブで行う(「8. 開く先とコメント」)。

## 3. ユーザーの答えをエージェントに届ける道

### 届け方(試しで確かめた)

ワーカーの子プロセスから `orca orchestration send` を流すと、断られる。

```text
error: no_active_sender_terminal: Could not determine the calling terminal for this orchestration command.
Pass --from with your own terminal's handle — another pane's handle would act on its mailbox —
or run the command inside a live Orca terminal with ORCA_TERMINAL_HANDLE set.
```

`--from` にほかの端末の handle を渡すと、その端末になりすますことになる。そこで、ワーカーは `terminal.create` で自分の端末を開き、その中で流す(`terminal:send` と `workspace:read` が要る)。

1. ユーザーの書き込みをチケットに足す(`delivery: pending`)。
2. 本文を `out/<seq>-<時刻>.body` に書く。
3. `terminal.create` で端末を開き、次のコマンドを流す。

   ```sh
   'orca' 'orchestration' 'send' '--to' 'dispatch:ctx_…' '--type' 'status' '--subject' '受け箱: t-…' '--body-file' '<…>.body' '--json' > '<…>.out' 2>&1; echo $? > '<…>.code'; exit
   ```

   - シェルに入るのは、正規表現で形を確かめた届け先・チケットの id・パスだけ。どれも単一引用符で包む。
   - チケットのタイトルや本文、ユーザーのコメントは、ファイルで渡す。
   - `reply` のときは `orca orchestration reply --id <msg> --body-file …`。
4. `.code` を 30 秒まで待ち、`.out` の JSON から `messageId` を取って `delivery: sent` にする。0 でなければ `failed` と出力を控え、状態を `user` に戻す。
5. 開いた端末は閉じる(`terminal.close`。プラグインが開いた端末なので閉じられる)。

端末は、専用のフォルダ `~/orca-desk-inbox` に開く。役の付かないフォルダにするのは `merged-cards` と同じ理由で、`~/orca-desk` で開くと束ね役の役が付き、ホームのフォルダは信頼の確認で止まる。場所は `<状態ディレクトリ>/inbox/config.json` の `deliveryWorkspace`(パス)で変えられる。spike は、`config.json` が無ければ、いま開いているワークスペースに開く。

### 届け先:窓口を通す

チケットを作るときに `deliverTo` を決める。

| 作った人 | 出どころ | `deliverTo` |
|---|---|---|
| 窓口(束ね役の `ask` を積んだ) | `origin.messageId` = 束ね役の問いの id | 窓口のセッション(`orca_session_id:<desk.json の concierge>`) |
| 窓口(自分の用事) | — | 窓口のセッション |
| 束ね役・タスク | — | 積まない。束ね役は窓口に `ask` し、窓口が積む |

orca-desk の「窓口が束ね役との間に立つ」決まりを守るため、ユーザーの答えは窓口に届け、窓口が束ね役に `orchestration reply --id <origin.messageId>` で返す。

- 窓口は、答えを読んで、足りなければチケットで聞き返せる。
- 束ね役やタスクから見たやり取りは、いまと変わらない。
- 窓口が起きる回数は、いまのチャットで答えるときと同じ。

別案は、受け箱から束ね役に直接 `reply --id` すること。窓口が起きずに済む。ただし、間に立つ決まりが崩れる。また、Run に入っていない端末からの `reply` が `consumer_fenced` で断られるおそれがある(`merged-cards` で見た断り方。試していない)。

### 送り先を間違えない

- `deliverTo` は、チケットを作るときに、出どころの id(`desk.json` の窓口、問いの message id)から決める。パネルからは変えられない。
- 届け先の形は、チケットを作るとき(`addTicket`)と届けるとき(ワーカー)の両方で、正規表現で確かめる(`dispatch:ctx_…`・`orca_session_id:<16進とハイフン>`・message id)。作るときに形が違えば断る。届けるときに違えば送らずに `failed` にする。
- パネルには、出どころと届け先を出す。
- 届けた本文の件名と頭に、チケットの id を入れる。受け取った側は、どのチケットへの答えかを取り違えない。
- 届けた `messageId` を、チケットのやり取りに控える。

### エージェントの返事が戻る道

受け取ったエージェントは、`inbox say <id> --by <名前> --text "…"` でチケットに書く。状態は `user`(あなた待ち)に戻る。ワーカーはファイルの変更を見張っていて(`fs.watch`)、パネルを描き直し、知らせを出す。済んだら `inbox close`。

## 4. 知らせ

- 下の帯(`statusBarItems`):「受け箱 <あなた待ちの数>」。急ぎがあれば warning、あれば accent、無ければ neutral。押すと右のサイドバーを開く。`main` と帯の項目があるので、プラグインが有効な間、ワーカーは動き続ける。
- デスクトップの通知(`notifications.show`):チケットが「あなた待ち」になったとき、やり取りの番号ごとに1回出す。同じチケットでも、新しい返事が来ればまた出す。通知済みの控えは `storage:own` に置く。急ぎは題に「(急ぎ)」を付ける。

## 5. orca-desk の決まりとの合わせ方

### チャットとチケットの分け方

| もの | チャット | チケット |
|---|---|---|
| ユーザーの判断が要る問い(仕様の選択、方針の衝突) | 急ぎのときだけ、一言とチケットの id | 積む(`decide`) |
| 読んでほしいもの(PR、設計、報告) | — | 積む(`read`)。リンクと画像を付ける |
| ユーザーが打つもの(`/reload-plugins`、パスワード、2段階の認証) | 急ぎのときだけ | 積む(`type`)。何をどこで打つかを書く |
| ユーザーに渡してほしいもの(ファイル、鍵、アカウント) | — | 積む(`hand`) |
| 完了・進捗のまとめ | いまどおり | 積まない |
| 外向きの操作の承認 | いまどおり(下の「承認」) | 当面は積まない |
| ユーザーとの話そのもの | いまどおり | 積まない |

- 急ぎ(`now`)は、チケットに積んだうえで、チャットにも一言出す。チャットで答えが来たら、窓口がチケットに `say` で書き、閉じる。
- 窓口は、ユーザーに「状況は?」と聞かれたら、ボードに加えて `inbox list --status user` も読む。

### 外向きの操作の承認を、チケットで出してよいか:当面は出さない

チケットの答えを、承認の控え(`approvals/<id>.json`)の根拠にするのは危うい。パネルのボタンを押したのが本当にユーザーかを、いまの形では確かめられない。

- `ticket.json` はふつうのファイル。同じユーザーで動くエージェントは、`"by": "user"` の書き込みを直接書ける。CLI の `--by user` の断りは、柵でしかない。
- `orca plugin dev request <plugin> inbox.answer --data …` は、パネルのボタンと同じハンドラを呼べる(試しでも、この形で届けた)。dev で読み込んだプラグインなら、どのエージェントでも答えを作れる。
- `orca plugin shot --act` は、パネルのボタンを押せる(Orca の窓が隠れているか、最小化されているときだけ)。Orca は、これを人の押下と区別している(`shell.openExternal` が断られる)。ただし、ハンドラの側からは区別が付かない。
- 届ける本文には、チケットのタイトルとユーザーのコメントが入る。タイトルはエージェントが書いたものなので、受け取る側への指示の混ぜ込み(prompt injection)の道にもなる。受け取る側は、チケットの文字列をデータとして読む。

承認をチケットで出すなら、少なくとも次の条件が要る(作り込みのときに決める):

1. 承認のチケットは、ワーカーの中でだけ受ける。人の押下でしか通らない Orca の呼び出し(`files.saveAs` などの user gesture が要るもの)をボタンの中で通し、`--act` や `dev request` では通らないようにする。いまの host API に、押下を確かめるだけの呼び出しは無い。
2. ワーカーが、プラグインの暗号化された secrets(`secrets:own`。OS の鍵束で守る)にある鍵で、承認の書き込みに署名する。控えには署名を入れる。hook はその鍵を読めないので、確かめる口をワーカーが持つ(hook から `plugin.request` は呼べないので、ここは別の手立てが要る)。
3. 控えとのつなぎ方:ワーカーが `approvals/<id>.json` を書き、`"approvedBy": "user"` に加えて `"via": "inbox"`・`"ticket": "<id>"`・`"seq": <番号>` を入れる。コマンドは、チケットを作るときに `command` 欄に置いた文字列そのままにする(タスクが添えたもの)。

この条件がそろうまでは、承認はいまどおり、チャットで窓口が聞き、束ね役が控えを書く。

## 6. spike の範囲

試しのコードは spike としてこの PR に入れた([`../orca-plugin/`](../orca-plugin/))。`orca plugin create --template worker-panel` の雛形から作った。

| 入れたもの | 入れていないもの(作り込みで) |
|---|---|
| チケットのファイルの形と、CLI(`add`・`say`・`close`・`list`・`show`) | CLI を `<状態ディレクトリ>/bin/` に写す hook |
| パネル:一覧(急ぎの順)、詳細、糸、選択肢のボタン、コメントの欄、リンク | 開く先のボタン(作り込みで入れた。「8.」)、済みのものを畳む・探す |
| ワーカー:`terminal.create` で `orchestration send`・`reply` を流し、届いたかを控える | 届かなかったものを送り直すボタン、窓口のセッションを `desk.json` から引く |
| 下の帯の数、デスクトップの通知 | 承認のチケット |
| 試験:store(`orca plugin test`)、パネルの描画(`orca plugin check`) | ワーカーの試験(`mountWorker`)、CLI の試験 |

### 試しの結果

- `orca plugin dev load` で読み込み、`orca plugin shot` でパネルを撮った(上の画像)。下の帯に「受け箱 1」が出ることも、`shot --status-bar` で確かめた。
- 試しのチケットを `inbox add`(届け先は、束ね役が用意した何もしないワーカー)で作った。
- 答えは `orca plugin dev request . inbox.answer`(パネルのボタンと同じハンドラ)で書いた。`shot --act` でボタンを押す形は、Orca の窓を隠す必要があるので使わなかった。
  - 1回目:ワーカーの子プロセスから流した → `no_active_sender_terminal` で断られた(画像の赤い字)。
  - 2回目:`terminal.create` の端末から流した → `{"ok":true,"result":{"messageId":"msg_…"}}`。`orchestration worker-read` で、送り先のワーカーが起きて「受け取った」と書いたことを確かめた。
- 送り先の返事は `inbox say` でチケットに書き、パネルの糸に出た。状態は「あなた待ち」に戻った。

## 7. 決めきれなかったこと

「設計を見て決めたこと」で、すべて決まった。

## 8. 開く先とコメント

ユーザーの判断で、チケットの中身をパネルに全部出すのはやめた。チケットは「何をどこで開くか」を指すだけにし、見るのとコメントは Orca にもとからあるタブで行う。HTML の custom editor でピンや引用のコメントを作る案は取りやめた。

### 形

1. チケットの `targets` が開く先を指す:ファイル(行の範囲つき)、画像、ワークスペース、PR。パスは絶対パスで、どの worktree のものかは、開くときにワーカーが `workspace.list` から決める(パスを含むワークスペースのうち、いちばん深いもの)。
2. パネルのボタンで開く。パネルから来るのはチケットの id と開く先の番号だけで、パスはワーカーがチケットのファイルから読む。

   | 開く先 | ボタン | ワーカーが流すもの |
   |---|---|---|
   | ファイル | ファイル: `a.ts:10–20` | `orca file open <path> --line <始まり> --worktree path:<ws> --focus`(Orca のエディタのタブ) |
   | 画像 | 画像: `a.png` | 同じく `orca file open`(Orca の画像のタブ) |
   | 画像 | ブラウザで開く | `orca tab create --url file://<path> --worktree path:<ws> --focus`(Orca のブラウザのタブ。注釈と描き込みが使える。描き込みは注釈の道具で選ぶ。プラグインから道具を選んだ状態では開けない) |
   | ワークスペース | ワークスペース: `<名前>` | host の `workspace.open`(`workspace:write` が要る) |
   | PR | リンク | パネルが `shell.openExternal` で開く |
   | チケットに写した画像(`images`) | 画像を開く | 届けに使うワークスペースのブラウザのタブで開く |

   ブラウザのタブは、同じ URL のタブがそのワークスペースにあれば `orca tab switch --page <id> --focus` で前に出し、無いときだけ作る(押すたびに増やさない)。`orca tab list` や `switch` が失敗したら、黙って作る。

   `orca` は `execFile` で流し、シェルを通さない。host の `editor.open` は行を指せないので、ファイルと画像は CLI で開く。CLI は Orca の端末の外(ワーカーの子プロセス)からでも流せた(`orchestration send` と違い、送り手の端末が要らない)。
3. コメントは Orca にもとからある機能で付ける:ファイルと差分の行コメント(diff-comments)、ブラウザのタブの注釈(annotate。`orca tab annotations` で読める)。どちらも、開いたタブの「Send notes」から、そのワークスペースのエージェントに直接届く。受け箱はコメントを運ばない。
4. 届け先の決まり:
   - ファイルや画面へのコメントは、開いた場所のタスクに直接届いてよい(窓口を通さない)。
   - チケットの選択肢への答えと判断は、これまでどおり窓口を通す(「3. 届け先」)。
5. パネルが持つのは、一覧・状態・選択肢への答え・短いやり取りだけ。

画像にコメントしてもらうなら、エージェントは画像を自分の worktree に置いて `--open-image` で指す。チケットに写した画像(`--image`)は届けに使うワークスペース(`~/orca-desk-inbox`)で開くので、そこでの注釈はタスクに届かない(見る用)。

### 足した権限:`workspace:write`

ユーザーの OK を取って、プラグインの権限に `workspace:write` を足した。

- なぜ要るか:host の `workspace.open`(パネルの「ワークスペース」のボタン)は、この権限が無いと `capability_denied` で断られる。host の `editor.open` も同じ権限が要る。いまのファイル・画像のボタンは、行を指せる `orca file open` を CLI で流すので `editor.open` を使っていないが、使うときもこの権限で足りる。
- できるようになること(Orca の承認の画面の文):ワークスペースを開く・名前を変える、プロジェクトをサイドバーから隠す・出す、端末に移る、ファイルを Orca で開く、Orca の組み込みのコマンドを流す。
- 受け箱が使うのは `workspace.open` だけ。開く先はチケットのファイルから読み、パネルから来るのは番号だけにしている(パネルから任意のワークスペースは開けない)。
- 権限が増えると fingerprint が変わり、Orca が読み込む前に承認を求める。

### 試しの結果

試し先は `~/orca-desk-inbox`(フォルダのプロジェクトとして Orca に足した)の中だけにし、外には何も出していない。画面収録は使っていないので、タブの見た目は確かめていない。

- (a) 画像
  - `orca file open trial/inbox-panel.png --worktree path:~/orca-desk-inbox` → `{"kind": "image", "opened": true}`。Orca の画像のタブで開く。
  - `orca tab create --url file://…/inbox-panel.png --worktree path:~/orca-desk-inbox` → `orca tab list` で `loaded: true`・`title: "inbox-panel.png (380×1013)"`。ブラウザのタブで file: の画像が読める。注釈のツール(Annotate・Draw)はブラウザのタブのものなので、この画像にも使える。ユーザーが付けるまでは `orca tab annotations` は空(`[]`)。
  - パネルのボタンと同じハンドラ(`orca plugin dev request . inbox.openTarget`)で、ファイル(行つき)・画像のタブ・ブラウザのタブが開いた(`{"opened": true}`)。ワークスペースは `workspace:write` が無いと `capability_denied` で断られたので、マニフェストに足した。ユーザーの承認で読み直したあとは、`workspace.open` も `{"opened": true}` になった。
- (b) 行コメントと注釈の届き方(Orca 1.4.281 のコードで確かめた。手で送る試しはしていない)
  - 送るときに「Send notes to」のメニューが出る。並ぶのは、そのワークスペースで開いているエージェント(チャットと端末)と「New agent」(そのワークスペースに新しく立てる)。ほかのワークスペースのエージェントは出ない。
  - 本文は `File: <path>` / `Line: 10`(範囲なら `Lines: 10-20`)/ `User comment: "…"` の形(`diff-comments-format.js`)。Markdown のノートは引用(`Excerpt:`)も付く。ブラウザの注釈は「Design Feedback」の見出しで、ページの URL と、要素ごとの番号つきの項目になる。
  - したがって、コメントはユーザーが選んだ、開いた先のワークスペースのエージェントに、プロンプトとして届く。受け箱の届け(`orchestration send`)は通らない。
