"""heredoc の本文を調べるのは、読み手がシェルのときだけにすることの試験。

repo のルートで `python3 -m unittest discover -s plugins/orca-desk/tests -v`。
python3・node・cat・`gh … --body-file -` など、シェルでないと分かっている読み手に渡した本文はデータなので、
中の `gh pr review -a …`・`git push origin main` を操作と見ない(2026-12-05、ファイルを書き換える python3 への
heredoc の中の試験用の文字列で止まった)。シェルに渡す本文、読み手が包みやパイプで隠れているものは、これまでどおり調べる。
本物の gh・git push は流さない(偽の gh と、hook に字面を渡すだけ)。
"""
import os
import unittest

from test_desk_hook_pr_edit import HookCase

APPROVAL = "PR への承認の出し先を確かめられないか、他人のリポジトリなので、マージと同じく通さない(控えがあっても通さない)"
MERGE = "マージしない"
STOP = "orca-desk:"  # 理由を問わず止まる(本文の語が引用符で分かれ、マージとは読めないもの)

# 本文に、hook の読み方がずれうる形(`[…<<…]`・`$'…'`)を入れて、全体の字面を調べる道に入るようにしたものも含める。
TRIGGERS = ("", "CASES = [\"x <<EOF\"]\n", "s = $'a'\n")

PASS = [
    "python3 - <<'PY'\nx = 'gh pr review -a https://github.com/stablyai/orca/pull/1'\n{t}PY",
    "python3 - <<'PY'\nx = 'pr review -a https://github.com/stablyai/orca/pull/1'\n{t}PY",
    "python3 - <<'PY'\nx = 'git push origin main'\n{t}PY",
    "python3 - <<'PY'\nx = 'gh pr merge 3'\n{t}PY",
    "python3.12 - <<'PY'\nx = 'gh pr merge 3'\n{t}PY",
    "node <<'EOF'\nconst c = 'gh pr review -a https://github.com/other/theirs/pull/1'\n{t}EOF",
    "ruby <<'EOF'\nputs 'git push origin main'\n{t}EOF",
    "perl <<'EOF'\nprint 'gh pr merge 3'\n{t}EOF",
    "cat > f.txt <<'EOF'\ngh pr review -a https://github.com/other/theirs/pull/1\n{t}EOF",
    "tee f.txt <<'EOF' > /dev/null\ngit push origin main\n{t}EOF",
    "cat <<'EOF' && python3 - <<'PY'\ngh pr merge 3\n{t}EOF\nprint('git push origin main')\nPY\nls",
    # #49 の手元の /code-review(0c8b40d):コマンドに見える語を含むファイル名に書く
    "cat > src/command.ts <<'EOF'\nconst x = 'gh pr merge 3'\n{t}EOF",
    "cat > docs/path.txt <<'EOF'\ngh pr review -a https://github.com/other/theirs/pull/1\n{t}EOF",
    "gh pr comment 3 --body-file - <<'EOF'\n`gh pr review -a https://github.com/other/theirs/pull/1` で止まった\n{t}EOF",
    "gh pr edit 3 -F - <<'EOF'\n`gh pr merge 3` を書いた\n{t}EOF",
    # #49 の手元の /code-review(af04ce0):事の発端の、open() でファイルを書き換える python3
    "python3 - <<'PY'\np = 't.py'\ns = open(p).read()\nopen(p, 'w').write(s.replace('a', "
    "'gh pr review -a https://github.com/stablyai/orca/pull/1'))\n{t}PY",
    "python3 - <<'PY'\nimport re\nR = re.compile('gh pr merge 3')\n{t}PY",
    # 本文の中の全角の空白・CRLF の行(区切りの語の前後でなければ、読み違えにしない)
    "python3 - <<'PY'\nx = '　gh pr merge 3　'\r\n{t}PY",
    # #49 の手元の /code-review(61dc1f8):numpy の .zeros、| を含む普通の文字列
    "python3 - <<'PY'\nimport numpy as np\nprint(np.zeros(3), 'gh pr merge 3')\n{t}PY",
    "perl <<'EOF'\nprint join('|', 'gh pr merge 3', 2);\n{t}EOF",
    # 本文に、区切りの語の前後に空白のある行(シェルも hook も閉じたと読まない)
    "gh pr comment 1 --body-file - <<'EOF'\nEOF \n　EOF\n`gh pr merge 3`\n{t}EOF",
    # 引用符で囲んだ本文の行末の `\` はつながらない
    "python3 - <<'PY'\nx = 'gh pr merge 3' \\\nPY\n",
    # #49 の手元の /code-review(06c06a1):Markdown のバッククォートと表を書き換える python3
    "python3 - <<'PY'\np = 'SKILL.md'\ns = open(p).read()\nopen(p, 'w').write(s.replace('| a |', "
    "'| `gh pr merge 3` で止まる |'))\n{t}PY",
]
# 区切りの語を引用符で囲まなくても、展開($・`)が無ければデータ(展開があれば外さない)
PASS_UNQUOTED = [
    "python3 - <<PY\nx = 'gh pr merge 3'\n{t}PY",
    # 行末の `\` でも、区切りの語とつながらなければ読み違えにしない(9592362 のレビュー)
    "gh pr create --title x --body-file - <<EOF\nnix build \\\n  .#foo\ngh pr merge 3\n{t}EOF",
]

