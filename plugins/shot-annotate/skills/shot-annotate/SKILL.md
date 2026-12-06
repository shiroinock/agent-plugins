---
name: shot-annotate
description: PR の本文に貼る before/after のスクショに、変わった範囲の枠と番号を付け、枠ごとの拡大画像と、本文に貼れる Markdown の断片を出す CLI(shot-annotate)の使い方。PR に画像を貼るとき、貼るだけでは「どこを見ればよいか」が伝わらないので、必ずこれを通す。ユーザーが「スクショに印を付けて」「どこが変わったか分かるようにして」「shot-annotate」と頼んだとき、または PR に貼る before/after の画像を用意するときに使う。
---

# スクショに印を付ける(shot-annotate)

before と after の画像を比べ、変わった範囲を目立つ枠で囲んで ①②… と番号を振る。明るいテーマでも暗いテーマでも見えるよう、枠は黒・白・ピンクの三重にしてある。

## 流し方

Nix で動く(ImageMagick などは要らない。Python・Pillow・numpy が wrapper に入っている)。

```sh
nix run github:shiroinock/agent-plugins#shot-annotate -- \
  --before before.png --after after.png \
  --label 1:"保存ボタンの色が変わった" --label 2:"ヘッダーの余白が詰まった" \
  --annotate-before --out-dir ~/orca-desk/keep/<リポジトリ>-images/<話題>/
```

出力(`<prefix>` は既定で `--after` のファイル名):

| ファイル | 中身 |
|---|---|
| `<prefix>-annotated.png` | after に枠と番号を付けた画像 |
| `<prefix>-before-annotated.png` | before に同じ枠を付けた画像(`--annotate-before` のとき) |
| `<prefix>-crop-N.png` | N 番の枠のまわりの拡大(`--no-crops` で出さない。`--annotate-before` なら `<prefix>-before-crop-N.png` も) |
| `<prefix>-annotations.md` | PR の本文に貼る断片(標準出力にも出る) |

断片は、画像 1 枚につき 1 行、絶対パス入り:`(画像:after・① 保存ボタンの色が変わった のまわりを拡大 /abs/path/after-crop-1.png)`。この行をそのまま PR の本文と「マージできる状態」の ask に写す。

## 使い分け

- 差分で枠を出す:`--before` と `--after`(同じ大きさ)。しきい値は `--threshold`(既定 24。色の差がこれを超えた画素を変わったとみなす)、小さなノイズは `--min-pixels`(既定 16)で捨て、`--merge-gap`(既定 12px)以内に近い範囲は 1 つにまとまる。説明は `--label N:"説明"`。番号は上から下・左から右の順。
- `--merge-gap` を 0〜1 にすると大きい画像で遅くなる(ふつうは既定のままにする)。出力先に前の回の同じ名前の画像があれば、先に消してから書く。
- 位置を手で渡す:`--box x,y,w,h:"説明"`(何度でも)。部品の位置が取れるアプリ(hunk-review・lievre のギャラリーなど)はこちら。`--box` を渡すと差分の検出はしない。`--before` を足し、`--annotate-before` を付ければ before にも同じ位置に枠が付く。
- 差分が無いときは何も出さず、標準エラー に「差分なし」と出して 0 で終わる。before と after の大きさが違うと終わりのコード 2 で断る(撮り直すか `--box` を使う)。
- PR に貼る画像は、ふつう after・before の 2 枚(`--no-crops --annotate-before`)。拡大の切り抜きは、小さい変化を見せたいときだけ足す。
- 出力は消えない場所(worktree の外)に置く。`--out-dir` を渡さないと `--after` の隣に出る。

## 試験

リポジトリのルートで `nix build`(ビルド中に試験が流れる)か `nix flake check`。手元で回すなら `nix develop` に入って `python -m unittest discover -s plugins/shot-annotate/cli/tests`。
