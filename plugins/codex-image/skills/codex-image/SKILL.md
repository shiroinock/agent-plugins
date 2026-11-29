---
name: codex-image
description: Claude にはできないラスター画像の生成(イラスト、アイコンの原案、OGP 画像、README の見出し画像、テクスチャ、写真風のモックアップなど)を、Codex(Orca の worker)の画像生成に任せる。Claude が依頼をまとめ、Codex が生成して決めたパスに保存し、Claude が画像を見て要件どおりか確かめる。直しは2回まで。ユーザーが「画像を作って」「Codex で画像生成して」「codex-image」と頼んだとき、または作業の途中でラスター画像が必要になったときに使う。図やグラフ、単純な形のロゴ、UI は SVG・HTML・コードで Claude が描く方がよいので、このスキルは使わない。
---

# Codex で画像を作る

Claude はラスター画像を生成できないが、Codex はできる(Codex の機能 `image_generation`)。そこで、依頼と確認は Claude、生成は Codex、と分ける。

## 使うかどうかの判断
- **使う**:イラスト、写真風の画像、アイコンやキャラクターの原案、OGP 画像、見出し画像、テクスチャ、背景。
- **使わない**:構成図やフロー図、グラフ、文字が主役の画像、幾何学的なロゴ、UI。SVG・HTML・コードで描く方が、あとから直しやすく、差分も読める。
- 迷ったら、ユーザーに「ラスターで生成するか、SVG で描くか」を聞く。

## 手順

### 1. 依頼をまとめる
次の項目を、会話とリポジトリから決める。分からないものは、まとめてユーザーに1回で聞く。
- 用途(どこに、何のために使うか)
- 保存先のパス(リポジトリ内。既存の画像の置き場所に合わせる)。Codex には、保存先の拡張子の前に版の番号を入れたパス(`assets/og.png` なら `assets/og.v1.png`)に保存させる。直しのたびに `.v2`、`.v3` と別のファイルにして、前の版を残す
- サイズと縦横比、ファイル形式(既定は PNG)
- 中身と雰囲気(主題、色、画風)。既存の画像やデザインに合わせるなら、そのファイルのパス
- 入れてはいけないもの(文字、ロゴ、実在の人物など)

決めた内容を `image-request.md` に埋めて、scratchpad に置く。確認のときに使うので、**要件の一覧**(何が描かれていれば合格か)も依頼文に書いておく。

### 2. Codex の worker を起動する
- 起動の前に、作業ツリーをきれいにする。`git status --porcelain --untracked-files=all` が空でなければ、未 commit の変更を commit するか stash するか、ユーザーに聞く。そのうえで `git rev-parse HEAD` を控える(手順 3 で、Codex が変えたものだけを確実に見分けるため)。
- `codex features list` で `image_generation` が有効か確かめる。無効なら、ユーザーに伝えて止める。
- モデルは、`~/.codex/models_cache.json` の `models[].slug` のうち `-sol` で終わるものの中で一番新しいもの、effort は `medium` にする。ユーザーが別のモデルを指定したら、そちらに従う。
  ```sh
  python3 -I -c "import json,re;s=[m['slug'] for m in json.load(open('$HOME/.codex/models_cache.json'))['models'] if m['slug'].endswith('-sol')];print(max(s,key=lambda x:[int(n) for n in re.findall(r'\d+',x)]))"
  ```
- 初めて使うときは `orca skills get orchestration` でその版の手引きを読み、Orca の CLI の決まり(heredoc を使わない、ポーリングしない、など)に従う。
- 同じ worktree で起動する。直しを頼むので `--keep-open` を付ける。
  ```sh
  orca orchestration worker-start --environment local --worktree current --agent codex \
    --model <最新の sol> --effort medium --keep-open \
    --task-title "Codex 画像: <用途>" --spec-file <埋めた依頼文のパス>
  ```
- 起動したら**ターンを終える**。結果は Orca が `worker_done` で知らせてくる。

### 3. 画像を確かめる
- いちばん新しい版の画像を読み込んで、実際に見る。報告の文面だけで判断しない。
- 依頼文の要件の一覧を1つずつ照らし合わせる。あわせて、崩れた文字、指の数などの破綻、サイズと形式も確かめる。
- `git rev-parse HEAD` が控えたものと同じで、`git status --porcelain --untracked-files=all` に出るのが版のファイルだけであることを確かめる。違っていたら(Codex が commit した、版のファイル以外を変えた)、そこで止めてユーザーに伝え、手順 6 に進む。

### 4. 直しは2回まで
- 要件を満たしていないところがあれば、`orca orchestration send --to dispatch:<dispatch_id>` で、**要件のどれを満たしていないか**と、次の版の保存先(`.v2` など)を具体的に伝えて直してもらう。好みだけの直しは頼まない。送ったら**ターンを終え**、`worker_done` を待ってから手順 3 の確認をやり直す。
- 直しは2回まで(版は最大3つ)にする。3つ目の版でも要件をすべて満たせなければ、手順 5 で全部の版をユーザーに見せる。

### 5. ユーザーに見せて、使う版を決めてもらう
- 版ごとに、絶対パスと、要件の一覧の1つずつについて満たしたか(○/×)の表を見せる。Codex が使ったプロンプトも添える(あとで作り直すときに使う)。
- 要件をすべて満たした版があれば、それを使う案として示す。どの版も満たしていなければ、Claude は版を選ばない。表を見せて、どの版を使うか、作り直すか、SVG などで描くかをユーザーに選んでもらう。
- 使う版が決まったら、それを保存先のパス(版の番号なし)に移し、ほかの版のファイルは消す。
- commit するのは、ユーザーが画像を見て OK を出してから。

### 6. worker を閉じる
合格したとき、2回の直しで終えたとき、手順 3 で止めたとき、どこで終わっても必ず通る。`--keep-open` で起動しているので、自動では閉じない。`orca orchestration worker-release --dispatch <dispatch_id>` など、その版の手引きにある方法で閉じる。ユーザーが worker の chat を使い続けたいと言ったら、閉じずに残す。

## やらないこと
- 実在の人物、他社のロゴやキャラクター、既存の作品に似せた画像を頼む。
- 直しを3回以上回す。
- 図やグラフを、ラスター画像の生成で作る。