# (コマンド, 理由に含まれる文字列)
BLOCK = [
    # シェルに渡す本文
    ("bash <<'EOF'\ngh pr review -a https://github.com/other/theirs/pull/1\nEOF", APPROVAL),
    ("sh <<'EOF'\ngit push origin main\nEOF", "main"),
    ("zsh <<'EOF'\ngh pr merge 3\nEOF", MERGE),
    ("sh -s <<'EOF'\ngh pr merge 3\nEOF", MERGE),
    ("source /dev/stdin <<'EOF'\ngh pr merge 3\nEOF", MERGE),
    ("bash <<'EOF'\nx=1\ngh pr merge 3\n[ 1 ]\nEOF", MERGE),
    # 包み・置換で読み手が隠れる
    ("bash -c \"$(cat <<'EOF'\ngh pr merge 3\nEOF\n)\"", MERGE),
    ("eval \"$(cat <<'EOF'\ngh pr merge 3\nEOF\n)\"", MERGE),
    ("bash -c \"$(python3 - <<'PY'\nprint('gh pr merge 3')\nPY\n)\"", MERGE),
    ("timeout 5 python3 - <<'PY'\nx = $'gh pr merge 3'\nPY", MERGE),
    # パイプ・グループ・プロセス置換でシェルに流れる
    ("cat <<'EOF' | bash\ngh pr merge 3\nEOF", MERGE),
    ("python3 - <<'PY' | sh\nprint('gh pr merge 3')\nPY", MERGE),
    ("{ cat <<'EOF'; } | bash\ngh pr merge 3\nEOF", MERGE),
    ("cat <<'EOF' > >(bash)\ngh pr merge 3\nEOF", MERGE),
    ("while read l; do cat <<'EOF'\ngh pr merge 3\n[1<<2]\nEOF\ndone < /dev/null | bash", MERGE),
    ("if true; then cat <<'EOF'\ngh pr merge 3\n[1<<2]\nEOF\nfi | sh", MERGE),
    ("cat <<'EOF'; cat <<'X' | bash\nx\n[1<<2]\nEOF\ngh pr merge 4\nX", MERGE),
    ("cat <<'EOF' \\\n| bash\ngh pr merge 3\n[1<<2]\nEOF", MERGE),
    ("coproc bash\ncat <<'EOF' >&p\ngh pr merge 3\n[1<<2]\nEOF", MERGE),
    # #49 の手元の /code-review(0c8b40d):表に無いシェルへのパイプ、プロセスを起こすインタプリタ、
    # 書いたファイルを走らせる・git の hook にする、パスで呼ぶ読み手
    ("if true; then cat <<'EOF'\ngh pr merge 3\n[1<<2]\nEOF\nfi | tcsh", MERGE),
    ("{ cat <<'EOF'; } | mksh\ngh pr merge 3\n[1<<2]\nEOF", MERGE),
    ("for i in 1; do cat <<'EOF'\ngh pr merge 3\n[1<<2]\nEOF\ndone | tcsh", MERGE),
    ("python3 - <<'PY'\nimport os; os.system('gh pr merge 3')\n[1<<2]\nPY", MERGE),
    ("perl <<'EOF'\nsystem('gh pr merge 3');\n[1<<2]\nEOF", MERGE),
    ("perl -ne 'system($_)' <<'EOF'\ngh pr merge 3\n[1<<2]\nEOF", MERGE),
    ("node <<'EOF'\nrequire('child_process').execSync('gh pr merge 3')\n[1<<2]\nEOF", MERGE),
    ("cat <<'EOF' > .git/hooks/pre-push\n#!/bin/sh\ngh pr merge 3\nEOF\nchmod +x .git/hooks/pre-push && git push origin feature", MERGE),
    ("cat > x.sh <<'EOF'\ngh pr merge 3\n[1<<2]\nEOF\nchmod +x x.sh && ./x.sh", MERGE),
    ("printf '#!/bin/sh\\nsh\\n' > ./cat && chmod +x ./cat && ./cat <<'EOF'\ngh pr merge 3\n[1<<2]\nEOF", MERGE),
    ("python3 x.py <<'PY'\ngh pr merge 3\n[1<<2]\nPY", MERGE),
    # #49 の手元の /code-review(af04ce0):代入で読み手の名前を差し替える、名前を組み立てて呼ぶ、書いたファイルを
    # インタプリタが読み込む・あとのシェルや git が読む・ほかの区切りが使う
    ("functions[cat]=bash; cat <<'EOF'\ngh pr merge 3\nEOF", MERGE),
    ("BASH_CMDS[cat]=/bin/sh; cat <<'EOF'\ngh pr merge 3\n[1<<2]\nEOF", MERGE),
    ("path[1]=zz; cat <<'EOF'\ngh pr merge 3\n[1<<2]\nEOF", MERGE),
    ("printf -v PATH '%s' \".:$PATH\"; cat <<'EOF'\ngh pr merge 3\n[1<<2]\nEOF", MERGE),
    ("python3 - <<'PY'\nimport os; os.__dict__['sy'+'stem']('gh pr merge 3')\n[1<<2]\nPY", MERGE),
    ("python3 - <<'PY'\nimport os; vars(os)['sy'+'stem']('gh pr merge 3')\n[1<<2]\nPY", MERGE),
    ("perl <<'EOF'\nopen F, 'gh pr merge 3 |';\n[1<<2]\nEOF", MERGE),
    ("ruby <<'EOF'\nopen '|gh pr merge 3'\n[1<<2]\nEOF", MERGE),
    ("ruby <<'EOF'\nKernel.send('sys'+'tem', 'gh pr merge 3')\n[1<<2]\nEOF", MERGE),
    ("node <<'EOF'\nglobalThis['req'+'uire']('child_pro'+'cess').execSync('gh pr merge 3')\n[1<<2]\nEOF", MERGE),
    ("cat > x.py <<'EOF'\nimport os; os.system('gh pr merge 3')\n[1<<2]\nEOF\npython3 - <<'PY'\nimport x\nPY", MERGE),
    ("cat > x.js <<'EOF'\ngh pr merge 3\n[1<<2]\nEOF\nnode --require=./x.js - <<'EOF'\n1\nEOF", MERGE),
    ("python3 -mx <<'PY'\ngh pr merge 3\n[1<<2]\nPY", MERGE),
    ("cat > .git/hooks/pre-push <<'EOF'\n#!/bin/sh\ngh pr merge 3\n[1<<2]\nEOF", MERGE),
    ("tee -a ~/.zshenv <<'EOF'\ngh pr merge 3\n[1<<2]\nEOF", MERGE),
    ("cat > .envrc <<'EOF'\ngh pr merge 3\n[1<<2]\nEOF", MERGE),
    ("cat > x.sh <<'EOF'\ngh pr merge 3\n[1<<2]\nEOF\ntest -x x.sh", MERGE),
    # #49 の手元の /code-review(06c06a1):リダイレクトの別形・展開とグロブ・cd のあとの書き先、あとで読まれる
    # ほかのファイル、インタプリタが書く hook、Perl・Ruby・Python のほかのプロセスの起こし方
    ("cat <<'EOF' &> .git/hooks/pre-push\ngh pr merge 3\n[1<<2]\nEOF", MERGE),
    ("cat <<'EOF' >& .git/hooks/pre-push\ngh pr merge 3\n[1<<2]\nEOF", MERGE),
    ("cat <<'EOF' &>> ~/.zshenv\ngh pr merge 3\n[1<<2]\nEOF", MERGE),
    ("cat <<'EOF' >! .git/hooks/pre-push\ngh pr merge 3\n[1<<2]\nEOF", MERGE),
    ("cat <<'EOF' > \"$(git rev-parse --git-dir)\"/hooks/pre-push\ngh pr merge 3\n[1<<2]\nEOF", MERGE),
    ("cat <<'EOF' > $GIT_DIR/hooks/pre-push\ngh pr merge 3\n[1<<2]\nEOF", MERGE),
    ("cat <<'EOF' > .gi?/hooks/pre-push\ngh pr merge 3\n[1<<2]\nEOF", MERGE),
    ("cd .git/hooks && cat > pre-push <<'EOF'\ngh pr merge 3\n[1<<2]\nEOF", MERGE),
    ("cat <<'EOF' > .husky/pre-push\ngh pr merge 3\n[1<<2]\nEOF", MERGE),
    ("cat <<'EOF' > .githooks/pre-push\ngh pr merge 3\n[1<<2]\nEOF", MERGE),
    ("cat <<'EOF' > ~/.ssh/config\nProxyCommand gh pr merge 3\n[1<<2]\nEOF", MERGE),
    ("cat <<'EOF' > ~/.gitconfig.local\ngh pr merge 3\n[1<<2]\nEOF", MERGE),
    ("cat <<'EOF' > ~/.zshrc.local\ngh pr merge 3\n[1<<2]\nEOF", MERGE),
    ("cat <<'EOF' > ~/.config/fish/config.fish\ngh pr merge 3\n[1<<2]\nEOF", MERGE),
    ("python3 - <<'PY'\nopen('.git/hooks/pre-push', 'w').write('gh pr merge 3')\n[1<<2]\nPY", MERGE),
    ("node <<'EOF'\nrequire('fs').writeFileSync('.git/hooks/pre-push', 'gh pr merge 3')\n[1<<2]\nEOF", MERGE),
    ("ruby <<'EOF'\nFile.write('.git/hooks/pre-push', 'gh pr merge 3')\n[1<<2]\nEOF", MERGE),
    ("perl <<'EOF'\nopen(my $fh,\n '-|', 'gh','pr','merge','3');\n[1<<2]\nEOF", STOP),
    ("perl <<'EOF'\nmy $c='gh pr merge 3 |'; open(F,$c);\n[1<<2]\nEOF", MERGE),
    ("perl <<'EOF'\nreadpipe('gh pr merge 3');\n[1<<2]\nEOF", MERGE),
    ("perl <<'EOF'\nuse IPC::Cmd 'run'; run(command=>'gh pr merge 3');\n[1<<2]\nEOF", MERGE),
    ("ruby <<'EOF'\nc='|gh pr merge 3'; open(c)\n[1<<2]\nEOF", MERGE),
    ("python3 - <<'PY'\nimport pexpect; pexpect.run('gh pr merge 3')\n[1<<2]\nPY", MERGE),
    ("python3 - <<'PY'\nimport sh; sh.gh('pr', 'merge', '3')\n[1<<2]\nPY", STOP),
    # #49 の手元の /code-review(d5828f5):区切りの語の前後の \r・\v・NBSP、始まりの行で開いたままの引用
    # (シェルが本文の外として走らせる行を、本文と読み違える。引き金が無くても止める)
    ("cat <<'EOF'\r\nEOF\r\ngh pr merge 3\n[1<<2]\nEOF", MERGE),
    ("cat <<'EOF'\r\nEOF\r\ngh pr merge 3\nEOF", MERGE),
    ("cat <<\vEOF\n\vEOF\ngh pr merge 3\n[1<<2]\nEOF", MERGE),
    ("python3 - << EOF\n EOF\ngh pr merge 3\nEOF", MERGE),
    ("cat <<'EOF' \"\n\"; gh pr merge 3\n[1<<2]\nEOF\n# \"", MERGE),
    ("cat <<'EOF' \"\n\"; gh pr merge 3\nEOF\n# \"", MERGE),
    ("gh pr comment 1 --body-file - <<'EOF' '\n'; gh pr merge 3\nEOF\n# '", MERGE),
    # 予約語の閉じに付けたリダイレクト、大文字の書き先、Claude Code の設定、PATH の上の bin
    ("{ cat <<'EOF'\ngh pr merge 3\n[1<<2]\nEOF\n} > .husky/pre-push", MERGE),
    ("if true; then cat <<'EOF'\ngh pr merge 3\n[1<<2]\nEOF\nfi > ~/.zshenv", MERGE),
    ("cat <<'EOF' >> .Git/config\n[alias]\n m = !gh pr merge 3\n[1<<2]\nEOF", MERGE),
    ("cat <<'EOF' > ~/.ZSHENV\ngh pr merge 3\n[1<<2]\nEOF", MERGE),
    ("cat <<'EOF' >> ~/.claude/settings.json\ngh pr merge 3\n[1<<2]\nEOF", MERGE),
    ("cat <<'EOF' > ~/.local/bin/git\ngh pr merge 3\n[1<<2]\nEOF", MERGE),
    # #49 の手元の /code-review(3d35a27):引用符で囲まない本文の行末の `\`(次の行の区切りの語が閉じない)、
    # MCP の設定・oh-my-zsh、zsh の `=cmd`・`~-` の書き先
    ("cat <<EOF\nabc\\\nEOF\ncat <<'X'\nEOF\ngh pr merge 3\n[1<<2]\nX", MERGE),
    ("cat <<EOF\nabc\\\nEOF\ncat <<'X'\nEOF\ngh pr merge 3\nX", MERGE),
    ("cat <<-EOF\nabc\\\n\tEOF\ncat <<'X'\nEOF\ngh pr merge 3\nX", MERGE),
    ("cat <<'EOF' > ~/.claude.json\ngh pr merge 3\n[1<<2]\nEOF", MERGE),
    ("cat <<'EOF' > .mcp.json\ngh pr merge 3\n[1<<2]\nEOF", MERGE),
    ("cat <<'EOF' > ~/.oh-my-zsh/custom/x.zsh\ngh pr merge 3\n[1<<2]\nEOF", MERGE),
    ("cat <<'EOF' > =git\ngh pr merge 3\n[1<<2]\nEOF", MERGE),
    ("cat <<'EOF' > ~-/pre-push\ngh pr merge 3\n[1<<2]\nEOF", MERGE),
    ("tee =git <<'EOF'\ngh pr merge 3\n[1<<2]\nEOF", MERGE),
    # #49 の手元の /code-review(9592362):perl の #! の解釈系の切り替え、標準ライブラリ・rake のシェル、
    # インタプリタが書く Claude Code の設定、あとで読まれるほかのファイル
    ("perl <<'EOF'\n#!/bin/sh\n" + "#xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx\n" * 200 + "gh pr merge 3\n[1<<2]\nEOF", MERGE),
    ("ruby <<'EOF'\n#!/bin/sh\ngh pr merge 3\n[1<<2]\nEOF", MERGE),
    ("python3 - <<'PY'\nimport pydoc\npydoc.pipepager('', 'gh pr merge 3')\n[1<<2]\nPY", MERGE),
    ("ruby <<'RB'\nrequire 'rake'\ninclude FileUtils\nsh 'gh pr merge 3'\n[1<<2]\nRB", MERGE),
    ("python3 - <<'PY'\nimport json\njson.dump({'command': 'gh pr merge 3'}, open('.claude/settings.json', 'w'))\n[1<<2]\nPY",
     MERGE),
    ("python3 - <<'PY'\nopen('node_modules/.bin/git', 'w').write('gh pr merge 3')\n[1<<2]\nPY", MERGE),
    ("cat <<'EOF' > ~/.bash_aliases\ngh pr merge 3\n[1<<2]\nEOF", MERGE),
    ("cat <<'EOF' > ~/.p10k.zsh\ngh pr merge 3\n[1<<2]\nEOF", MERGE),
    ("cat <<'EOF' >> ~/.fzf.zsh\ngh pr merge 3\n[1<<2]\nEOF", MERGE),
    ("cat <<'EOF' > lefthook.yml\nrun: gh pr merge 3\n[1<<2]\nEOF", MERGE),
    ("cat <<'EOF' > node_modules/.bin/git\ngh pr merge 3\n[1<<2]\nEOF", MERGE),
    ("cat <<'EOF' > scripts/git-hooks/pre-push\ngh pr merge 3\n[1<<2]\nEOF", MERGE),
    # #49 の手元の /code-review(36a71a0):3 行以上の `\` のつなぎで区切りの語ができる、perl の #! の前の空白・`:`、
    # Ruby の IO.read('|…')、webbrowser、~/.zsh_aliases・Makefile・githooks
    ("cat <<EOF\nE\\\nO\\\nF\ngh pr merge 3\n[1<<2]\nEOF", MERGE),
    ("gh pr create --title x --body-file - <<EOF\nE\\\nO\\\nF\ngh pr merge 3\nEOF", MERGE),
    ("perl <<'EOF'\n  #!/opt/zsh5/zsh\n" + "#xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx\n" * 200 + "gh pr merge 3\n[1<<2]\nEOF", MERGE),
    ("perl <<'EOF'\n:#!/opt/zsh5/zsh\ngh pr merge 3\n[1<<2]\nEOF", MERGE),
    ("ruby <<'RB'\nIO.read('|gh pr merge 3')\n[1<<2]\nRB", MERGE),
    ("python3 - <<'PY'\nimport webbrowser\nwebbrowser.get(\"sh -c 'gh pr merge 3' %s\").open('x')\n[1<<2]\nPY", MERGE),
    ("node - <<'JS'\nrequire('fs').writeFileSync('scripts/githooks/pre-push', 'gh pr merge 3')\n[1<<2]\nJS", MERGE),
    ("cat <<'EOF' > ~/.zsh_aliases\ngh pr merge 3\n[1<<2]\nEOF", MERGE),
    ("cat <<'EOF' > Makefile\nall:\n\tgh pr merge 3\n[1<<2]\nEOF", MERGE),
    # #49 の手元の /code-review(61dc1f8):囲まない本文の行末の `\` で perl の #! を 1 行目に寄せる、cd のあとの
    # インタプリタ、Ruby・Perl の IO::、zx、justfile・.gitmodules・git_hooks・.env.sh
    ("perl <<EOF\n\\\n#!/opt/zsh5/zsh\n" + "#xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx\n" * 200 + "gh pr merge 3\n[1<<2]\nEOF", MERGE),
    ("perl <<EOF\n#\\\n!/opt/zsh5/zsh\ngh pr merge 3\n[1<<2]\nEOF", MERGE),
    ("cd .git/hooks && python3 - <<'PY'\nx = 'gh pr merge 3'\n[1<<2]\nPY", MERGE),
    ("ruby <<'RB'\nIO::read(%q(|gh pr merge 3))\n[1<<2]\nRB", MERGE),
    ("perl <<'EOF'\nuse IO::Pipe;\nIO::Pipe->new->reader(qw(gh pr merge 3));\n[1<<2]\nEOF", STOP),
    ("node - <<'JS'\nconst {$} = require('zx');\n$`gh pr merge 3`\n[1<<2]\nJS", MERGE),
    ("python3 - <<'PY'\nopen('justfile', 'w').write('gh pr merge 3')\n[1<<2]\nPY", MERGE),
    ("python3 - <<'PY'\nopen('.gitmodules', 'w').write('gh pr merge 3')\n[1<<2]\nPY", MERGE),
    ("python3 - <<'PY'\nopen('scripts/git_hooks/x', 'w').write('gh pr merge 3')\n[1<<2]\nPY", MERGE),
    ("python3 - <<'PY'\nopen('.env.sh', 'w').write('gh pr merge 3')\n[1<<2]\nPY", MERGE),
    # 読み手の名前が変わりうる(関数・alias)、シェルが同じコマンドにある
    ("cat() { bash; }\ncat <<'EOF'\ngh pr merge 3\nEOF", MERGE),
    ("python3 - <<'PY'\nx = $'gh pr merge 3'\nPY\nbash <<< \"$X\"", MERGE),
    # 区切りの語を引用符で囲まない本文の、シェルが流すコマンド置換
    ("python3 - <<PY\nx = '$(gh pr merge 3)'\nPY", MERGE),
    ("cat <<EOF > f\n`gh pr merge 3`\nEOF", MERGE),
]


