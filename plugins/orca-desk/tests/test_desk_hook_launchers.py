"""desk-hook.py の、包み(nix run・nix shell・nix develop・nix-shell・npx など)越しの git・gh の判定の試験。

repo のルートで `python3 -m unittest discover -s plugins/orca-desk/tests -v`。
包みは前置きとして外し、中で流れるコマンドを、じかに流したときと同じ判定にかける。中身を確かめられない
包み(ref から実行ファイルが決まらない、`--` が無いなど)で git・gh が出てくれば上げる。文字列で渡す形
(nix-shell --run、npx -c など)は、bash -c と同じ扱い(gh・git push があれば上げる)。
"""
import os
import unittest

from test_desk_hook_pr_edit import HookCase

# 通すもの:読むだけの gh、前もって OK の push・pr create・pr edit、git・gh でないもの。
PASS = [
    "nix run nixpkgs#gh -- pr view 3",
    "nix run github:NixOS/nixpkgs/nixpkgs-unstable#gh -- issue list",
    "nix run nixpkgs#gitAndTools.gh pr checks 3",
    "nix --extra-experimental-features 'nix-command flakes' run nixpkgs#gh -- pr view 3",
    "nix run nixpkgs#gh -- pr create --title x --body y",
    "nix run nixpkgs#gh -- pr edit 3 --title x",
    "nix run nixpkgs#git -- push origin feature",
    "nix run nixpkgs#gitFull -- log --oneline",
    "nix run nixpkgs#hello",
    "nix run . -- build",
    "nix build nixpkgs#gh",
    "nix shell nixpkgs#gh -c gh pr view 3",
    "nix shell nixpkgs#gh nixpkgs#jq --command gh pr list",
    "nix shell nixpkgs#git -c git push origin feature",
    "nix develop -c gh pr create --title x --body y",
    "nix develop .#ci --command make test",
    "nix-shell -p gh --run 'make test'",
    "nix-shell -p gh --command 'gh pr view 3'",
    "npx gh pr view 3",
    "npx -p @scope/pkg gh pr view 3",
    "npm exec -- gh pr list",
    "pnpm dlx gh pr view 3",
    "pnpm exec git push origin feature",
    "yarn dlx gh pr view 3",
    "bunx gh pr view 3",
    "bun x gh pr view 3",
    "uvx gh@1.0 pr view 3",
    "uv run --with requests gh pr view 3",
    "pipx run --spec foo gh pr view 3",
    "op run --env-file=app.env.tpl -- gh pr view 3",
    "op run --env-file app.env.tpl -- git push origin feature",
    "pnpm --silent exec gh pr view 3",
    "nix run nixpkgs#gh.out -- pr view 3",
    ", gh pr view 3",
    "uv tool --quiet run gh pr view 3",
    "npx --yes gh pr view 3",
    "op run --account my --env-file=app.env.tpl -- gh pr view 3",
    "poetry run gh pr view 3",
    "bundle exec git push origin feature",
    "nix run nixpkgs#gh --impure -- pr view 3",
    "nix --system x86_64-linux run nixpkgs#gh -- pr view 3",
    "nix --offline run nixpkgs#gh -- pr view 3",
    "nix --log-lines 5 run nixpkgs#hello",
    "mise x gh@2 -- gh pr view 3",
    "direnv exec . gh pr view 3",
    "npx prettier --check .",
]