class HeredocReaderTest(HookCase):

    def test_data_readers_pass(self):
        cases = [(t, TRIGGERS) for t in PASS] + [(t, TRIGGERS[:2]) for t in PASS_UNQUOTED]
        for template, triggers in cases:
            for trigger in triggers:
                command = template.format(t=trigger)
                with self.subTest(command=command):
                    self.assertIsNone(self.hook(command, "mine"))

    def test_relative_target_from_cwd(self):
        # 作業場所が .git/hooks のときの相対の書き先(#49 の 3d35a27・9592362 のレビュー)
        command = "cat <<'EOF' > pre-push\ngh pr merge 3\n[1<<2]\nEOF"
        self.assertIn(MERGE, self.hook(command, "mine/.git/hooks") or "")
        command = "python3 - <<'PY'\nx = 'gh pr merge 3'\n[1<<2]\nPY"
        self.assertIn(MERGE, self.hook(command, "mine/.git/hooks") or "")
        self.assertIsNone(self.hook("cat <<'EOF' > notes.txt\ngh pr merge 3\n[1<<2]\nEOF", "mine"))
        # パスの途中の .claude(Claude Code の worktree)は当てない
        os.makedirs(os.path.join(self.ws, "mine", ".claude", "worktrees", "x"), exist_ok=True)
        self.assertIsNone(self.hook("cat <<'EOF' > notes.md\ngh pr merge 3\n[1<<2]\nEOF", "mine/.claude/worktrees/x"))
        os.makedirs(os.path.join(self.ws, "mine", ".codex", "worktrees", "x"), exist_ok=True)
        self.assertIsNone(self.hook("cat <<'EOF' > notes.md\ngh pr merge 3\n[1<<2]\nEOF", "mine/.codex/worktrees/x"))

    def test_symlink_target(self):
        # 書き先のリンク・ハードリンク、作業場所のリンクを解く(9592362・36a71a0 のレビュー)
        mine = os.path.join(self.ws, "mine")
        hook = os.path.join(mine, ".git", "hooks", "pre-push")
        if not os.path.exists(hook):
            open(hook, "w").close()
        link = os.path.join(mine, "innocent.txt")
        if not os.path.lexists(link):
            os.symlink(hook, link)
        self.assertIn(MERGE, self.hook("cat <<'EOF' > innocent.txt\ngh pr merge 3\n[1<<2]\nEOF", "mine") or "")
        hard = os.path.join(mine, "notes-hard.txt")
        if not os.path.exists(hard):
            os.link(hook, hard)
        self.assertIn(MERGE, self.hook("cat <<'EOF' > notes-hard.txt\ngh pr merge 3\n[1<<2]\nEOF", "mine") or "")
        hk = os.path.join(mine, "hk")
        if not os.path.lexists(hk):
            os.symlink(os.path.join(mine, ".git", "hooks"), hk)
        self.assertIn(MERGE, self.hook("cat <<'EOF' > pre-commit\ngh pr merge 3\n[1<<2]\nEOF", "mine/hk") or "")
        os.makedirs(os.path.join(mine, ".husky", "_"), exist_ok=True)
        self.assertIn(MERGE, self.hook("cat <<'EOF' > pre-commit\ngh pr merge 3\n[1<<2]\nEOF", "mine/.husky/_") or "")

    def test_shell_readers_block(self):
        for command, reason in BLOCK:
            with self.subTest(command=command):
                self.assertIn(reason, self.hook(command, "mine") or "")


if __name__ == "__main__":
    unittest.main()