# 断って上げるもの、または断るもの(マージ)。2つ目は理由の文に入るはずの言葉。
REFUSE = [
    # 外向きの gh・git を、包み越しに流す
    ("nix run github:NixOS/nixpkgs/nixpkgs-unstable#gh -- repo sync me/mine --force", "gh repo sync"),
    ("nix run nixpkgs#gh -- repo sync me/mine", "gh repo sync"),
    ("nix run nixpkgs#gh -- pr edit 3 --add-label マージ予約", "マージ予約"),
    ("nix run nixpkgs#gh -- pr create -R other/theirs --title x --body y", "自分のリポジトリ"),
    ("nix run nixpkgs#gh -- pr merge 3", "マージしない"),
    ("nix run nixpkgs#gh -- api -X PUT repos/me/mine/pulls/3/merge", "マージしない"),
    ("nix run nixpkgs#git -- push --force origin feature", "force"),
    ("nix run nixpkgs#git -- push origin main", "既定ブランチ"),
    ("nix run nixpkgs#gitMinimal -- push origin main", "既定ブランチ"),
    ("nix --extra-experimental-features 'nix-command flakes' run nixpkgs#gh -- repo sync me/mine", "gh repo sync"),
    ("nix shell nixpkgs#gh -c gh repo sync me/mine --force", "gh repo sync"),
    ("nix shell nixpkgs#git --command git push --force origin main", "force"),
    ("nix develop -c gh pr merge 3", "マージしない"),
    ("nix develop .#ci --command gh repo sync", "gh repo sync"),
    ("npx gh repo sync me/mine", "gh repo sync"),
    ("npm exec -- gh repo sync me/mine", "gh repo sync"),
    ("pnpm dlx gh repo sync me/mine", "gh repo sync"),
    ("pnpm exec git push --force", "force"),
    ("yarn dlx gh repo sync me/mine", "gh repo sync"),
    ("bunx gh repo sync me/mine", "gh repo sync"),
    ("bun x gh repo sync me/mine", "gh repo sync"),
    ("uvx --from foo gh repo sync me/mine", "gh repo sync"),
    ("uv run gh repo sync me/mine", "gh repo sync"),
    ("pipx run --spec foo gh repo sync me/mine", "gh repo sync"),
    ("op run --env-file=app.env.tpl -- gh repo sync me/mine", "gh repo sync"),
    ("mise x gh@2 -- gh repo sync me/mine", "gh repo sync"),
    ("direnv exec . gh repo sync me/mine", "gh repo sync"),
    ("timeout 60 nix run nixpkgs#gh -- repo sync me/mine", "gh repo sync"),
    ("cd /tmp && nix run nixpkgs#gh -- repo sync me/mine", "gh repo sync"),
    ("echo $(nix run nixpkgs#gh -- repo sync me/mine)", "gh repo sync"),
    # 文字列で渡す形は、bash -c と同じく上げる
    ("nix run nixpkgs#gh.out -- repo sync me/mine", "gh repo sync"),
    ("nix run nixpkgs#gh^bin -- pr merge 3", "マージしない"),
    (", gh repo sync me/mine", "gh repo sync"),
    # 作業場所を変えるオプション(どのリポジトリで流れるかを追えない)
    ("uv run --directory ../forked gh pr edit 3 --title x", "包み"),
    ("uv --directory ../forked run gh pr edit 3 --title x", "包み"),
    ("pnpm --filter docs exec gh repo sync me/mine", "包み"),
    ("pnpm -C ../forked exec gh pr edit 3 --title x", "包み"),
    ("npm --prefix ../forked exec -- gh pr edit 3 --title x", "包み"),
    ("direnv exec ../forked gh pr edit 3 --title x", "包み"),
    ("mise x -C ../forked -- gh pr edit 3 --title x", "包み"),
    # #40 の許可表で API_TOKEN は上げ、GH_TOKEN のテンプレートはこれまでどおり通す。
    ("op run --env-file=custom.env -- gh pr view 3", "API_TOKEN"),
    ("op run --env-file custom.env -- git push origin feature", "API_TOKEN"),
    ("op run --account my --env-file=custom.env -- gh pr view 3", "API_TOKEN"),
    # 環境変数のファイルで出し先を変える・ファイルを読めない
    ("op run --env-file=risky.env -- gh pr edit 3 --title x", "GH_REPO"),
    ("op run --env-file=missing.env -- gh pr view 3", "名前や設定ファイルを読めない"),
    ("uv run --env-file risky.env gh pr view 3", "GH_REPO"),
    # ref が git・gh を指しているかもしれない
    ("nix run ./tools/gh#default -- pr merge 3", "マージしない"),
    # 表に無いオプション(値か流すコマンドかを決められない)・3語の包みの間のオプション
    ("npx --node-options x gh pr merge 3", "マージしない"),
    ("npx --loglevel silent gh pr merge 3", "マージしない"),
    ("uv tool --quiet run gh pr merge 3", "マージしない"),
    # nix run の ref のあとの nix のオプション
    ("nix run nixpkgs#gh --override-input a b -- pr merge 3", "マージしない"),
    ("nix run github:CLI/cli -- pr merge 3", "マージしない"),
    # シェルに渡した文字列の中のマージは、上げずに断る
    ("bash -c '$(gh pr merge 3)'", "マージしない"),
    ("nix develop -c bash -c 'gh pr merge 3'", "マージしない"),
    # 見えない場所から環境変数を読む
    ("op run --environment abc -- gh pr view 3", "名前や設定ファイルを読めない"),
    ("op run --account my --env-file=risky.env -- gh pr view 3", "GH_REPO"),
    ("op run --account my --environment abc -- gh pr view 3", "名前や設定ファイルを読めない"),
    ("dotenvx run -- gh pr view 3", "名前や設定ファイルを読めない"),
    ("cd sub && op run --env-file=app.env.tpl -- gh pr view 3", "名前や設定ファイルを読めない"),
    # 足した包み
    ("poetry run gh repo sync me/mine", "gh repo sync"),
    ("pdm run gh pr merge 3", "マージしない"),
    ("bundle exec git push origin main", "既定ブランチ"),
    ("devbox run gh repo sync me/mine", "gh repo sync"),
    # #27 のレビュー:表に無い nix のオプション、git・gh を指す属性名、位置引数のあとの -C
    ("nix --system x86_64-linux run nixpkgs#gh -- pr merge 3", "マージしない"),
    ("nix --extra-substituters https://c.example run nixpkgs#gh -- pr merge 3", "マージしない"),
    ("nix --some-new-option v run nixpkgs#gh -- pr merge 3", "マージしない"),
    ("nix run --some-new-option v nixpkgs#gh -- pr merge 3", "マージしない"),
    ("nix run --log-lines 5 nixpkgs#gitFull -- push --force origin main", "force"),
    ("nix run --some-new-option 5 nixpkgs#gitFull -- push --force origin main", "包み"),
    ("nix run --expr x gitMinimal -- push --force origin main", "包み"),
    ("nix run --expr x github-cli -- pr merge 3", "マージしない"),
    ("mise x gh@2 -C ../forked -- gh pr edit 3 --title x", "包み"),
    ("mise exec gh@2 --cd=../forked -- gh pr edit 3 --title x", "包み"),
    ("nix-shell -p gh --run 'gh repo sync me/mine'", "gh repo sync"),
    ("nix develop --command bash -c 'gh repo sync me/mine'", "gh repo sync"),
    ("nix run nixpkgs#bash -- -c 'gh repo sync me/mine'", "gh repo sync"),
    ("npx -c 'gh repo sync me/mine'", "gh repo sync"),
    ("pnpm dlx -c 'gh repo sync me/mine'", "gh repo sync"),
    ("mise x -c 'gh repo sync me/mine'", "gh repo sync"),
    # 中身を確かめられない包みで、git・gh が出てくる
    ("nix run github:cli/cli -- repo sync me/mine", "包み"),
    ("nix run --expr 'import <nixpkgs> {}' gh -- repo sync me/mine", "包み"),
    ("nix run nixpkgs#$PKG -- repo sync me/mine --repo x/gh", "包み"),
    ("mise x gh@2 gh repo sync me/mine", "包み"),
    # 標準入力のコマンドを流す(--command の無い nix shell・nix develop・nix-shell)
    ("echo 'gh repo sync me/mine' | nix shell nixpkgs#gh", "gh repo sync"),
    ("echo 'git push origin main' | nix develop", "既定ブランチ"),
    # 包みと出し先を変える環境変数
    ("GH_REPO=other/theirs nix run nixpkgs#gh -- pr view 3", "GH_REPO"),
    ("nix develop -u GH_REPO -c gh pr view 3", "GH_REPO"),
    ("export GH_REPO=x; npx gh pr view 3", "GH_REPO"),
]


class LauncherTest(HookCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        mine = os.path.join(cls.ws, "mine")
        with open(os.path.join(mine, "app.env.tpl"), "w") as f:
            f.write("GH_TOKEN=op://AI-Claude/item/token\n# GH_REPO はここでは触らない\n")
        with open(os.path.join(mine, "custom.env"), "w") as f:
            f.write("API_TOKEN=op://AI-Claude/item/token\n")
        with open(os.path.join(mine, "risky.env"), "w") as f:
            f.write("export GH_REPO=other/theirs\n")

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


if __name__ == "__main__":
    unittest.main()
