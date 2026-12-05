#!/usr/bin/env python3
"""orca-desk の hook。役が決まらないセッションでは何もしない。

役の決め方(先に当たったもの):
  1. 環境変数 ORCA_DESK_ROLE
  2. desk.json で窓口に指名されたセッション(`: orca-desk claim-concierge …` を流したセッション)なら concierge
  3. 状態ディレクトリの roles.json({"<パス>": "<役>"})で、cwd とぴったり同じパス(束ね役の作業場所。
     前方一致にしないのは、その下のリポジトリまで同じ役にしないため。窓口はここでは決めない)
  4. config.json の taskRoots のどれかの下なら task
タスクのセッションの Bash では、取り返しのつかない外向きの操作(既定ブランチへの push・force push・削除、マージと
マージ予約のラベル、他人のリポジトリ・フォークから upstream への push・PR、中身を確かめられない包み)だけを止める。
それ以外の gh(読むだけのもの、issue・コメント・ラベルなどの書き込み)は止めず、settings.json と auto mode に任せる。
タスクのセッションで gh pr create が通ったら、出力の PR の URL から番号を取り、その worktree のカードを
in-review にして PR を付ける(orca は ORCA_CLI_COMMAND・ORCA_CLI_BIN_DIR・PATH の順で探す。失敗しても黙って終える)。
窓口の指名を控えたら、そのチャットのタブを「窓口」に変え、前の窓口のタブを控えた名前に戻す(Orca の外や、
orca が失敗したときは黙って何もしない。指名は止めない)。
SessionStart では、bin/merged-cards を <状態ディレクトリ>/bin/ に写す(マージの知らせの自動処理が、プラグインの
版で変わらないパスから呼べるように。config.json が無い・中身が同じなら何もしない)。
窓口と束ね役の UserPromptSubmit では、インストール済みの orca-desk(installed_plugins.json)がこの hook の版より
新しければ、役ごとの動き方を添えた一文を、同じセッション・同じ版の組につき1回だけ足す(読めなければ黙る)。
状態ディレクトリは $ORCA_DESK_STATE、無ければ $XDG_STATE_HOME/orca-desk(既定は ~/.local/state/orca-desk)。
"""
import csv
import fcntl
import functools
import time
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.environ.get("ORCA_DESK_STATE") or os.path.join(
    os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "orca-desk")
ROLES = ("concierge", "coordinator", "task")

ROUTING = (
    "[orca-desk 束ね役の注意] タスクと規則から答えが決まる質問は自分で reply する。"
    "ユーザーの判断が要るもの(前もって OK の範囲の外の外向きの操作、仕様の選択、方針の衝突、止まったタスク)だけ窓口へ ask で上げる。"
    "完了と進捗はタスクが終わるたびにまとめて一通。細かいやり取りは上げない。"
)

CONCIERGE_NOTE = (
    "[orca-desk 窓口の注意] あなたは窓口。リポジトリを編集せず、作業は束ね役に渡す。"
    "束ね役から上がった判断はユーザーに聞いて返す。束ね役の dispatch と Run は desk.json にある。"
)


def load_json(name, default):
    try:
        with open(os.path.join(STATE, name)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


CONFIG = load_json("config.json", {})
OWNER = CONFIG.get("owner", "")


def resolve_role(cwd):
    env = os.environ.get("ORCA_DESK_ROLE", "")
    if env in ROLES:
        return env
    cwd = os.path.realpath(cwd or os.getcwd())
    for path, role in load_json("roles.json", {}).items():
        # 窓口は作業場所では決めない(指名で決める。claim_concierge を見る)
        if role in ("coordinator", "task") and cwd == os.path.realpath(os.path.expanduser(path)):
            return role
    for root in CONFIG.get("taskRoots", []):
        r = os.path.realpath(os.path.expanduser(root))
        if cwd.startswith(r + os.sep):
            return "task"
    return ""


def log(role, msg):
    os.makedirs(STATE, exist_ok=True)
    with open(os.path.join(STATE, "hook.log"), "a") as f:
        f.write(f"{datetime.now():%F %T} role={role} {msg}\n")


def emit(obj):
    print(json.dumps(obj, ensure_ascii=False))
    sys.exit(0)


def decide(event, decision, reason):
    emit({"hookSpecificOutput": {"hookEventName": event, "permissionDecision": decision,
                                 "permissionDecisionReason": reason}})


def run(args, cwd, timeout=10):
    """外のコマンドを流して標準出力を返す。失敗や時間切れは None(呼んだ側で断る側に倒す)。"""
    try:
        r = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


PERSISTENT_PREFIX_BUILTINS = {
    ":", ".", "source", "exec", "set", "shift", "trap", "eval", "export", "readonly",
    "return", "break", "continue", "times", "unset",
}
SHELL_FUNCTION = re.compile(
    r"(?:^|[\s;&|(])(?:function\s+([A-Za-z_]\w*)|([A-Za-z_]\w*)\s*\(\s*\))")
DIRECTORY_COMMANDS = {"cd", "chdir", "pushd", "popd"}
STDIN_LITERAL = str.maketrans("$`*?[{~", "\x01\x02\x03\x04\x05\x06\x07")
STDIN_RESTORE = str.maketrans("\x01\x02\x03\x04\x05\x06\x07", "$`*?[{~")
STDIN_ESCAPE = "\x08"


def protect_stdin_word(match):
    token = match[0]
    if token in {r"\;", "';'", '";"'}:
        return (STDIN_ESCAPE if token == r"\;" else "") + "\0"
    if token.startswith("'"):
        return token.translate(STDIN_LITERAL)
    if token.startswith('"'):
        return re.sub(r"\\.|[*?\[{~]",
                      lambda m: m[0][-1].translate(STDIN_LITERAL)
                      if len(m[0]) == 1 or m[0][-1] in "$`" else m[0], token)
    escaped = token[-1].translate(STDIN_LITERAL)
    return STDIN_ESCAPE + (escaped if escaped != token[-1] else token)


def expands_stdin_word(word):
    return has_expansion(word) or path_pattern(word) or word.startswith("~")


def segments(command, names=None, scoped=False):
    """コマンドを ; && | 改行 などで区切り、各区切りの語の列を返す。読めなければ None。

    # はコメントとして扱わない(コメントの中に隠した操作も見るため、断る側に倒す)。
    names に集合を渡すと、区切りの前置き(`VAR=`・env の引数)で触る環境変数の名前を足す。
    """
    # 行の継ぎ。bash と同じく消して前後をつなぐ(`gh pr mer\<改行>ge`)。`\\` で終わる行は継がない
    command = re.sub(r"(?<!\\)((?:\\\\)*)\\\n", r"\1", command)
    saved = {}
    if ("|" in command or "<<<" in command) and ("$(" in command or "`" in command or "<(" in command):
        spans = []
        substitutions(command, spans=spans)
        for i, (start, end) in reversed(list(enumerate(spans))):
            marker = f"$__orca_substitution_{i}__"
            while marker in command:
                marker += "_"
            saved[marker] = command[start:end]
            command = command[:start] + marker + command[end:]

    def restore(word):
        word = word.translate(STDIN_RESTORE).replace(STDIN_ESCAPE, "")
        for marker, value in saved.items():
            word = word.replace(marker, value)
        return word

    # shlex が find -exec の \; や ';' を区切りと同じ字にする前に、引数として控える。
    command = re.sub(r"""(?<!\S)\\;(?=$|[\s;&|)])|\\.|'[^']*'|"(?:[^"\\]|\\.)*["]""",
                     protect_stdin_word, command)
    try:
        lex = shlex.shlex(command, posix=True, punctuation_chars=";&|()<>\n")
        lex.whitespace = " \t\r"
        lex.commenters = ""
        lex.whitespace_split = True
        tokens = list(lex)
    except ValueError:
        return None
    out, seg, redirects = [], [], []
    redirect = None
    depth = 0
    from_pipe = False
    pipe_input = None
    pipe_groups = set()
    group_starts = []
    closed_shell_group = False
    job_start = 0
    continued = False
    functions = {left or right for left, right in SHELL_FUNCTION.findall(command)} if scoped else set()
    here_expanded = False
    for tok in tokens + [";"]:
        if redirect is not None:  # リダイレクトの行き先
            if redirect == "<<<":
                here_expanded = expands_stdin_word(tok)
            redirects.append((redirect, restore(tok.replace("\0", ";"))))
            redirect = None
            continue
        if tok and set(tok) <= set("<>&|") and set(tok) & set("<>"):
            # 2>&1・>file・<file などのリダイレクトは語から外す(直前の fd の数字も)
            if seg and seg[-1].isdigit():
                seg.pop()
            redirect = tok
            continue
        if tok and set(tok) <= set(";&|()\n"):
            separators = re.findall(r"\|\||&&|\|&|[;&|()\n]", tok)
            ends_job = separators[0] in {"|", "|&", "&"}
            prefixes = {}
            words = strip_wrappers([restore(word) for word in seg], names, prefixes, scoped=scoped)
            if names is not None and prefixes:
                persistent = not words or words[0] in PERSISTENT_PREFIX_BUILTINS | functions
                if not scoped or persistent or runs_git_gh(words):
                    names.update(n for n, v in prefixes.items()
                                 if not scoped or persistent or not safe_command_env(n, v))
            if not words and (changes_metadata(redirects) or any(op.startswith("<") for op, _ in redirects)):
                words = Words(["__redirect__"])
                words.stdin_group = closed_shell_group
            if words:
                words.redirects = redirects
                words.followed_by = separators[0]
                words.in_subshell = depth > 0 or from_pipe or ends_job
                words.pipe_input = pipe_input if from_pipe else None
                words.has_pipe = from_pipe or bool(pipe_groups)
                words.grouped = depth > 0
                words.here_expanded = here_expanded
                out.append(words)
            if seg or tok.strip():
                last = tok.rstrip(" \t\r\n(")
                enters_pipe_group = from_pipe and not seg and all(sep in {"(", "\n"} for sep in separators)
                from_pipe = enters_pipe_group or (last.endswith(("|", "|&")) and not last.endswith("||"))
                pipe_input = None
                if words and from_pipe and separators[0] == "|" and ")" not in separators:
                    pipe_input = printed_shell_input(
                        words, any(expands_stdin_word(word) or STDIN_ESCAPE in word for word in seg))
            if seg:
                continued = False
            for sep in separators:
                if sep == "(":
                    group_starts.append(len(out))
                    if from_pipe:
                        pipe_groups.add(depth + 1)
                elif sep == ")":
                    pipe_groups.discard(depth)
                    if group_starts:
                        start = group_starts.pop()
                        closed_shell_group = any(stdin_receiver(member) for member in out[start:])
                else:
                    closed_shell_group = False
                depth = max(0, depth + {"(": 1, ")": -1}.get(sep, 0))
                if depth:
                    continue
                if sep == "&":
                    # & は直前のコマンドだけでなく、&& や || でつながったジョブ全体にかかる。
                    for part in out[job_start:]:
                        part.in_subshell = True
                if sep in {";", "&"} or (sep == "\n" and not continued):
                    job_start = len(out)
                if sep != "\n":
                    continued = sep in {"&&", "||", "|", "|&"}
            seg, redirects = [], []
            here_expanded = False
        else:
            seg.append(tok.replace("\0", ";"))
    return out


# 先頭に付いて、そのあとのコマンドを流すだけのもの。(名前, 値を取るオプション, 先頭の位置引数の数)
WRAPPERS = {
    "env": ({"-u", "--unset"}, 0),
    "timeout": ({"-s", "--signal", "-k", "--kill-after"}, 1),
    "nice": ({"-n", "--adjustment"}, 0),
    "ionice": ({"-c", "-n", "-p"}, 0),
    "stdbuf": ({"-i", "-o", "-e"}, 0),
    "caffeinate": ({"-t", "-w"}, 0),
    "command": (set(), 0), "builtin": (set(), 0), "time": (set(), 0), "nohup": (set(), 0),
    # zsh の前置きの語(noglob・nocorrect・-・repeat N)と、bash・zsh の coproc
    "noglob": (set(), 0), "nocorrect": (set(), 0), "-": (set(), 0), "coproc": (set(), 0), "repeat": (set(), 1),
}
# 中のコマンドを流す包み(nix run・npx など)。(値を取るオプション, 文字列をシェルに流すオプション,
# 最初の位置引数の読み方, パッケージを別に渡すオプション)。読み方は cmd(そのままコマンド)、pkg(パッケージの
# 指定から実行ファイルの名前を取る。パッケージを別に渡したときは cmd)、dir(1つ飛ばして cmd)、dashdash
# (`--` のあとがコマンド。無ければ中身を確かめられない)。文字列のオプションの値に None を置いたものは、
# 値を取らない旗で、残りの位置引数を1つの文字列としてシェルに流す(pnpm の -c)。
# 2語の包み(pnpm exec など)は、間に挟んだオプション(pnpm --filter x exec)も読み飛ばす。
PKG_VALUES = {"-p", "--package", "--registry", "--cache", "--userconfig", "-w", "--workspace"}
UV_VALUES = {"--from", "--with", "--with-editable", "--with-requirements", "-w", "-p", "--python", "--project",
             "--directory", "--env-file", "--index", "--index-url", "--extra-index-url", "--default-index",
             "--package", "--group", "--extra", "--config-file", "--cache-dir"}
LAUNCHERS = {
    ("npx",): (PKG_VALUES, {"-c": 1, "--call": 1}, "pkg", {"-p", "--package"}),
    ("npm", "exec"): (PKG_VALUES, {"-c": 1, "--call": 1}, "pkg", {"-p", "--package"}),
    ("npm", "x"): (PKG_VALUES, {"-c": 1, "--call": 1}, "pkg", {"-p", "--package"}),
    ("pnpm", "dlx"): ({"--package", "--reporter"}, {"-c": None, "--shell-mode": None}, "pkg", {"--package"}),
    ("pnpm", "exec"): ({"--reporter", "--filter", "-F"}, {"-c": None, "--shell-mode": None}, "cmd", set()),
    ("yarn", "dlx"): ({"-p", "--package"}, {}, "pkg", {"-p", "--package"}),
    ("yarn", "exec"): (set(), {}, "cmd", set()),
    ("bunx",): ({"-p", "--package"}, {}, "pkg", {"-p", "--package"}),
    ("bun", "x"): ({"-p", "--package"}, {}, "pkg", {"-p", "--package"}),
    ("uvx",): (UV_VALUES, {}, "pkg", {"--from"}),
    ("uv", "tool", "run"): (UV_VALUES, {}, "pkg", {"--from"}),
    ("uv", "run"): (UV_VALUES, {}, "cmd", set()),
    ("pipx", "run"): ({"--spec", "--python", "--pip-args", "--index-url"}, {}, "pkg", {"--spec"}),
    ("op", "run"): ({"--env-file", "--environment"}, {}, "dashdash", set()),
    ("mise", "exec"): ({"-j", "--jobs", "-C", "--cd"}, {"-c": 1, "--command": 1}, "dashdash", set()),
    ("mise", "x"): ({"-j", "--jobs", "-C", "--cd"}, {"-c": 1, "--command": 1}, "dashdash", set()),
    ("direnv", "exec"): (set(), {}, "dir", set()),
    (",",): (set(), {}, "cmd", set()),  # nix-index の comma
    ("poetry", "run"): (set(), {}, "cmd", set()),
    ("pdm", "run"): (set(), {}, "cmd", set()),
    ("hatch", "run"): (set(), {}, "cmd", set()),
    ("rye", "run"): (set(), {}, "cmd", set()),
    ("pixi", "run"): ({"-e", "--environment", "--manifest-path"}, {}, "cmd", set()),
    ("bundle", "exec"): (set(), {}, "cmd", set()),
    ("devbox", "run"): ({"-e", "--environment", "--config"}, {}, "cmd", set()),
    ("dotenvx", "run"): ({"-f", "--env-file", "--env", "-e"}, {}, "dashdash", set()),
}
# 包みのオプションのうち、値を取らないとわかっているもの。表に無いオプションの次に位置引数があれば、
# その値か流すコマンドかを決められないので、git・gh が出てくれば上げる。
LAUNCHER_FLAGS = {"-y", "--yes", "--no", "-q", "--quiet", "-s", "--silent", "-v", "--verbose", "--bun",
                  "--isolated", "--no-install", "--offline", "--prefer-offline", "--frozen", "--locked",
                  "--no-sync", "--no-project", "--no-masking", "--no-color", "--impure", "--refresh"}
# 環境変数を、hook から見えない場所(1Password の Environment、既定の .env)から読み込む包みとオプション。
LAUNCHER_HIDDEN_ENV = {("op", "run"): {"--environment"}, ("dotenvx", "run"): None}
# 包みのオプションのうち、中のコマンドを別の場所で流すもの(作業場所を追えないので、git・gh が出てくれば上げる)。
LAUNCHER_CHDIR = {"-C", "--dir", "--cwd", "--directory", "--prefix", "--cd", "--chdir",
                  "--filter", "-F", "--filter-prod", "-r", "--recursive", "-w", "--workspace", "--workspaces",
                  "--workspace-root"}
# 包みのオプションのうち、環境変数をファイルから読み込むもの(ファイルの変数の名前を、前置きの `VAR=` と同じに見る)。
LAUNCHER_ENV_FILE = {"--env-file"}
# 環境変数のファイルを読めなかった印。出し先を変える環境変数を触ったのと同じに見る。
UNKNOWN_ENV = "__env_file__"
# 読み込むファイルの印(名前の集合に、印とパスを足しておき、risky_env が作業場所から開いて名前を見る)。
ENV_FILE, SOURCED = "__file__:env:", "__file__:src:"
# nix のオプションのうち値を取るもの(値の数)。
NIX_VALUES = {"--option": 2, "--arg": 2, "--argstr": 2, "--override-input": 2, "--override-flake": 2,
              "--set-env-var": 2, "-I": 1, "--include": 1, "--inputs-from": 1, "--expr": 1, "-f": 1, "--file": 1,
              "--profile": 1, "--reference-lock-file": 1, "--output-lock-file": 1, "--log-format": 1,
              "-j": 1, "--max-jobs": 1, "--cores": 1, "--store": 1, "--eval-store": 1, "-k": 1, "--keep": 1,
              "-u": 1, "--unset": 1, "--extra-experimental-features": 1, "--experimental-features": 1,
              "--chdir": 1, "--phase": 1, "--build-dir": 1, "--redirect": 2, "-A": 1, "--attr": 1,
              "--system": 1, "--extra-system": 1, "--substituters": 1, "--extra-substituters": 1,
              "--trusted-public-keys": 1, "--extra-trusted-public-keys": 1, "--access-tokens": 1,
              "--max-silent-time": 1, "--timeout": 1, "--log-lines": 1, "--builders": 1, "--extra-platforms": 1,
              "--nix-path": 1, "--update-input": 1, "--commit-lock-file-summary": 1, "--keep-env-var": 1,
              "--extra-nix-path": 1, "--warn-dirty": 0}
# nix のオプションのうち、値を取らないとわかっているもの。表のどちらにも無いオプションの次に位置引数があれば、
# その値か ref・サブコマンドかを決められないので、git・gh が出てくれば上げる。
NIX_FLAGS = {"--impure", "--pure", "--offline", "--refresh", "-L", "--print-build-logs", "-v", "--verbose",
             "--quiet", "--debug", "--show-trace", "--json", "--no-write-lock-file", "--recreate-lock-file",
             "--no-update-lock-file", "--no-registries", "--accept-flake-config", "--keep-going", "--dry-run",
             "--fallback", "--no-net", "-i", "--ignore-environment", "--ignore-env", "--no-use-registries",
             "--no-sandbox", "--sandbox", "--keep-failed", "-K", "--repair", "--help", "--version",
             "--commit-lock-file", "--no-substitute", "--print-out-paths", "--no-link", "--rebuild"}
# nix run の ref の末尾(パッケージの名前)のうち、git と同じものとして見るもの。
GIT_PACKAGES = {"git", "gitFull", "gitMinimal", "gitSVN", "gh", "github-cli"}
# git・gh を指しているかもしれない語(GIT_PACKAGES の名前、gh の flake の cli/cli)。
MENTIONS_GIT_GH = re.compile(r"(?<![A-Za-z0-9])(?:" + "|".join(sorted(map(re.escape, GIT_PACKAGES), key=len, reverse=True))
                             + r")(?![A-Za-z0-9])|cli/cli", re.I)


def wrapped(words):
    """中身を確かめられない包み。git・gh が出てくれば上げる印(__wrapped__)を、出てこなければ包みのまま返す。"""
    if mentions_git_gh(" ".join(words[1:])) or any(MENTIONS_GIT_GH.search(w) for w in words[1:]):
        return ["__wrapped__"] + words
    return words


def nix_unknown(words, i):
    """words[i] が、値を取るかわからない nix のオプションで、次に位置引数が来るか。"""
    w = words[i]
    return "=" not in w and w not in NIX_VALUES and w not in NIX_FLAGS and i + 1 < len(words) \
        and not words[i + 1].startswith("-")


def unwrap_nix(words, names):
    """nix run・nix shell・nix develop・nix-shell の中のコマンドを返す。nix のほかのサブコマンドなら None。"""
    head = os.path.basename(words[0])
    i, sub = 1, None
    if head == "nix":
        while i < len(words) and words[i].startswith("-"):
            if nix_unknown(words, i):
                return wrapped(words)  # 表に無いオプションの値か、サブコマンドかを決められない
            i += 1 + NIX_VALUES.get(words[i], 0)
        if i >= len(words) or words[i] not in ("run", "shell", "develop"):
            return None
        sub, i = words[i], i + 1
    pos, expr = [], False
    while i < len(words):
        w = words[i]
        if (sub in ("shell", "develop") and w in ("-c", "--command")) or (sub is None and w in ("--run", "--command")):
            rest = words[i + 1:]
            if sub is None:  # nix-shell --run '…' は文字列をシェルに流す
                return ["bash", "-c", rest[0] if rest else ""]
            return rest or ["bash"]
        if w.startswith("-"):
            if sub == "run" and nix_unknown(words, i):
                return wrapped(words)  # 表に無いオプションの値か、ref かを決められない
            n = 0 if "=" in w else NIX_VALUES.get(w, 0)
            if w in ("-u", "--unset", "-k", "--keep") and i + 1 < len(words):
                names.add(words[i + 1])
            if w == "--set-env-var" and i + 1 < len(words):
                names.add(words[i + 1])
            expr = expr or w in ("--expr", "-f", "--file")
            i += 1 + n
            continue
        pos.append(w)
        i += 1
        if sub == "run":
            break  # ref のあとは、流すコマンドの引数
    if sub != "run":
        return ["bash"]  # --command が無ければ、標準入力のコマンドを流すシェルと見る
    rest = []
    while i < len(words):  # ref のあとも、`--` までのオプションは nix が読む
        w = words[i]
        if w == "--":
            rest += words[i + 1:]
            break
        if w.startswith("-"):
            if nix_unknown(words, i):
                return wrapped(words)  # 表に無いオプションの値か、流すコマンドの引数かを決められない
            i += 1 + (0 if "=" in w else NIX_VALUES.get(w, 0))
            continue
        rest.append(w)
        i += 1
    ref = pos[0] if pos else ""
    flake, sep, attr = ref.partition("#")
    parts = [p for p in re.split(r"[.^]", attr) if p] if sep and not expr else []
    git_parts = [p for p in parts if p in GIT_PACKAGES]  # gitAndTools.gh・gh.out・gh^bin などは gh
    if not parts or "$" in ref:
        return wrapped(words)  # ref から実行ファイルを決められない
    if not git_parts:
        if MENTIONS_GIT_GH.search(ref):
            return wrapped(words)  # ./tools/gh#default のように、ref が git・gh を指しているかもしれない
        return [parts[-1]] + rest
    return ["gh" if git_parts[-1] in ("gh", "github-cli") else "git"] + rest


def package_bin(spec):
    """npx などのパッケージの指定(@scope/name@1.2、name==1.0 など)から、実行ファイルの名前を取る。"""
    spec = re.split(r"[=<>~!]=?|\[", spec, maxsplit=1)[0]
    if spec.startswith("@"):
        spec = spec.split("/", 1)[-1]
    return spec.split("@", 1)[0].rsplit("/", 1)[-1]


def launcher_start(words, key):
    """words が包み key で始まれば、包みのオプションが始まる位置を返す(違えば None)。2語の包みで、間に
    作業場所を変えるオプションを挟んでいたら負の数で返す。間のオプションの値は、オプションの直後の語と見る。"""
    if os.path.basename(words[0]) != key[0]:
        return None
    i, chdir = 1, False
    for k in key[1:]:
        while i < len(words) and words[i].startswith("-") and words[i] != "--":
            opt = words[i].split("=", 1)[0]
            chdir = chdir or opt in LAUNCHER_CHDIR
            takes = "=" not in words[i] and i + 1 < len(words) and not words[i + 1].startswith("-") \
                and words[i + 1] != k
            i += 2 if takes else 1
        if i >= len(words) or words[i] != k:
            return None
        i += 1
    return -i if chdir else i


def file_names(mark, cwd, moved):
    """dotenv と source それぞれの構文で、ファイルから名前を読む。"""
    path = os.path.expanduser(mark[len(ENV_FILE):])
    if has_expansion(path) or (not os.path.isabs(path) and moved):
        return {UNKNOWN_ENV}
    try:
        with open(os.path.join(cwd or os.getcwd(), path)) as f:
            lines = f.readlines()
    except (OSError, UnicodeDecodeError):
        return {UNKNOWN_ENV}
    names = set()
    for line in lines:
        line = line.lstrip(" \t")
        if not line.strip() or line.startswith("#"):
            continue
        if mark.startswith(ENV_FILE):
            match = re.match(r"(?:export[ \t]+)?([A-Za-z_]\w*)=", line)
            names.add(match[1] if match else UNKNOWN_ENV)
            continue
        # シェルでは引用・エスケープの外で、語の先頭に出た # からがコメント。
        for token in re.finditer(r"""\\.|'[^']*'|"(?:[^"\\]|\\.)*"|[ \t]+#""", line):
            if token[0][0] in " \t":
                line = line[:token.start()]
                break
        # 行をまたぐ引用や継続、コマンドとプロセスの置換は評価しない。
        if line.rstrip().endswith("\\") or re.search(r"\$\(|`|[<>]\(|\$\{[^}]*:?=", line):
            names.add(UNKNOWN_ENV)
            continue
        try:
            lexer = shlex.shlex(line, posix=True, punctuation_chars=";&|<>()")
            lexer.whitespace_split = True
            lexer.commenters = ""
            fields = list(lexer)
        except ValueError:
            names.add(UNKNOWN_ENV)
            continue
        if fields[:1] == ["export"] and len(fields) == 2:
            match = re.fullmatch(r"([A-Za-z_]\w*)(?:=.*)?", fields[1])
        elif len(fields) == 1:
            match = re.fullmatch(r"([A-Za-z_]\w*)=.*", fields[0])
        else:
            match = None
        names.add(match[1] if match else UNKNOWN_ENV)
    return names


# ghtkn(0.4.3)のオプション。大域のもの(サブコマンドの前でも後でもよい)と、exec のもの。
GHTKN_VALUES = {"-c", "--config", "--log-level"}
GHTKN_FLAGS = {"-h", "--help", "-v", "--version"}
GHTKN_EXEC_VALUES = GHTKN_VALUES | {"-e", "--env", "-m", "--min-expiration"}
GHTKN_EXEC_FLAGS = GHTKN_FLAGS | {"--continue-on-error"}
GHTKN_SUBCOMMANDS = {"agent", "auth", "completion", "docs", "get", "git-credential", "help", "info", "init",
                     "json-schema", "revoke", "version"}


def ghtkn_option(words, i, values, flags):
    """words[i] の ghtkn のオプションを読み、(名前, 値, 次の位置) を返す。表に無い形なら None。

    pflag の形(`--env=X`・`--env X`・`-eX`・`-e=X`・`-e X`)を読む。短いオプションをまとめた形(`-hv`)は表に無いと見る。
    """
    w = words[i]
    if w.startswith("--"):
        opt, eq, value = w.partition("=")
        attached = bool(eq)
    else:
        opt, value = w[:2], w[2:]
        attached = bool(value)
        if value.startswith("="):
            value = value[1:]
    if opt in values:
        if attached:
            return opt, value, i + 1
        if i + 1 >= len(words):
            return None
        return opt, words[i + 1], i + 2
    if opt in flags and (not attached or w.startswith("--")):
        return opt, value, i + 1
    return None


def unwrap_ghtkn(words, names):
    """`ghtkn exec [オプション] -- <コマンド>` の中のコマンドを返す。exec でなければ None(ghtkn のほかのサブ
    コマンドは git・gh を流さない)。-e/--env で入れる環境変数の名前は names に足す(GH_REPO などなら上げる)。
    表に無いオプション、`--` の前の位置引数、`--` が無い形は、中身を確かめられないので wrapped で返す。"""
    i = 1
    while i < len(words) and words[i].startswith("-"):
        got = ghtkn_option(words, i, GHTKN_VALUES, GHTKN_FLAGS)
        if got is None or (not words[i].startswith("--") and len(words[i]) > 2):
            # -cFILE の形は、-config のような長い名前の読み違い(値がサブコマンドの名前かもしれない)と見分けない
            return wrapped(words)  # 表に無いオプションの値か、サブコマンドかを決められない
        i = got[2]
    if i >= len(words):
        return None
    if words[i] != "exec":
        # ほかのサブコマンドは git・gh を流さない。表に無い語は、大域のオプションの読み違いかもしれないので上げる
        return None if words[i] in GHTKN_SUBCOMMANDS else wrapped(words)
    i += 1
    while i < len(words) and words[i] != "--":
        if not words[i].startswith("-"):
            return wrapped(words)  # ghtkn exec は `--` のあとだけをコマンドとして読む
        got = ghtkn_option(words, i, GHTKN_EXEC_VALUES, GHTKN_EXEC_FLAGS)
        if got is None:
            return wrapped(words)
        opt, value, i = got
        if opt in ("-e", "--env"):
            name = value.split(":", 1)[0]  # <env name>[:<app name>](stringArray なのでカンマでは分けない)
            if not re.fullmatch(r"\w+", name):
                return wrapped(words)  # 名前として読めない(-env=X は -e に nv=X を渡す形)
            names.add(name)
    if i >= len(words) or not words[i + 1:] or words[i + 1].startswith("-"):
        return wrapped(words)  # `--` が無い・コマンドが無い・コマンドが - で始まる(-env -- -- gh のような読み違い)
    return words[i + 1:]


def unwrap_launcher(words, names):
    """包みの中のコマンドを返す。包みでなければ None。"""
    if os.path.basename(words[0]) in ("nix", "nix-shell"):
        return unwrap_nix(words, names)
    if os.path.basename(words[0]) == "ghtkn":
        return unwrap_ghtkn(words, names)
    for key, (values, shell, mode, pkgs) in LAUNCHERS.items():
        start = launcher_start(words, key)
        if start is None:
            continue
        chdir = start < 0
        i, given_pkg, shell_flag = abs(start), False, False
        while i < len(words) and words[i].startswith("-") and words[i] != "--":
            w = words[i]
            opt = w.split("=", 1)[0]
            value = w.split("=", 1)[1] if "=" in w else (words[i + 1] if i + 1 < len(words) else "")
            if opt in shell and shell[opt] is not None:
                return ["bash", "-c", value]
            if opt in LAUNCHER_ENV_FILE or (key == ("dotenvx", "run") and opt in ("-f", "--env-file")):
                names.add(ENV_FILE + value)
            hidden = LAUNCHER_HIDDEN_ENV.get(key, set())
            if hidden is not None and opt in hidden:
                names.add(UNKNOWN_ENV)
            known = opt in values or opt in shell or opt in pkgs or opt in LAUNCHER_CHDIR or opt in LAUNCHER_FLAGS \
                or opt in LAUNCHER_ENV_FILE
            if not known and mode != "dashdash" and "=" not in w and i + 1 < len(words) \
                    and not words[i + 1].startswith("-"):
                return wrapped(words)  # 表に無いオプションの値か、流すコマンドかを決められない
            chdir = chdir or (opt in LAUNCHER_CHDIR and not (key[0] in ("uv", "uvx") and opt == "-w"))
            shell_flag = shell_flag or (opt in shell)
            given_pkg = given_pkg or opt in pkgs
            i += 2 if (opt in values and "=" not in w) else 1
        if LAUNCHER_HIDDEN_ENV.get(key, set()) is None:
            names.add(UNKNOWN_ENV)  # dotenvx は既定で .env を読む
        if chdir:
            return wrapped(words)  # 中のコマンドが流れる場所を追えない
        rest = words[i:]
        if mode == "dashdash":  # `--` の前の env ファイル・見えない環境は、オプションの並びにかかわらず拾う
            before = rest[:rest.index("--")] if "--" in rest else rest
            for j, w in enumerate(before):
                opt = w.split("=", 1)[0]
                if opt in LAUNCHER_CHDIR:
                    return wrapped(words)  # 中のコマンドが流れる場所を追えない
                value = w.split("=", 1)[1] if "=" in w else (before[j + 1] if j + 1 < len(before) else "")
                if opt in LAUNCHER_ENV_FILE or (key == ("dotenvx", "run") and opt == "-f"):
                    names.add(ENV_FILE + value)
                if opt in (LAUNCHER_HIDDEN_ENV.get(key) or set()):
                    names.add(UNKNOWN_ENV)
            return rest[rest.index("--") + 1:] or wrapped(words) if "--" in rest else wrapped(words)
        if rest[:1] == ["--"]:
            rest = rest[1:]
        if shell_flag:
            return ["bash", "-c", " ".join(rest)]
        if not rest:
            return wrapped(words)
        if mode == "dir":
            if rest[0] != ".":
                return wrapped(words)  # 別の場所で流す
            return rest[1:] or wrapped(words)
        if mode == "pkg" and not given_pkg:
            rest = [package_bin(rest[0])] + rest[1:]
        return rest
    return None


# 区切りの頭に来るシェルの予約語。外して、そのあとのコマンドを見る。
RESERVED = {"if", "then", "else", "elif", "fi", "do", "done", "while", "until", "for", "case", "esac",
            "{", "}", "!", "select", "function"}
SAFE_ENV = set("""
    GH_TOKEN GITHUB_TOKEN GH_PROMPT_DISABLED GH_NO_UPDATE_NOTIFIER
    GH_NO_EXTENSION_UPDATE_NOTIFIER GH_SPINNER_DISABLED GH_FORCE_TTY
    NO_COLOR CLICOLOR CLICOLOR_FORCE TERM COLUMNS LANG LANGUAGE LC_ALL TZ CI
    GIT_AUTHOR_NAME GIT_AUTHOR_EMAIL GIT_AUTHOR_DATE GIT_COMMITTER_NAME
    GIT_COMMITTER_EMAIL GIT_COMMITTER_DATE GIT_TERMINAL_PROMPT GIT_OPTIONAL_LOCKS
    GIT_ADVICE GIT_FLUSH GIT_PROGRESS_DELAY NODE_ENV DEBUG
""".split())
EDITOR_ENV = {"GIT_EDITOR", "GIT_SEQUENCE_EDITOR", "EDITOR", "VISUAL"}
PAGER_ENV = {"GIT_PAGER", "GH_PAGER", "PAGER"}
ZSH_SPECIAL_PARAMS = set("""
    commands aliases galiases saliases builtins functions options parameters reswords nameddirs userdirs
    dis_aliases dis_galiases dis_saliases dis_functions dis_builtins dis_reswords
    path cdpath fpath manpath module_path mailpath psvar fignore
""".split())


def safe_env_name(name):
    return name not in ZSH_SPECIAL_PARAMS and name != UNKNOWN_ENV and (
        name in SAFE_ENV or bool(re.fullmatch(r"[a-z_][a-z0-9_]*|LC_[A-Za-z0-9_]+", name)))


def safe_command_env(name, value):
    return (name in EDITOR_ENV and value in {"true", ":", "cat"}
            or name in PAGER_ENV and value in {"cat", "less", ""})


# 引数の名前の変数を触る組み込み(export -n・unset・read・printf -v なども、効き方は見分けずに上げる)。
SETS_VARS = {"export", "declare", "typeset", "local", "readonly", "unset", "read", "printf", "mapfile", "readarray",
             "getopts", "let"}
# gh と同じ判定にかける別名(dotfiles の gh-upstream は、gh の OAuth のログインで流す gh)。
GH_ALIASES = {"gh-upstream"}
GH_NAMES = {"gh"} | GH_ALIASES
GIT_GH_NAMES = {"git"} | GH_NAMES


def command_text(text):
    """包みの中で引用符・バックスラッシュ・行継ぎに分かれた語も照合する。"""
    text = re.sub(r"(?<!\\)((?:\\\\)*)\\\n", r"\1", text)
    return text.replace("$'", "").translate(str.maketrans("", "", "\\'\""))


def argument_names(text):
    """包みの中の字面を語に分け、パスがあれば末尾だけを見る。"""
    return {os.path.basename(word) for word in re.split(r"[\s;&|()<>`=]+", command_text(text)) if word}


def mentions_git_gh(text):
    return bool(GIT_GH_NAMES & argument_names(text))


class Words(list):
    """区切りの語の列。via に、外した前置きのうち使うトークンを変えうるもの(ghtkn exec・op run などの包みと
    そのオプション、gh-upstream)を控える。控えとの照合で、承認したトークンと違うもので流すのを別と見るため。"""
    via = ()
    redirects = ()
    followed_by = ""
    pipe_input = None
    has_pipe = False
    grouped = False
    stdin_group = False
    wrapped = False
    here_expanded = False
    in_subshell = False
    quoted_review_args = frozenset()
    query_expanded = False
    auto_cd = False


def with_via(words, via):
    """語の列に、外した前置きの控え(via)を付けて返す。途中で返すときも落とさないため。"""
    out = Words(words)
    out.via = tuple(via)
    return out


ENV_FLAGS = {"-", "-i", "--ignore-environment", "-0", "--null", "-v", "--debug", "--"}


def strip_wrappers(words, names=None, prefixes=None, scoped=False):
    """前置き・予約語・包みを外す。シェルの前置き代入は prefixes、ほかの環境変数の名前は names に足す。"""
    names = set() if names is None else names
    prefixes = {} if prefixes is None else prefixes
    words = list(words)
    via = []
    wrapped_command = False
    changed = True
    in_env = False
    while words and changed:
        changed = False
        m = re.fullmatch(r"(\w+)((?:\[[^\]]*\])?\+?)=(.*)", words[0], re.S)
        if m:
            name, modifier, value = m.groups()
            if modifier.startswith("[") or name in ZSH_SPECIAL_PARAMS:
                name = UNKNOWN_ENV
            value = value if not modifier else None
            if in_env:
                if not scoped or not safe_command_env(name, value):
                    names.add(name)
            else:
                prefixes[name] = value
            words = words[1:]
            changed = True
            continue
        if words[0].startswith("=") and len(words[0]) > 1:
            words[0] = words[0][1:]  # zsh の EQUALS はコマンドのパスに展開する
        if words[0] in RESERVED:
            if words[0] in ("for", "select") and len(words) > 1:
                names.add(words[1])
            words = words[1:]
            changed = True
            continue
        inner = unwrap_launcher(words, names)
        if inner is not None and inner != words and inner[0] != "__wrapped__":
            # 外した包みの前置き(ghtkn exec -e …・op run --env-file …・nix run … など)は、入れる環境や
            # トークンを変えうるので、控えとの照合で比べる
            suffix = bool(inner) and words[len(words) - len(inner):] == inner
            via.append(" ".join(words[:len(words) - len(inner)] if suffix else words))
        if inner is not None and inner != words:
            words = inner
            changed = words[0] != "__wrapped__"
            continue
        if re.match(r"[^/=]+=", words[0]):
            names.add(UNKNOWN_ENV)
            return with_via(["__unreadable__"], via)  # 名前が \w+ でない代入(シェルや env は代入かコマンドかを別に読む)
        head = os.path.basename(words[0])
        if head in WRAPPERS:
            wrapped_command = True
            takes, npos = WRAPPERS[head]
            words = words[1:]
            while words and words[0].startswith("-"):
                opt = words.pop(0)
                if head == "env" and opt not in ENV_FLAGS and not (
                        opt in ("-u", "--unset", "-S", "--split-string")
                        or opt.startswith(("-u", "-S", "--unset=", "--split-string="))):
                    return with_via(wrapped(["env", opt] + words), via)
                if opt == "--":
                    break
                if head == "env" and (opt in ("-S", "--split-string") or opt.startswith(("-S", "--split-string="))):
                    if opt.startswith("--split-string="):
                        value = opt.partition("=")[2]
                    elif opt not in ("-S", "--split-string"):
                        value = opt[2:]
                    else:
                        value = words.pop(0) if words else ""
                    try:
                        words = shlex.split(value) + words  # -S の値はコマンドそのもの
                    except ValueError:
                        return with_via(["__unreadable__"], via)
                    continue
                if head == "env" and (opt in ("-u", "--unset") or opt.startswith(("-u", "--unset="))):
                    if opt.startswith("--unset="):
                        name = opt.partition("=")[2]
                    elif opt not in ("-u", "--unset"):
                        name = opt[2:]
                    else:
                        name = words[0] if words else ""
                    names.add(name if re.fullmatch(r"[A-Za-z_]\w*", name) else UNKNOWN_ENV)
                if opt in takes and words:
                    words.pop(0)
            in_env = head == "env"
            for _ in range(npos):
                if words:
                    words.pop(0)
            changed = True
    if words and os.path.basename(words[0]) in GH_ALIASES:
        via.append(os.path.basename(words[0]))
        words = ["gh"] + words[1:]  # 包みの中や前置きのあとでも、gh と同じに判定する
    result = with_via(words, via)
    result.wrapped = wrapped_command or bool(via)
    return result


GIT_VALUE_GLOBALS = {"-C", "-c"}
GIT_GLOBAL_FLAGS = {
    "--no-pager", "-P", "-p", "--paginate", "--no-optional-locks", "--no-advice",
    "--literal-pathspecs", "--no-replace-objects", "--version", "--help", "-h",
}
SAFE_CONFIG_KEYS = set("""
    color.* color.*.* column.* advice.* user.name user.email user.signingkey
    core.quotepath core.autocrlf core.filemode core.safecrlf init.defaultbranch
    commit.gpgsign tag.gpgsign commit.verbose log.* diff.renames diff.noprefix
    diff.algorithm diff.colormoved merge.conflictstyle pull.rebase pull.ff
    rebase.autostash rebase.autosquash rebase.updaterefs fetch.prune
    push.autosetupremote status.* i18n.* gc.auto safe.directory maintenance.auto
""".split())
GIT_SUBCOMMANDS = set("""
    add am apply archive bisect blame branch bundle cat-file check-attr check-ignore
    check-mailmap checkout cherry cherry-pick clean clone commit commit-tree config
    count-objects describe diff diff-files diff-index diff-tree fetch for-each-ref
    format-patch fsck gc grep hash-object help init log ls-files ls-remote ls-tree
    merge merge-base merge-file merge-tree mv name-rev notes pull push range-diff
    read-tree rebase reflog remote repack request-pull reset restore rev-list rev-parse
    revert rm shortlog show show-branch show-ref sparse-checkout stash status stripspace
    submodule switch symbolic-ref tag update-index update-ref var verify-commit
    verify-tag version whatchanged worktree write-tree
""".split())


def safe_config_key(key):
    parts = key.lower().split(".")
    return key.lower() in SAFE_CONFIG_KEYS or (
        len(parts) > 1 and all(parts) and ".".join([parts[0]] + ["*"] * (len(parts) - 1)) in SAFE_CONFIG_KEYS)


def safe_config_assignment(value):
    key, eq, _ = value.partition("=")
    return bool(eq) and safe_config_key(key)


def git_args(words, cwd):
    """安全と分かる大域オプションを読み、(作業ディレクトリ, サブコマンド以降) を返す。"""
    i = 1
    while i < len(words) and words[i].startswith("-"):
        w = words[i]
        if w in GIT_GLOBAL_FLAGS:
            i += 1
            continue
        if w not in GIT_VALUE_GLOBALS or i + 1 == len(words):
            return cwd, None
        value = words[i + 1]
        if w == "-C":
            cwd = os.path.join(cwd or os.getcwd(), os.path.expanduser(value)) if value else cwd
        elif not safe_config_assignment(value):
            return cwd, None
        i += 2
    return cwd, words[i:]


CONFIG_READ_FLAGS = {"--get", "--get-all", "--get-regexp", "--get-urlmatch", "-l", "--list", "--get-color", "--get-colorbool"}
CONFIG_READ_COMMANDS = {"get", "list", "get-color", "get-colorbool"}
CONFIG_WRITE_FLAGS = {"--add", "--unset", "--unset-all", "--replace-all", "--rename-section", "--remove-section"}
CONFIG_WRITE_COMMANDS = {"set", "unset", "rename-section", "remove-section"}
CONFIG_VALUE_FLAGS = {"-f", "--file", "--blob", "--type", "--default", "--comment", "--value", "--url"}
CONFIG_MODIFIERS = {"--fixed-value", "--global", "--system", "--local", "--worktree", "--includes", "--no-includes",
                    "--null", "-z", "--name-only", "--show-origin", "--show-scope", "--all", "--regexp",
                    "--bool", "--int", "--bool-or-int", "--bool-or-str", "--path", "--expiry-date", "-h", "--help"}


def git_config_action(args):
    """git config の操作と書き込み先のキーを返す。操作が分からない形には None を返す。"""
    pos, actions, i = [], [], 0
    while i < len(args):
        w = args[i]
        if w == "--":
            pos.extend(args[i + 1:])
            break
        name, eq, _ = w.partition("=")
        if name in CONFIG_VALUE_FLAGS or w.startswith("-f") and len(w) > 2:
            if name in CONFIG_VALUE_FLAGS and not eq:
                i += 1
                if i == len(args):
                    return None, []
        elif w in CONFIG_READ_FLAGS | CONFIG_WRITE_FLAGS | {"--edit", "-e"}:
            actions.append(w)
        elif w.startswith("-") and w not in CONFIG_MODIFIERS:
            return None, []
        elif not w.startswith("-"):
            pos.append(w)
        i += 1
    if len(actions) > 1:
        return None, []
    if not actions and pos and pos[0] in CONFIG_READ_COMMANDS | CONFIG_WRITE_COMMANDS | {"edit"}:
        actions.append(pos.pop(0))
    if not actions:
        return ("write" if len(pos) >= 2 else "read"), pos[:1]
    action = actions[0]
    if action in CONFIG_READ_FLAGS | CONFIG_READ_COMMANDS:
        return "read", []
    if action in ("--edit", "-e", "edit"):
        return "edit", []
    if action in ("--rename-section", "rename-section"):
        return "write", pos if len(pos) == 2 else []
    return "write", pos[:1]


GIT_EXEC_OPTIONS = {
    "rebase": ("x", ("exec",)),
    "grep": ("O", ("open-files-in-pager",)),
    "fetch": ("", ("upload-pack", "exec")),
    "pull": ("", ("upload-pack", "exec")),
    "ls-remote": ("u", ("upload-pack", "exec")),
    "clone": ("u", ("upload-pack", "exec", "template")),
    "init": ("", ("template",)),
    "archive": ("", ("remote", "exec")),
}


def git_option_matches(word, shorts, longs):
    if word.startswith("--"):
        name = word[2:].partition("=")[0]
        return bool(name) and any(option.startswith(name) for option in longs)
    return word.startswith("-") and any(letter in shorts for letter in word[1:])


def clone_options_safe(args):
    i = 0
    while i < len(args):
        w = args[i]
        if w == "--":
            break
        if w.startswith("--"):
            if git_option_matches(w, "", GIT_EXEC_OPTIONS["clone"][1]):
                return False
            config = git_option_matches(w, "", ("config",))
            _, eq, value = w.partition("=")
        else:
            # 軽い旗に続く短いオプションのうち、値を取る最初の字までを読む。
            takes_value = re.search(r"[bcjou]", w[1:]) if w.startswith("-") else None
            opt = takes_value[0] if takes_value else ""
            if opt == "u":
                return False
            config = opt == "c"
            value = w[takes_value.end() + 1:] if takes_value else ""
            eq = bool(value)
            if takes_value and not config and not eq:
                i += 1
        if config:
            if not eq:
                i += 1
                value = args[i] if i < len(args) else ""
            if not safe_config_assignment(value):
                return False
        i += 1
    return True


def git_verdict(words, cwd, created_branches=None):
    cwd, rest = git_args(words, cwd)
    if rest is None:
        return "ask-up", "git の前置きの大域オプション(--git-dir など)または -c の設定キーが表にない"
    if not rest:
        return "ok", ""
    sub, *args = rest
    if sub not in GIT_SUBCOMMANDS:
        return "ask-up", f"git {sub} はサブコマンドの表にない"
    if sub == "push":
        ok, why = check_push(rest, cwd, created_branches)
        return ("ok" if ok else "ask-up"), why
    options = args[:args.index("--")] if "--" in args else args
    if (sub in GIT_EXEC_OPTIONS or sub in {"bisect", "submodule", "config"}) and any(map(has_expansion, options)):
        return "ask-up", f"git {sub} のシェルの展開で流すコマンドや設定が変わりうる"
    if sub == "config":
        action, keys = git_config_action(args)
        if action != "read" and not (action == "write" and keys and all(map(safe_config_key, keys))):
            return "ask-up", "git config の操作・書き込む設定キーを安全と確かめられない"
    runs = (
        sub == "clone" and not clone_options_safe(args)
        or sub in GIT_EXEC_OPTIONS and sub != "clone"
        and any(git_option_matches(w, *GIT_EXEC_OPTIONS[sub]) for w in options)
        or sub == "bisect" and next((w for w in options if not w.startswith("-")), "") == "run"
        or sub == "submodule" and next((w for w in options if not w.startswith("-")), "") == "foreach"
    )
    if runs:
        return "ask-up", f"git {sub} の引数に流すコマンド・テンプレート・表に無い設定キーがあり確かめられない"
    return "ok", ""


def repo_of_url(url):
    m = re.fullmatch(r"(?:(?:https?|ssh|git)://)?(?:[^@/]+@)?github\.com[:/]([^/]+)/([^/]+?)(?:\.git)?/?", url or "")
    return (m.group(1), m.group(2)) if m else None


def repo_info(owner_repo):
    """(fork か, 既定ブランチ)。引けなければ None。結果は状態ディレクトリに1時間とっておく。"""
    key = "/".join(owner_repo)
    cache = load_json("repo-cache.json", {})
    hit = cache.get(key)
    now = datetime.now().timestamp()
    if hit and now - hit.get("at", 0) < 3600:
        return hit["fork"], hit["default"]
    out = run(["gh", "api", f"repos/{key}", "--jq", "[.fork, .default_branch] | @tsv"], None)
    if not out or "\t" not in out:
        return None
    fork, default = out.split("\t", 1)
    cache[key] = {"fork": fork == "true", "default": default, "at": now}
    try:
        os.makedirs(STATE, exist_ok=True)
        with open(os.path.join(STATE, "repo-cache.json"), "w") as f:
            json.dump(cache, f)
    except OSError:
        pass
    return fork == "true", default


def own_repo(owner_repo):
    """自分のリポジトリ(フォーク以外)なら既定ブランチの名前を、違えば None を返す。"""
    if not owner_repo or not OWNER or owner_repo[0] != OWNER:
        return None
    info = repo_info(owner_repo)
    if not info or info[0]:
        return None
    return info[1]


PUSH_FLAGS = {
    "--set-upstream", "--verbose", "--quiet", "--dry-run", "--no-verify", "--verify",
    "--porcelain", "--progress", "--no-progress", "--atomic", "--no-atomic", "--signed",
    "--no-signed", "--no-thin", "--thin", "--ipv4", "--ipv6",
}


def push_arguments(args):
    pos, i, upstream = [], 0, False
    while i < len(args):
        w = args[i]
        if w == "--":
            return pos + args[i + 1:], upstream
        if w in ("-o", "--push-option"):
            i += 1
            if i == len(args):
                return None, False
        elif w in PUSH_FLAGS:
            upstream |= w == "--set-upstream"
        elif re.fullmatch(r"-[uvqn46]+", w):
            upstream |= "u" in w
        elif w.startswith(("--push-option=", "-o")):
            pass
        elif w.startswith("-"):
            return None, False
        else:
            pos.append(w)
        i += 1
    return pos, upstream


def ref_needs_branch(ref):
    return any(re.match(r"^(?:HEAD|@)(?:$|[~^]|@?\{)", end) for end in ref.lstrip("+").split(":"))


def git_push_settings(cwd):
    """push の出し先を変える設定だけを読む。未設定と読み取りエラーを分ける。"""
    keys = r"^(push\.|remote\.|branch\..*\.(remote|pushremote)$|submodule\.recurse$)"
    try:
        result = subprocess.run(["git", "config", "--null", "--get-regexp", keys],
                                cwd=cwd, capture_output=True, text=True, timeout=10)
    except (OSError, UnicodeError, subprocess.TimeoutExpired):
        return None
    if result.returncode == 1 and not result.stdout and not result.stderr:
        return {}
    if result.returncode != 0:
        return None
    settings = {}
    for record in result.stdout.rstrip("\0").split("\0"):
        key, _, value = record.partition("\n")
        settings.setdefault(key, []).append(value)
    return settings


REMOTE_SETTINGS = {"url", "pushurl", "fetch", "gh-resolved", "prune", "tagopt", "promisor",
                   "partialclonefilter", "skipdefaultupdate", "skipfetchall"}
PUSH_SETTINGS = {"push.default", "push.autosetupremote", "push.gpgsign"}


def git_ref_store(cwd):
    location = run(["git", "rev-parse", "--git-common-dir"], cwd)
    return os.path.realpath(os.path.join(cwd or os.getcwd(), location)) if location else None


def literal_branch_name(rest):
    """許可表にあるブランチ作成の形から、新しいブランチ名だけを読む。"""
    sub, *args = rest
    if sub in {"checkout", "switch"}:
        flags = {"-b", "-B"} if sub == "checkout" else {"-c", "-C"}
        if not args or args[0] not in flags:
            return None
        args = args[1:]
    elif sub != "branch":
        return None
    if len(args) not in {1, 2} or any(arg.startswith("-") or has_expansion(arg) or path_pattern(arg) for arg in args):
        return None
    name = args[0]
    return name if name and not name.startswith("refs/") else None


def check_push(rest, cwd, created_branches=None):
    """git push が前もって OK の範囲か。(True/False, 理由)"""
    pos, _ = push_arguments(rest[1:])
    if pos is None:
        return False, "git push のオプションが表にないか値を読めない(force push・削除・一括の push など)"
    current = run(["git", "branch", "--show-current"], cwd) or ""
    settings = git_push_settings(cwd)
    if settings is None:
        return False, "git push のリモート・refspec の設定を読めない"
    remote = pos[0] if pos else "origin"
    if not pos:
        for key in (f"branch.{current}.pushremote", "remote.pushdefault", f"branch.{current}.remote"):
            if key in settings:
                values = settings[key]
                if len(values) != 1 or not values[0] or has_expansion(values[0]):
                    return False, "git push のリモート設定を確かめられない"
                remote = values[0]
                break
    for key in settings:
        group, _, name = key.rpartition(".")
        if (group == f"remote.{remote}" and name not in REMOTE_SETTINGS
                or key.startswith("push.") and key not in PUSH_SETTINGS):
            return False, f"git push の設定 {key} が許可表にない"
    # --get と同じく、設定の優先順に並んだ最後の値が効く。
    if settings.get("push.default", [None])[-1] not in (None, "simple", "current"):
        return False, "git push の push.default が許可表にないか読めない"
    if settings.get("submodule.recurse", ["false"])[-1].lower() not in {"false", "no", "off", "0"}:
        return False, "push の設定 submodule.recurse が表にない形"
    urls = (run(["git", "remote", "get-url", "--push", "--all", "--", remote], cwd) or "").splitlines()
    if len(urls) > 1:
        return False, f"push 先の URL が1つに決まらない({remote})"
    target = repo_of_url(urls[0] if urls else None)
    base = own_repo(target)
    if not base:
        return False, f"push 先 {remote} が自分のリポジトリ(フォーク以外)ではない(または確かめられなかった)"
    pending = created_branches.get(git_ref_store(cwd), ()) if created_branches else ()
    refs = pos[1:] or [current]
    for ref in refs:
        if ref.startswith("+"):
            return False, "force push は前もって OK の範囲の外"
        if any(c in ref for c in "*?["):
            return False, "glob の refspec は前もって OK の範囲の外"
        src, _, dst = ref.partition(":")
        if _ and not src:
            return False, "リモートのブランチの削除は前もって OK の範囲の外"
        if dst.startswith("refs/tags/"):
            return False, "タグの push は前もって OK の範囲の外"
        if src not in {"HEAD", "@"} and (
                not src or src.startswith("refs/") or has_expansion(src)
                or (src not in pending
                    and run(["git", "show-ref", "--verify", "--quiet", f"refs/heads/{src}"], cwd) is None)
                or run(["git", "show-ref", "--verify", "--quiet", f"refs/tags/{src}"], cwd) is not None):
            return False, "push の元が手元のブランチと確かめられない"
        dst = (dst or src)
        if dst in ("HEAD", "@"):
            dst = current
        if dst.startswith("refs/heads/"):
            dst = dst.removeprefix("refs/heads/")
        elif dst.split("/", 1)[0] in {"heads", "tags", "remotes", "refs"}:
            return False, "push 先の refspec をブランチ名として確かめられない"
        if not dst or dst == base:
            return False, f"既定ブランチ({base})への push は前もって OK の範囲の外"
    return True, ""


def repo_of_flag(value):
    """-R/--repo の値([HOST/]OWNER/REPO か URL)を (owner, repo) にする。github.com 以外のホストや読めない形は None。"""
    if "://" in value:
        return repo_of_url(value)
    parts = value.split("/")
    if len(parts) == 3 and parts[0] == "github.com":
        parts = parts[1:]
    return tuple(parts) if len(parts) == 2 and all(parts) else None


def short_value(w):
    """短いオプションに付けた値(`-Xv`・`-X=v`)。pflag は、名前の直後の `=` を1つだけ落とす。"""
    v = w[2:]
    return v[1:] if v.startswith("=") else v


def short_values(words, letter):
    """短いオプションをまとめた語(`-dR x`・`-dRx`)から、letter の値を返す(pflag の読み方)。`-R x` の形も含む。

    どの文字が値を取るかはサブコマンドで違うので見分けず、英字の続くかぎり letter を探す(読み違えても、
    確かめられない値として上げる側に倒れる)。"""
    out = []
    for i, a in enumerate(words):
        if not re.fullmatch(r"-[A-Za-z].*", a, re.S):
            continue
        for j, ch in enumerate(a[1:], 1):
            if ch == letter:
                rest = a[j + 1:]
                out.append((rest[1:] if rest.startswith("=") else rest) if rest else (words[i + 1] if i + 1 < len(words) else ""))
                break
            if not ch.isalpha():
                break
    return out


def flag_repos(words):
    """gh の引数のうち -R/--repo に見えるものの値を、(owner, repo) か None で返す(ほかの引数の値かは見分けない)。"""
    out = []
    for i, a in enumerate(words):
        if a in ("-R", "--repo") and i + 1 < len(words):
            out.append(repo_of_flag(words[i + 1]))
        elif a.startswith("--repo="):
            out.append(repo_of_flag(a.split("=", 1)[1]))
    # -Rx・-dR x のようにまとめた形も(pflag は値を取らない旗のあとの R を読む)
    out += [repo_of_flag(v) for v in short_values([w for w in words if w != "-R"], "R")]
    return out


def all_own(repos):
    """どれも自分のリポジトリ(フォーク以外)か。読めなかったもの(None)があれば、gh api を叩く前に断る。"""
    return None not in repos and all(own_repo(r) for r in repos)


@functools.lru_cache(maxsize=None)
def default_repos(cwd):
    """-R が無いときに gh が出し先にしうるリポジトリ(すべてのリモートと gh repo set-default の値)。

    gh は origin のほかに upstream のリモートや set-default の値を選ぶことがあるので、どれを選ばれても
    よいかを見るために全部返す。GH_REPO・GH_HOST が効いているときと、リモートを読めないときは [None]。
    """
    if os.environ.get("GH_REPO") or os.environ.get("GH_HOST"):
        return (None,)
    out = run(["git", "remote", "-v"], cwd)
    if not out:
        return (None,)
    repos = {repo_of_url(line.split()[1]) for line in out.splitlines() if len(line.split()) > 1}
    for line in (run(["git", "config", "--get-regexp", r"^remote\..*\.gh-resolved$"], cwd) or "").splitlines():
        value = line.split(None, 1)[1] if " " in line else ""
        if value != "base":
            repos.add(repo_of_flag(value))
    return tuple(repos)


def develop_lists(words):
    """gh issue develop が一覧だけを出すか(pflag と同じく、--list=false などは一覧でなく、値を取るオプションの値の -l は旗でない)。"""
    listing, skip = False, False
    for w in words:
        if skip:
            skip = False
        elif w in ("-n", "--name", "-b", "--base", "--branch-repo", "-R", "--repo"):
            skip = True
        elif w in ("-l", "--list"):
            listing = True
        elif w.startswith("--list="):
            listing = w.split("=", 1)[1].lower() in ("true", "1", "t")
    return listing


def check_pr_create(words, cwd):
    # 引数を全部は読まないので、-R に見えるものがタイトルなどの値だったときに備え、既定のリポジトリも見る
    if not all_own(flag_repos(words) + list(default_repos(cwd))):
        return False, "PR の出し先が自分のリポジトリ(フォーク以外)ではない(または確かめられなかった)"
    return True, ""


# マージ予約のラベル。付けると、レビューのボットの判定を待たずに自動マージに乗りうるので、マージと同じ柵に入れる。
MERGE_LABEL = "マージ予約"
# ラベルを付ける gh のオプション(pr create・issue create の -l/--label、pr edit・issue edit の --add-label)。
LABEL_OPTS = ("--add-label", "--label", "-l")


def label_values(words):
    """gh の引数のうち、ラベルを付けるオプションの値を返す(--label=x・-lx の形も読む)。"""
    out = []
    for i, a in enumerate(words):
        for opt in LABEL_OPTS:
            if a == opt and i + 1 < len(words):
                out.append(words[i + 1])
            elif a.startswith(opt + "=") and opt.startswith("--"):
                out.append(a[len(opt):].lstrip("="))
    # -lx・-dl x のようにまとめた形も
    out += short_values([w for w in words if w != "-l"], "l")
    return out


ASSIGN_COPILOT_WHY = "Copilot を担当者にすると、Copilot のエージェントがそのリポジトリに PR を立てる(出し先を確かめない)"
# 担当者を付けるオプション。Copilot に割り当てると、Copilot のエージェントがそのリポジトリに PR を立てる
ASSIGNEE_OPTS = ("-a", "--assignee", "--add-assignee")


def assigns_copilot(words):
    """Copilot を担当者にするか、担当者を確かめられない(変数・コマンド置換)か。"""
    out = []
    for i, a in enumerate(words):
        for opt in ASSIGNEE_OPTS:
            if a == opt and i + 1 < len(words):
                out.append(words[i + 1])
            elif a.startswith(opt + "=") and opt.startswith("--"):
                out.append(a[len(opt):].lstrip("="))
    out += short_values([w for w in words if w != "-a"], "a")
    return any("copilot" in v.lower() or "$" in v or "`" in v for v in out)


# 語の中のマージ予約(`labels[]=マージ予約`・`"マージ予約"` など)。`マージ予約候補` のような別のラベルには当てない。
MERGE_LABEL_RE = re.compile(r"(?:^|[\s=,\[\]\"':])" + MERGE_LABEL + r"(?:$|[\s,\[\]\"'}])")


def adds_merge_label(words):
    """マージ予約を付けるか、付けるラベルを確かめられない(変数・コマンド置換)か。ラベルはカンマで分けて比べる。"""
    def names(v):  # pflag の StringSlice と同じく CSV として読む(`"マージ予約"` も マージ予約)
        try:
            return [x.strip() for row in csv.reader([v]) for x in row]
        except csv.Error:
            return [v]
    # 改行を含む値は、gh(Go の csv)が最初のレコードだけを読むので、確かめられないものとして当てる
    return any(MERGE_LABEL in names(v) or MERGE_LABEL in v.split(",") or "$" in v or "`" in v
               or "\n" in v or "\r" in v or ('"' in v and MERGE_LABEL in v) for v in label_values(words))


# gh api のオプションのうち値を取るもの。
GH_API_VALUES = {"-X", "--method", "-H", "--header", "-f", "--raw-field", "-F", "--field", "--input", "-q", "--jq",
                 "-t", "--template", "--cache", "--hostname", "-p", "--preview"}
# graphql のミューテーションのうち、マージするもの(断る)と、ref・コミット・ラベルを書き換えるもの(上げる)。
GRAPHQL_MERGE = re.compile(r"\b(?:mergePullRequest|enablePullRequestAutoMerge|enqueuePullRequest|mergeBranch)\b")
GRAPHQL_FENCED = re.compile(r"\b(?:updateRefs?|createRef|deleteRef|createCommitOnBranch|addLabelsToLabelable"
                            r"|createPullRequest|revertPullRequest|createLinkedBranch|cloneTemplateRepository|startRepositoryMigration|startOrganizationMigration|createDeployment|replaceActorsForAssignable|addAssigneesToAssignable"
                            r"|assigneeIds|labelIds|updatePullRequestBranch|createLabel|updateLabel)\b")
GRAPHQL_REOPEN = re.compile(r"\b(?:reopenPullRequest|reopenIssue)\b")


# gh api のオプションのうち値を取らないもの。表のどちらにも無いオプションや、まとめた短いオプション(`-iq .x`)は、
# どれが叩く先か・メソッドかを読み違えうるので上げる。
GH_API_FLAGS = {"-i", "--include", "--paginate", "--silent", "--slurp", "--verbose", "-h", "--help"}


def api_unreadable(words):
    """gh api の引数を、pflag と同じに読めないか(表に無いオプション、値を取らない旗から始まるまとめた形、
    -X/--method が2つ以上)。"""
    i, methods = gh_sub_at(words)[0] + 1, 0
    while i < len(words):
        w = words[i]
        if w == "--":
            break
        if not w.startswith("-") or w == "-":
            i += 1
            continue
        if w.startswith("--"):
            name = w.split("=", 1)[0]
            if name not in GH_API_VALUES and name not in GH_API_FLAGS:
                return True
            methods += name == "--method"
            i += 2 if name in GH_API_VALUES and "=" not in w else 1
            continue
        name = w[:2]
        if name not in GH_API_VALUES and (name not in GH_API_FLAGS or len(w) > 2):
            return True  # -iq .x のように、値を取らない旗から始まるまとめた形も
        methods += name == "-X"
        i += 2 if name in GH_API_VALUES and len(w) == 2 else 1
    return methods > 1


def api_option_values(words):
    """gh api のオプションを pflag と同じに読み、(名前, 値, 値の語の位置) を返す。
    値を取るオプションの値(`-p --method=GET` の `--method=GET`)は、オプションとして読まない。"""
    out, i = [], gh_sub_at(words)[0] + 1
    while i < len(words):
        w = words[i]
        if w == "--":
            break
        if not w.startswith("-") or w == "-":
            i += 1
            continue
        if w.startswith("--"):
            name, eq, value = w.partition("=")
        else:
            name, value, eq = w[:2], short_value(w), w[2:]
        if name in GH_API_VALUES and not eq:
            value = words[i + 1] if i + 1 < len(words) else ""
            i += 1
        out.append((name, value if name in GH_API_VALUES else None, i))
        i += 1
    return out


def api_options(words):
    return [(name, value) for name, value, _ in api_option_values(words)]


def api_method(words):
    """gh api の HTTP のメソッド(-X/--method。無ければ -f/-F/--field/--raw-field/--input があると POST、なければ GET)。"""
    opts = api_options(words)
    methods = [v for n, v in opts if n in ("-X", "--method")]
    if methods:
        return methods[-1].upper()  # pflag は最後の値を採る
    writes = any(n in ("-f", "-F", "--field", "--raw-field", "--input") for n, _ in opts)
    return "POST" if writes else "GET"


def possible_review_method(method):
    return method == "POST" or not re.fullmatch(r"[A-Z]+", method)


def api_endpoint(words):
    """gh api の叩く先(api のあとの最初の位置引数)。無ければ空。"""
    i = gh_sub_at(words)[0] + 1
    while i < len(words):
        w = words[i]
        if w == "--":
            return words[i + 1] if i + 1 < len(words) else ""
        if not w.startswith("-") or w == "-":
            return w
        attached = ("=" in w) if w.startswith("--") else len(w) > 2
        name = w.split("=", 1)[0] if w.startswith("--") else w[:2]
        i += 2 if name in GH_API_VALUES and not attached else 1
    return ""


def hidden_body(words):
    """gh api が本文をファイルや標準入力から読むか(--input、-F key=@file)。"""
    return any(name == "--input" or (name in ("-F", "--field") and re.match(r"[^=]*=@", value))
               for name, value in api_options(words))


def opaque_query(words):
    """graphql の query の値に、本文そのもの(波括弧)が見えないか。"""
    queries = [value[6:] for name, value in api_options(words) if query_field(name, value)]
    return not queries or any("{" not in value or value.lstrip().startswith(("$", "`")) for value in queries)


def query_field(name, value):
    return name in ("-f", "-F", "--field", "--raw-field") and value.startswith("query=")


MERGE_NEVER = "エージェントはマージしない。マージ予約からの自動マージに任せる"
MERGE_LABEL_WHY = f"{MERGE_LABEL} のラベルを付けるのは、マージと同じくそのたびに OK が要る(付けるラベルを確かめられないときも)"


GRAPHQL_REVIEW = re.compile(r"\b(?:addPullRequestReview|submitPullRequestReview)\b")
REST_REVIEW = re.compile(r"/pulls/[^/]+/reviews(?:/[^/]+/events)?")
REST_REOPEN = re.compile(r"/(?:pulls|issues)/[^/]+")


def api_repos(owner, repo, cwd):
    if (owner, repo) == ("{owner}", "{repo}"):
        return default_repos(cwd)
    if "{" in owner + repo or "$" in owner + repo or chr(96) in owner + repo:
        return (None,)  # ID・置き換えと実名を混ぜたもの・展開は読めない
    return ((owner, repo),)


def approving_graphql(words):
    text = " ".join(words)
    return bool(re.search(r"\bAPPROVE\b", text, re.I)) or hidden_body(words) or hidden_keys(words) or any(
        name in ("-f", "-F", "--field", "--raw-field") and any(c in value for c in "$`@")
        for name, value in api_options(words))


def approving_rest(words, endpoint):
    """レビューのイベントを、本文などの自由記述と区別する。"""
    return "?" in endpoint.split("#", 1)[0] or hidden_body(words) or hidden_keys(words) or any(
        name in ("-f", "-F", "--field", "--raw-field") and value.startswith("event=")
        and (value[6:].upper() == "APPROVE" or has_expansion(value[6:]) or "@" in value[6:])
        for name, value in api_options(words))


def reopening_rest(words):
    if hidden_body(words) or hidden_keys(words):
        return True
    for name, value in api_options(words):
        if name in ("-f", "-F", "--field", "--raw-field") and value.startswith("state="):
            state = value[6:]
            if state.lower() == "open" or state.startswith("@") or has_expansion(state):
                return True
    return False


def graphql_reopen_reason(words):
    """再開する mutation と、入力から再開かどうかを確かめられない mutation の理由を返す。"""
    reopen = "gh api graphql で再開する PR・issue のリポジトリを確かめられない"
    variable_argument = False
    for name, value in api_options(words):
        if not query_field(name, value):
            continue
        query = value.partition("=")[2]
        if GRAPHQL_REOPEN.search(query):
            return reopen
        tokens = re.findall(r'"""[\s\S]*?"""|"(?:[^"\\]|\\.)*"|#[^\r\n]*|[_A-Za-z][_A-Za-z0-9]*|[^\s,]', query)
        tokens = [token for token in tokens if not token.startswith("#")]
        depth = 0
        arguments = 0
        mutation = False
        operation_start = True
        in_selection = False
        for i, token in enumerate(tokens):
            if operation_start:
                mutation = token == "mutation"
                operation_start = False
                in_selection = False
            if token == "{" and depth == 0:
                in_selection = True
            if mutation and token == "state" and tokens[i + 1:i + 2] == [":"]:
                value_token = tokens[i + 2] if i + 2 < len(tokens) else ""
                if not value_token or has_expansion(value_token) or value_token.strip('"').upper() == "OPEN":
                    return reopen
            if (mutation and in_selection and arguments > 0 and token == "$"
                    and i + 1 < len(tokens) and re.fullmatch(r"[_A-Za-z]\w*", tokens[i + 1])):
                variable_argument = True
            depth += {"{": 1, "(": 1, "}": -1, ")": -1}.get(token, 0)
            arguments += {"(": 1, ")": -1}.get(token, 0)
            if token == "}" and depth == 0:
                operation_start = True
    return "gh api graphql の mutation の変数引数の中身を確かめられない" if variable_argument else ""


def api_route(endpoint):
    route = re.sub(r"^https://api\.github\.com/", "", endpoint, flags=re.I).lstrip("/")
    return re.split(r"[?#]", route, maxsplit=1)[0].rstrip("/")


def graphql_route(route):
    return bool(re.search(r"(?:^|/)graphql$", route, re.I))


REST_REPO_PATH = re.compile(r"(?:^|/)(repos/[^/]+/[^/]+|repositories/\d+)(/.*)$", re.I)


def rest_control_tail(tail):
    """ファイルや ref の名前を端点の綴りの判定から外す。"""
    return re.sub(r"^(/contents|/git/refs?)/.*$", r"\1", tail)


def unreadable_rest_route(route):
    if re.search(r"%|(?:^|/)\.\.?(?:/|$)", route):
        return True
    if not (match := REST_REPO_PATH.search(route)):
        return False
    tail = rest_control_tail(match[2])
    return (match[1].partition("/")[0] not in {"repos", "repositories"}
            or tail != tail.lower() or not readable_tail(tail))


def possible_rest_review(route):
    match = REST_REPO_PATH.search(route)
    if match and rest_control_tail(match[2]) != match[2]:
        return has_expansion(route) or unreadable_rest_route(route)
    if re.search(r"(?:^|/)reviews(?:/|$)", route, re.I):
        return True
    # issue・PR の番号だけが動く場合は、後ろの固定された操作(comments など)を読む。
    if has_expansion(route):
        route = re.sub(r"^(repos/[^/$`]+/[^/$`]+/(?:issues|pulls)/)[^/]+", r"\g<1>1", route, flags=re.I)
    return has_expansion(route) or unreadable_rest_route(route)


def check_api(words, cwd, unsafe_env=False):
    """gh api の端点・HTTP メソッド・本文から、(判定, 理由)を返す。"""
    text = " ".join(words)
    endpoint = api_endpoint(words)
    method = api_method(words)
    # 叩く先は、前の / と https://api.github.com/ を外し、? のあとを落として読む(大文字・小文字は gh のとおり区別しない)
    ep = api_route(endpoint)
    other_host = "://" in ep
    unknown_endpoint = has_expansion(endpoint) or bool(re.search(r"%|\.\.|\\|\s|[*\[]", ep))
    ep = re.sub(r"/+", "/", ep).rstrip("/")
    graphql = ep.lower() == "graphql"
    hosts = [v for n, v in api_options(words) if n == "--hostname"]
    # 承認は出し先を読めない場合も never。ホスト・オプションなどの一般判定より先に見る。
    if graphql_route(ep):
        if hidden_body(words) or opaque_query(words):
            return "never", GRAPHQL_UNKNOWN
        if GRAPHQL_REVIEW.search(text) and approving_graphql(words):
            return "never", APPROVE_NEVER
    repo_path = re.sub(r"^repositories/(\d+)", r"repos/{id}/\1", ep, flags=re.I)
    repo_match = re.fullmatch(r"(?:[a-z]+://[^/]+/)?repos/([^/]+)/([^/]+)(/.*)?", repo_path, re.I)
    review_endpoint = repo_match and REST_REVIEW.fullmatch((repo_match[3] or "").lower())
    if possible_review_method(method) and possible_rest_review(ep) and approving_rest(words, endpoint):
        if (unsafe_env or unknown_endpoint or unreadable_rest_route(ep) or other_host
                or any(v.lower() != "github.com" for v in hosts)
                or not review_endpoint or not all_own(api_repos(repo_match[1], repo_match[2], cwd))):
            return "never", APPROVE_NEVER
    if api_unreadable(words):
        return "ask-up", "gh api の引数を読み違えうる(表に無いオプション、まとめた短いオプション、-X が2つ以上)"
    # gh は叩く先と -F の値の {branch}・:branch を今のブランチ名で埋める。
    if not graphql and re.search(r"(?:^|/)(?:graphql|repos|repositories)(?![A-Za-z0-9])", ep.lower()) \
            and not re.match(r"(?:repos|repositories)/", ep.lower()):
        # `graphql.json`・`graphql_`・`v3/graphql`・`api/graphql`・`v3/repos/…` は、サーバーが同じ端点と読むかを確かめられない
        return "ask-up", "gh api の叩く先が graphql・repos/ の綴りと違う(前に段がある・後ろに字が続く)ので、柵の端点かを確かめられない"
    if (method != "GET" or graphql) and re.search(r"\{branch\}|:branch(?![0-9A-Za-z_])", text):
        return "ask-up", "gh api の {branch} は gh が今のブランチの名前で埋めるので、書き込み先や値を確かめられない"
    if method != "GET" and re.search(r"(?:^|/)\.\.?(?:/|$)", ep):
        return "ask-up", "gh api の書き込み先に . や .. の段があり、サーバーがそろえた先を確かめられない(./graphql も)"
    if graphql:
        if GRAPHQL_MERGE.search(text):
            return "never", MERGE_NEVER
        if reason := graphql_reopen_reason(words):
            return "ask-up", reason
        if GRAPHQL_FENCED.search(text):
            return "ask-up", "gh api graphql での ref・コミット・ラベルの書き換えは、既定ブランチや force かを確かめられない"
        return "ok", ""
    if method == "GET":
        return "ok", ""
    if any((v or "").lower() != "github.com" for v in hosts):
        return "ask-up", "gh api の --hostname がほかのホストを指すので、書き込み先のリポジトリを確かめられない"
    if unknown_endpoint or other_host or (not review_endpoint and "?" in endpoint):
        return "ask-up", "gh api の書き込み先を確かめられない(変数・ほかのホスト・エンコードや .. を含む先)"
    # repositories/<id>/… は repos/<o>/<r>/… と同じ先(owner/repo は ID からは確かめられない)。パスの語は大文字・小文字をそろえる
    ep = repo_path
    m = re.fullmatch(r"repos/([^/]+)/([^/]+)(/.*)?", ep, re.I)
    if m:
        m = re.fullmatch(r"repos/([^/]+)/([^/]+)(/.*)?", "repos/" + m.group(1) + "/" + m.group(2) + (m.group(3) or "").lower())
    if re.search(r"(?:^|/)codespaces(?:/|$)", ep.lower()):
        return "ask-up", "gh api の codespaces への書き込みは、codespace の中でコマンドを流しうる(gh codespace と同じ)"
    if not m:
        return "ok", ""
    owner, repo, tail = m.group(1), m.group(2), m.group(3) or ""
    if re.match(r"/pulls/[^/]+/merge", tail) or tail.startswith("/merges"):
        return "never", MERGE_NEVER
    if not readable_tail(tail):
        return "ask-up", "gh api の書き込み先の段に . や ; などの字、または柵の端点の名前に字が続く段があり、柵の端点と同じかを確かめられない"
    if tail == "/merge-upstream":
        return "ask-up", "gh api の merge-upstream は既定ブランチを書き換える"
    if re.match(r"/git/refs?(?:/|$)", tail) or tail.startswith("/contents/"):
        return "ask-up", "gh api での ref・ファイルの書き換えは push と同じ(既定ブランチや force かを確かめられない)"
    if re.search(r"/autofix/commits$", tail):
        return "ask-up", "gh api の code scanning の autofix のコミットは、target_ref のブランチ(既定ブランチのこともある)に書き込む(push と同じ)"
    if tail in ("/generate", "/transfer") or (tail == "/forks" and ("organization" in text or hidden_keys(words) or hidden_body(words))):
        return "ask-up", "gh api の generate・transfer・organization 付きの forks は、ブランチをほかの名前空間のリポジトリに写す(他人の名前空間への push と同じ)"
    if tail == "/deployments":
        return "ask-up", "gh api の deployments は、既定の auto_merge で既定ブランチを頼んだ ref にマージしてコミットする(update-branch と同じ)"
    if re.fullmatch(r"/pulls/[^/]+/update-branch", tail):
        return "ask-up", "gh api の update-branch は PR の head のブランチ(他人のフォークのこともある)に書き込む(push と同じ)"
    if method in ("PATCH", "POST") and REST_REOPEN.fullmatch(tail) and reopening_rest(words):
        if not all_own(api_repos(owner, repo, cwd)):
            return "ask-up", REOPEN_WHY
    if tail == "/pulls" and method == "POST" and not all_own(api_repos(owner, repo, cwd)):
        return "ask-up", "PR の出し先が自分のリポジトリ(フォーク以外)ではない(または確かめられなかった)"
    if tail.startswith("/labels") and (MERGE_LABEL in text or "$" in text or "`" in text or hidden_body(words)):
        return "ask-up", f"{MERGE_LABEL} という名前のラベルを作る・名前を変えると、そのラベルの PR が自動マージに乗る"
    labels = re.fullmatch(r"/issues/[^/]+/labels(?:/.*)?", tail)
    # PATCH の labels でも付けられる(PR も issue の番号で引ける)。POST /issues で作った issue も、
    # POST /pulls の issue=<n> で PR に変えられる
    issue = re.fullmatch(r"/issues(?:/[^/]+)?", tail)
    if (labels or issue) and (MERGE_LABEL_RE.search(text) or hidden_body(words) or hidden_keys(words)
                              or ((labels or "labels" in text) and ("$" in text or "`" in text))):
        return "ask-up", MERGE_LABEL_WHY
    # Copilot を担当者にすると、Copilot のエージェントがそのリポジトリに PR を立てる
    assignees = re.fullmatch(r"/issues/[^/]+/assignees", tail)
    if (assignees or issue) and ("copilot" in text.lower() or hidden_body(words) or hidden_keys(words)
                                 or ((assignees or "assignee" in text) and ("$" in text or "`" in text))):
        return "ask-up", ASSIGN_COPILOT_WHY
    # 既定ブランチの付け替え(作業ブランチを既定にでき、既定への push と同じ)
    if (not tail and ("default_branch" in text or hidden_keys(words) or hidden_body(words))) \
            or re.fullmatch(r"/branches/.+/rename", tail):  # ブランチの名前は / を含みうる(`release/main`)
        return "ask-up", "既定ブランチの付け替え・名前の変更は、既定ブランチへの push と同じ"
    return "ok", ""


# 柵の端点の段の名前。この名前で始まって別の字が続く段(`pulls_`・`merge-upstream-x`・`refs-`)は読めないと見る
FENCE_SEGMENTS = ("pulls", "merge", "merges", "merge-upstream", "git", "refs", "ref", "update-branch", "issues", "labels",
                  "assignees", "branches", "rename")


def readable_tail(tail):
    """repos/<o>/<r> の後ろの段が読める形か。ラベル・ファイル・ref の名前は値として扱い、
    端点の段は [A-Za-z0-9_-]+ に限る。柵の端点の名前で始まる段はその名前ちょうど。"""
    segs = rest_control_tail(tail).split("/")[1:]
    for i, seg in enumerate(segs):
        if i and segs[i - 1] == "labels":
            continue  # ラベルの名前(`labels/bug.fix`)
        if seg == "contents":
            return True  # contents の後ろはファイルのパス(書き込みは下で上げる)
        if not re.fullmatch(r"[A-Za-z0-9_-]+", seg):
            return False
        if any(seg.startswith(n) and seg not in FENCE_SEGMENTS for n in FENCE_SEGMENTS):
            return False
    return True


def hidden_keys(words):
    """gh api のフィールドの名前(`-f key=value` の key)が、変数などで見えないか(`-f "l$K"`)。"""
    for name, value in api_options(words):
        if name in ("-f", "-F", "--field", "--raw-field") and value is not None:
            key = value.split("=", 1)[0] if "=" in value else value
            if "=" not in value or "$" in key or "`" in key:
                return True
    return False


# gh の組み込みのコマンド(と、gh が最初から持つ別名)。これに無い語は gh alias や拡張で、流すコマンドを
# 確かめられない(別名で gh pr merge を流せる)。読むだけかどうかは、ここでは見ない。
GH_COMMANDS = {
    "accessibility", "a11y", "agent-task", "alias", "api", "attestation", "auth", "browse", "cache",
    "codespace", "cs", "completion", "config", "copilot", "extension", "extensions", "ext", "gist", "gpg-key",
    "help", "issue", "label", "licenses", "org", "pr", "preview", "project", "release", "repo", "ruleset", "rs",
    "run", "search", "secret", "ssh-key", "status", "variable", "version", "workflow",
}
# gh 2.106.0 のヘルプに載っている組み込みサブコマンド。
GH_SUBCOMMANDS = {cmd: set(subs.split()) for cmd, subs in {
    "agent-task": "create list view",
    "alias": "delete import list set",
    "attestation": "download trusted-root verify",
    "auth": "login logout refresh setup-git status switch token",
    "cache": "delete list",
    "codespace": "code cp create delete edit jupyter list logs ports rebuild ssh stop view",
    "config": "clear-cache get list set",
    "extension": "browse create exec install list remove search upgrade",
    "gist": "clone create delete edit list rename view",
    "gpg-key": "add delete list",
    "issue": "create list status artifact close comment delete develop edit lock pin reopen transfer unlock unpin view",
    "label": "clone create delete edit list",
    "org": "list",
    "pr": "create list status checkout checks close comment diff edit lock merge ready reopen revert review unlock update-branch view",
    "preview": "prompter",
    "project": "close copy create delete edit field-create field-delete field-list item-add item-archive "
               "item-create item-delete item-edit item-list link list mark-template unlink view",
    "release": "create list delete delete-asset download edit upload verify verify-asset view",
    "repo": "create list archive autolink clone delete deploy-key edit fork gitignore license read-dir read-file "
            "rename set-default sync unarchive view",
    "ruleset": "check list view",
    "run": "cancel delete download list rerun view watch",
    "search": "code commits issues prs repos",
    "secret": "delete list set",
    "ssh-key": "add delete list",
    "variable": "delete get list set",
    "workflow": "disable enable list run view",
}.items()}
GH_GROUP_ALIASES = {"a11y": "accessibility", "cs": "codespace", "ext": "extension", "extensions": "extension", "rs": "ruleset"}
GH_SUB_ALIASES = {
    **{(cmd, "ls"): (cmd, "list") for cmd in (
        "alias", "cache", "codespace", "config", "extension", "gist", "gpg-key", "issue", "label",
        "org", "pr", "project", "release", "repo", "ruleset", "run", "secret", "ssh-key", "variable", "workflow")},
    **{(cmd, "new"): (cmd, "create") for cmd in ("gist", "issue", "pr", "release", "repo")},
    **{(cmd, "remove"): (cmd, "delete") for cmd in ("secret", "variable")},
    ("extension", "uninstall"): ("extension", "remove"),
    ("pr", "co"): ("pr", "checkout"),
}


def canonical_gh(sub):
    if not sub:
        return sub
    sub = (GH_GROUP_ALIASES.get(sub[0], sub[0]),) + sub[1:]
    return GH_SUB_ALIASES.get(sub, sub)


# 取り返しのつかない gh のサブコマンド(マージのほか)。
GH_FENCED = {
    ("repo", "sync"): "gh repo sync は既定ブランチを書き換える(既定ブランチへの push と同じ)",
    ("config", "set"): "gh config set は gh が流すコマンド(browser・editor・pager など)を変えうる",
    ("alias", "set"): "gh alias set は gh のコマンドの意味を変える(別名で gh pr merge を流せる)",
    ("alias", "import"): "gh alias import は gh のコマンドの意味を変える(別名で gh pr merge を流せる)",
    ("extension", "exec"): "gh extension exec は拡張を流すので、流すコマンドを確かめられない",
    # PR の head のブランチ(他人のフォークのこともある)にマージコミットを書く。head のリポジトリはコマンドから分からない
    ("pr", "update-branch"): "gh pr update-branch は PR の head のブランチ(他人のフォークのこともある)に書き込む(push と同じ)",
    # PR を立てる先を、元の PR(番号・URL・ブランチ)のリポジトリから決めるので、pr create のようには確かめない
    ("pr", "revert"): "gh pr revert は元の PR のリポジトリに revert の PR を立てる(出し先を確かめられない)",
}
# ラベルを付けられる gh のサブコマンド。
GH_LABELS = {("pr", "create"), ("pr", "edit"), ("issue", "create"), ("issue", "edit")}


# シェルそのもの。-c もスクリプトの引数も無ければ、標準入力のコマンドを流す。
SHELL_NAMES = ("bash", "sh", "zsh", "dash", "ksh", "fish")
# シェルと、シェルのコマンドを引数で受け取る入口。
SHELLS = SHELL_NAMES + ("eval", "xargs", "sudo", "exec", "watch", "parallel", "ssh", "source", ".")
COMMAND_RUNNERS = set(SHELLS) | set(WRAPPERS) | {launcher[0] for launcher in LAUNCHERS} | set("""
    __wrapped__ fd sudo doas su nohup setsid stdbuf unbuffer chronic flock entr script caffeinate
    arch ionice taskset chrt systemd-run xvfb-run watchexec busybox toybox
""".split())
SHELL_LONG_FLAGS = {"--norc", "--noprofile", "--login", "--posix", "--noediting"}
SHELL_LONG_VALUES = {"--rcfile", "--init-file"}
SHELL_SHORT_FLAGS = set("abcefhiklmnoprstuvxBCEHOPT")


def shell_invocation(args):
    """シェルの入力の種類、-c の文字列、起動ファイルに影響するオプションを返す。"""
    command = stdin = startup = False
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--":
            i += 1
            break
        if arg in SHELL_LONG_FLAGS:
            startup |= arg == "--login"
            i += 1
            continue
        if arg in SHELL_LONG_VALUES:
            if i + 1 >= len(args) or not args[i + 1]:
                return "unknown", None, startup
            startup = True
            i += 2
            continue
        if arg == "-" or not arg.startswith(("-", "+")):
            break
        if not re.fullmatch(r"[-+][A-Za-z]+", arg):
            return "unknown", None, startup
        flags = arg[1:]
        if not set(flags) <= SHELL_SHORT_FLAGS:
            return "unknown", None, startup
        command |= "c" in flags
        startup |= arg.startswith("-") and any(flag in flags for flag in "il")
        if "s" in flags:
            stdin = arg.startswith("-")
        for _ in range(flags.count("o") + flags.count("O")):
            i += 1
            if i >= len(args) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", args[i]):
                return "unknown", None, startup
        i += 1
    if command:
        return ("command", args[i], startup) if i < len(args) else ("unknown", None, startup)
    if stdin or i == len(args):
        return "stdin", None, startup
    script = args[i]
    if has_expansion(script) or path_pattern(script) or script.startswith("~"):
        return "unknown", None, startup
    if not script or script == "-" or script.startswith(("/dev/", "/proc/")):
        return "stdin", None, startup
    return "script", None, startup


def printed_shell_input(words, expanded):
    """表にある echo・printf の出力だけを字面から読む。"""
    head, *args = words
    if expanded or words.wrapped or words.via or words.grouped or words.redirects:
        return None
    if head == "echo":
        while args and re.fullmatch(r"-n+", args[0]):
            args = args[1:]
        if (args and re.fullmatch(r"-[neE]+", args[0])) or any("\\" in arg for arg in args):
            return None
        return " ".join(args)
    if head == "printf" and len(args) == 2 and args[0] in {r"%s\n", "%s\n"} and "\\" not in args[1]:
        return args[1] + "\n"
    return None


def shell_payloads(words):
    """シェルがコマンドとして読む引数だけを返す。スクリプトファイルとその引数は対象外。"""
    head = os.path.basename(words[0])
    args = words[1:]
    if head == "eval":
        return [" ".join(args[1:] if args[:1] == ["--"] else args)]
    if head == "trap":
        args = args[1:] if args[:1] == ["--"] else args
        return args[:1] if args and not args[0].startswith("-") else []
    if head in {"ssh", "watch"}:
        return [arg for arg in args if not arg.startswith("-")]
    if head in SHELL_NAMES:
        mode, payload, _ = shell_invocation(args)
        if mode == "command":
            return [payload]
    return []


def shell_has_command(words):
    return os.path.basename(words[0]) in SHELL_NAMES and shell_invocation(words[1:])[0] == "command"


def uncertain_shell_payload(text):
    return has_expansion(text) and (mentions_git_gh(text) or any(
        uncertain_command_name(words[0]) for words in segments(text) or []))


def uncertain_command_name(word):
    head = os.path.basename(word)
    return has_expansion(head) or (head in GIT_GH_NAMES and has_expansion(word))


def runs_git_gh(words):
    head = os.path.basename(words[0])
    return head in GIT_GH_NAMES | {"__wrapped__"} or opaque_git_gh(words)


XARGS_FLAGS = set("-0 -o -p -r -t -x --null --open-tty --interactive --no-run-if-empty --verbose --exit".split())
XARGS_VALUES = set("-a -d -E -I -L -n -P -R -S -s --arg-file --delimiter --eof --replace --max-lines "
                   "--max-args --max-procs --max-chars --process-slot-var".split())
FIND_EXEC = {"-exec", "-execdir", "-ok", "-okdir"}
FD_FLAGS = set("-H -I -u -s -i -g -F -L -p -0 --hidden --no-ignore --no-ignore-vcs --unrestricted "
               "--case-sensitive --ignore-case --glob --fixed-strings --follow --full-path --print0".split())
FD_VALUES = set("-d -t -e -E -j -S --max-depth --min-depth --exact-depth --type --extension --exclude "
                "--threads --size --search-path --base-directory --color --changed-within --changed-before".split())


def read_only_wrapped(words):
    """実行するコマンドの位置が分かり、すべて読み取り専用なら True。"""
    head, *args = words
    head = os.path.basename(head)
    if head == "find":
        commands = []
        i = 0
        while i < len(args):
            if args[i] not in FIND_EXEC:
                i += 1
                continue
            end = i + 1
            while end < len(args) and args[end] not in {";", "+"}:
                end += 1
            commands.append(args[i + 1:end])
            i = end + 1
    elif head == "fd":
        commands = []
        i = 0
        while i < len(args):
            arg = args[i]
            if arg in {"-x", "-X", "--exec", "--exec-batch"}:
                commands.append(args[i + 1:])
                break
            name, eq, _ = arg.partition("=")
            if name in FD_VALUES:
                i += not eq
            elif len(arg) > 2 and arg[:2] in FD_VALUES:
                pass
            elif arg.startswith("-") and arg not in FD_FLAGS:
                return False  # オプションの値と実行の指定を読み違えない。
            i += 1
    elif head == "xargs":
        i = 0
        while i < len(args) and args[i].startswith("-"):
            opt = args[i]
            name, eq, _ = opt.partition("=")
            i += 1
            if opt == "--":
                break
            if name in XARGS_VALUES:
                i += not eq
            elif len(opt) > 2 and opt[:2] in XARGS_VALUES:
                continue
            elif opt not in XARGS_FLAGS:
                return False
        commands = [args[i:]]
    elif head in {"sudo", "doas", "exec"}:
        commands = [args[1:] if args[:1] == ["--"] else args]
    else:
        return False
    return bool(commands) and all(
        cmd and os.path.basename(cmd[0]) in READ_ONLY_COMMANDS and reads_or_reports(os.path.basename(cmd[0]), cmd[1:])
        for cmd in commands)


def opaque_git_gh(words):
    """包みを外したあとにも、実行されうる git・gh が引数に残る区切り。"""
    head = os.path.basename(words[0])
    args = words[1:]
    if head not in COMMAND_RUNNERS and (head not in {"find", "rg"} or reads_or_reports(head, args)):
        return False
    if read_only_wrapped(words):
        return any(os.path.basename(arg) in GIT_GH_NAMES for arg in args)
    if mentions_git_gh(" ".join(args)):
        return True
    # 字面で特定できるスクリプトの中身と、その引数だけの展開は対象外。
    return any(map(has_expansion, args)) and not (
        head in SHELL_NAMES and shell_invocation(args)[0] in {"command", "script"})


def gh_sub_at(words):
    """gh の大域オプション(-R など)を外して、サブコマンドの2語の位置(words の添字)を返す。"""
    out = []
    i = 1
    while i < len(words) and len(out) < 2:
        if words[i] in ("-R", "--repo"):
            i += 2
            continue
        if words[i] and not words[i].startswith("-"):  # cobra は空の語を飛ばす(`gh pr "" merge` は pr merge)
            out.append(i)
            if len(out) == 1 and GH_GROUP_ALIASES.get(words[i], words[i]) not in GH_SUBCOMMANDS:
                break
        i += 1
    return out


def gh_sub_unreadable(words):
    """サブコマンドの2語の前に、-R/--repo のほかのオプションがあるか。cobra は知らないオプションの次の語を値として
    飛ばすので(`gh pr -b x merge 3` は pr merge)、hook の読む2語と gh の流すコマンドがずれうる。"""
    sub = gh_sub_at(words)
    end = sub[-1] if sub else len(words)
    i = 1
    while i < end:
        w = words[i]
        if w in ("-R", "--repo"):
            i += 2
            continue
        if w.startswith("-") and not (w.startswith("--repo=") or (w.startswith("-R") and not w.startswith("--"))) \
                and w not in ("--help", "-h", "--version"):
            return True
        i += 1
    return False


def gh_sub(words):
    return canonical_gh(tuple(words[i] for i in gh_sub_at(words)))


REOPEN_SUBS = {("pr", "reopen"), ("issue", "reopen")}
REOPEN_WHY = "再開する PR・issue の出し先が自分のリポジトリ(フォーク以外)ではない(または確かめられなかった)"
APPROVE_NEVER = "PR への承認の出し先を確かめられないか、他人のリポジトリなので、マージと同じく通さない(控えがあっても通さない)"
GRAPHQL_UNKNOWN = "gh api graphql の本文を確かめられないので、マージ・承認でないと言い切れない(控えがあっても通さない)"
REVIEW_FLAGS = {"a", "c", "r", "h"}
REVIEW_VALUES = {"b", "F", "R"}
REVIEW_LONG_FLAGS = {"--approve": "a", "--comment": "c", "--request-changes": "r", "--help": "h"}
REVIEW_LONG_VALUES = {"--body": "b", "--body-file": "F", "--repo": "R"}
REOPEN_LONG_VALUES = {"--comment": "c", "--repo": "R"}
PFLAG_TRUE = {"1", "t", "T", "true", "TRUE", "True"}
PFLAG_FALSE = {"0", "f", "F", "false", "FALSE", "False"}


def selector_repos(args):
    """PR・issue の URL 引数から出し先を取る。読めない URL や、展開で URL になりうる語も拾う。"""
    repos = []
    for arg in args:
        if has_expansion(arg):
            repos.append(None)
        elif "://" in arg:
            match = re.fullmatch(r"https?://github\.com/([^/]+)/([^/]+)/(?:pull|issues)/[0-9]+/?(?:[?#][^\s]*)?", arg, re.I)
            repos.append(match.groups() if match else None)
    return repos


def check_reopen(words, cwd):
    _, unreadable, repos, _ = review_reopen_options(words, reopen=True)
    if unreadable:
        return "ask-up", "gh pr・issue reopen のオプションが表に無いか、値を確かめられない"
    if not all_own(repos or default_repos(cwd)):
        return "ask-up", REOPEN_WHY
    return "ok", ""


def review_reopen_options(words, reopen=False, quoted=frozenset()):
    """pflag を前から読む。オプションの値と、PR・issue を指定する位置引数を分ける。"""
    sub_at = gh_sub_at(words)
    indices = [i for i in range(1, len(words)) if i not in sub_at]
    args = [words[i] for i in indices]
    flags = {"h"} if reopen else REVIEW_FLAGS
    values = {"c", "R"} if reopen else REVIEW_VALUES
    long_flags = {"--help"} if reopen else REVIEW_LONG_FLAGS
    long_values = REOPEN_LONG_VALUES if reopen else REVIEW_LONG_VALUES
    modes, unreadable, repos, pos, i = set(), False, [], [], 0
    expanded = False
    while i < len(args):
        w = args[i]
        i += 1
        if w == "--":
            pos.extend(args[i:])
            expanded |= any(index not in quoted and has_expansion(words[index]) for index in indices[i:])
            break
        if not w.startswith("-") or w == "-":
            pos.append(w)
            expanded |= indices[i - 1] not in quoted and has_expansion(w)
            continue
        if w.startswith("--"):
            name, eq, value = w.partition("=")
            if name in long_flags:
                expanded |= has_expansion(w)
                if eq and value not in PFLAG_TRUE | PFLAG_FALSE:
                    unreadable = True
                opt = long_flags[name] if not reopen else "h"
                if not eq or value not in PFLAG_FALSE:
                    modes.add(opt)
                else:
                    modes.discard(opt)
                continue
            opt = long_values.get(name)
        else:
            opt, eq, value = None, "", ""
            for j, letter in enumerate(w[1:], 1):
                if letter in values:
                    opt, value = letter, w[j + 1:]
                    eq = bool(value)
                    value = value.removeprefix("=")
                    break
                if letter not in flags:
                    unreadable = True
                if letter in {"a", "c", "r"} and not reopen:
                    if w[j + 1:j + 2] == "=":
                        value = w[j + 2:]
                        unreadable |= value not in PFLAG_TRUE | PFLAG_FALSE
                        if value in PFLAG_FALSE:
                            modes.discard(letter)
                        else:
                            modes.add(letter)
                    else:
                        modes.add(letter)
                if w[j + 1:j + 2] == "=":
                    break
            if opt is None:
                continue
        if opt is None:
            unreadable = True
            continue
        if opt not in {"b", "F"}:
            expanded |= has_expansion(w)
        if not eq:
            if i == len(args):
                unreadable = True
                value = ""
            else:
                value = args[i]
                i += 1
        if opt == "R":
            repos.append(repo_of_flag(value))
            expanded |= has_expansion(value)
    return modes, unreadable, repos + selector_repos(pos), expanded


def check_review(words, cwd, unsafe_env):
    modes, unreadable, repos, _ = review_reopen_options(words)
    if "a" in modes and (unsafe_env or not all_own(repos or default_repos(cwd))):
        return "never", APPROVE_NEVER
    if unreadable:
        return "ask-up", "gh pr review のオプションが表に無いか、値を確かめられない"
    return "ok", ""


def alias_values(words):
    """alias の照会やオプションを除き、定義の値だけを読む。"""
    if os.path.basename(words[0]) != "alias":
        return []
    values, options = [], True
    for word in words[1:]:
        if options and word.startswith("-"):
            if word == "--":
                options = False
            continue
        name, eq, value = word.partition("=")
        if eq and name:
            values.append(value)
    return values


def classify(words, cwd, unsafe_env=False, created_branches=None):
    """区切り1つの判定。("ok"|"ask-up"|"never", 理由)。"""
    head = os.path.basename(words[0])
    if head == "__unreadable__":
        return "ask-up", "コマンドを読めなかった"
    if head == "__wrapped__":
        return "ask-up", "nix・npx などの包み越しの git・gh は、流すコマンドを確かめられない"
    if any(map(mentions_git_gh, alias_values(words))):
        return "ask-up", "alias の定義にある git・gh の流れ方を確かめられない"
    if uncertain_command_name(words[0]) or any(uncertain_shell_payload(text) for text in shell_payloads(words)):
        return "ask-up", "コマンド名かシェルに渡す文字列が展開されるため、中身を確かめられない"
    if shell_has_command(words):
        _, payload, startup = shell_invocation(words[1:])
        if startup and mentions_git_gh(payload):
            return "ask-up", "シェルの起動ファイルが作業場所や関数を変えうる"
        return "ok", ""  # 読めた -c の文字列は judged で判定する。
    if opaque_git_gh(words):
        return "ask-up", "シェルや xargs などに包まれた git・gh は中身を確かめられない"
    if head == "git":
        return git_verdict(words, cwd, created_branches)
    elif head.startswith("git-"):
        return "ask-up", f"{head} の直接実行は git コマンドの表にない"
    elif head == "gh":
        sub = gh_sub(words)
        if sub == ("pr", "merge"):
            return "never", MERGE_NEVER  # サブコマンドの前のオプション(`gh pr --squash=true merge 3`)より先に見る
        if gh_sub_unreadable(words):
            return "ask-up", "gh のサブコマンドの前にオプションがあり、どのコマンドが流れるか確かめられない"
        if sub[:1] and sub[0] not in GH_COMMANDS:
            return "ask-up", f"gh {sub[0]} は gh の別名か拡張なので、流すコマンドを確かめられない"
        if len(sub) == 2 and sub[1] not in GH_SUBCOMMANDS[sub[0]]:
            return "ask-up", f"gh {' '.join(sub)} はサブコマンドの表にない"
        if sub in REOPEN_SUBS:
            return check_reopen(words, cwd)
        if sub == ("pr", "review"):
            return check_review(words, cwd, unsafe_env)
        if sub in GH_FENCED:
            return "ask-up", GH_FENCED[sub]
        if sub[:1] == ("copilot",):
            return "ask-up", "gh copilot はコマンドを流せるエージェントを起こすので、流すコマンドを確かめられない"
        if sub[:1] == ("agent-task",) and sub[1:] not in (("list",), ("view",)):
            return "ask-up", "gh agent-task は Copilot のエージェントにリポジトリへ PR を立てさせうるので、出し先を確かめられない"
        if sub[:1] in (("codespace",), ("cs",)):
            return "ask-up", "gh codespace は codespace の中でコマンドを流しうる(ssh・cp・create など)ので、中身を確かめられない"
        if sub == ("repo", "edit") and any(w.split("=", 1)[0] == "--default-branch" for w in words):
            return "ask-up", "gh repo edit --default-branch は既定ブランチを付け替える(既定ブランチへの push と同じ)"
        if sub == ("repo", "create") and any(re.match(r"--push(?:=|$)", w) for w in words):
            return "ask-up", "gh repo create --push は作ったリポジトリに push する(作る先を確かめない)"
        if sub == ("repo", "create") and any(re.match(r"--template(?:=|$)|-[a-z]*p", w) for w in words):
            return "ask-up", "gh repo create --template は、テンプレートのブランチを作る先(他人の名前空間のこともある)に写す(--push と同じ)"
        if sub == ("repo", "fork") and any(re.match(r"--org(?:=|$)", w) for w in words):
            return "ask-up", "gh repo fork --org は、ブランチをほかの organization のリポジトリに写す(他人の名前空間への push と同じ)"
        if sub == ("issue", "develop") and not develop_lists(words):
            return "ask-up", "gh issue develop は issue のリポジトリにブランチを作る(出し先を確かめない)"
        if sub == ("repo", "set-default") and any(not w.startswith("-") for w in words[gh_sub_at(words)[-1] + 1:]):
            return "ask-up", "gh repo set-default は、あとの gh pr create・{owner}/{repo} などの出し先を変える"
        if sub == ("pr", "create"):
            ok, why = check_pr_create(words, cwd)
            if not ok:
                return "ask-up", why
        if sub in (("label", "edit"), ("label", "create")) and any(
                MERGE_LABEL in w or "$" in w or "`" in w for w in words[gh_sub_at(words)[-1] + 1:]):
            return "ask-up", f"{MERGE_LABEL} という名前のラベルを作る・名前を変えると、そのラベルの PR が自動マージに乗る"
        if sub in (("pr", "create"), ("issue", "create")) and any(w.split("=", 1)[0] == "--recover" for w in words):
            return "ask-up", "--recover はファイルからラベル・担当者を戻すので、マージ予約や Copilot の割り当てを確かめられない"
        if sub in GH_LABELS and assigns_copilot(words[gh_sub_at(words)[-1] + 1:]):
            return "ask-up", ASSIGN_COPILOT_WHY
        if sub in GH_LABELS and adds_merge_label(words):
            return "ask-up", MERGE_LABEL_WHY
        if sub[:1] == ("api",):
            return check_api(words, cwd, unsafe_env)
    return "ok", ""


HEREDOC = re.compile(r"(?<!<)<<(?!<)(-?)\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\2")
def heredoc_starts(line, state):
    """line の中の、引用の外の heredoc の始まり(HEREDOC の当たり)を返す。state は引用の文脈の積み重ね
    (`'`・`"`・`$(` の `(`)で、行をまたいで引き継ぐ(複数行の引用の中の `<<EOF` は heredoc でない)。"""
    found, i = [], 0
    while i < len(line):
        c, top = line[i], state[-1] if state else ""
        if top == "'":
            if c == "'":
                state.pop()
        elif top == '"':
            if c == "\\":
                i += 1
            elif c == '"':
                state.pop()
            elif line.startswith("$(", i):
                state.append("(")
                i += 1
        elif c == "\\":
            i += 1
        elif c in "'\"":
            state.append(c)
        elif line.startswith("$(", i) or (c == "(" and top == "("):
            state.append("(")
            i += 1 if c == "$" else 0
        elif c == ")" and top == "(":
            state.pop()
        elif c == "#" and (i == 0 or line[i - 1] in " \t;&|()"):
            break  # コメント
        elif c == "<":
            m = HEREDOC.match(line, i)
            if m and not {"'", '"'} & set(state):  # 二重引用の中の `$(…)` の heredoc は、前のとおり引用の中の字と見る
                found.append(m)
                i = m.end()
                continue
        i += 1
    return found


def strip_heredocs(command, shell_inputs=None):
    """heredoc の本文(<<EOF の次の行から EOF の行まで)を外し、(外したコマンド, シェルなどに渡した本文の一覧) を返す。

    ふつうの本文はデータなので判定しない。bash <<EOF のように、本文をコマンドとして読むものに渡した本文は判定に回す。
    区切りの語を引用符で囲まない本文(<<EOF)はシェルが展開するので、その中のコマンド置換も判定に回す。
    """
    lines = command.split("\n")
    out, waiting, texts, state = [], [], [], []
    for line in lines:
        if waiting:
            dash, word, k = waiting[0]
            if (line.lstrip("\t") if dash else line) == word:
                waiting.pop(0)
            else:
                texts[k][1] += (line.lstrip("\t") if dash else line) + "\n"
            continue
        replacements = []
        for m in heredoc_starts(line, state):
            parts = segments(line[:m.start()]) or []
            words = parts[-1] if parts else []
            receiver = stdin_receiver(words) if words else None
            marker = None
            if receiver and shell_inputs is not None:
                marker = f"__orca_shell_input_{len(texts)}__"
                while marker in command:
                    marker += "_"
                replacements.append((m.start(), m.end(), "<<" + marker))
            texts.append([receiver, "", not m.group(2), marker])
            waiting.append((m.group(1) == "-", m.group(3), len(texts) - 1))
        for start, end, replacement in reversed(replacements):
            line = line[:start] + replacement + line[end:]
        out.append(line)
    bodies = []
    for receiver, text, expands, marker in texts:
        expanded_input = expands and bool(re.search(r"(?<!\\)(?:\\\\)*[$`]", text))
        literal = receiver == "literal" and not expanded_input
        if marker is not None:
            shell_inputs[marker] = (text, not literal)
            if literal:
                continue
        if literal:
            bodies.append(text)
        elif expands:
            subs = substitutions(text, quotes=False)
            bodies += ["__unreadable__"] if subs is None else subs
    return "\n".join(out), bodies


# heredoc の本文を、コマンドとしてでなくデータとして読むと分かっている読み手(シェルでないもの)。
DATA_READERS = {"cat", "tee"}
# 本文をプログラムとして読むが、シェルではないインタプリタ(名前 → 言語)。プロセスを起こしうる本文は外さない。
INTERPRETERS = {"python": "python", "python3": "python", "node": "node", "ruby": "ruby", "perl": "perl"}
# 事故で書きうるプロセスの起こし方と、名前を組み立てて呼ぶよくある形(`os.__dict__[…]`・`vars(os)`・`send`・
# `globalThis[…]`)。Python・Node のファイルの読み書き(`open(p, 'w')`)には当てない。
SPAWNS = re.compile(r"\bsystem\b|subprocess|popen|spawn|child_process|\bexec|\bfork|\bpty\b|open[23]|\beval\b|"
                    r"__import__|importlib|getattr|__dict__|\bvars\s*\(|\bglobals\s*\(|ctypes|\bsend\s*\(|__send__|"
                    r"globalThis|\bFunction\s*\(|\brequire\s*\(\s*[^'\"\s]|\bvm\b|syscall|readpipe|IPC::|pexpect|"
                    r"plumbum|\bimport\s+sh\b|\bfrom\s+sh\s+import|getoutput|pipepager|tempfilepager|webbrowser|\bzx\b|"
                    r"process\.(?:binding|dlopen)", re.I)
# Perl・Ruby では、バッククォート・qx・%x と open(パイプのモードや変数の引数で、プロセスを起こす)、rake の sh も当てる。
PERL_RUBY_SPAWNS = re.compile(r"`|\bqx\b|%x|\bopen\b|\bsh\b|\bIO(?:\.|::)|"
                              r"\b(?:read|readlines|foreach|write|binread|binwrite)\b\W*(?:['\"]|%[qQ]?\W)\|")
# プログラムの本文がこれを含めば、あとのシェルや git が読むファイルを書きうるので外さない。
PROGRAM_PATHS = re.compile(r"\.git|hooks?\b|\.husky|\.githooks|\.ssh\b|\.config\b|\.envrc|\.direnv|\.zsh|\.bash|"
                           r"\.profile|\.gitconfig|\.\w*rc\b|~|expanduser|\bHOME\b|homedir|Path\.home|\.claude|\.mcp|oh-my-zsh|\bbin\b|"
                           r"node_modules|lefthook|pre-commit|\.codex|\.bash_aliases|\.p10k|\.fzf|githooks|(?:^|[/'\"~])\.z[\w-]+|Makefile|"
                           r"\.\w+_aliases|justfile|\.\w+\.sh\b|\b(?:pre|post)-[a-z-]+\b", re.I)
# 本文を標準入力から読む gh(`--body-file -`・`-F -`)。
GH_BODY_FROM_STDIN = {("pr", "create"), ("pr", "edit"), ("pr", "comment"),
                      ("issue", "create"), ("issue", "edit"), ("issue", "comment")}
# 本文を外すとき、同じコマンドに並んでよいコマンド(ファイルを走らせず、git・gh・シェルを起こさないもの)。
INERT_COMMANDS = {"cd", "ls", "echo", "pwd", "mkdir", "wc", "head", "tail", "grep", "cmp",
                  "uniq", "cut", "tr", "basename", "dirname", "realpath", "stat", "true", ":", "test", "["}
# heredoc の読み方がシェルとずれうる、読み手の名前が変わりうる字面(関数の定義、代入、プロセス置換、
# heredoc の始まりの行を継ぐ `\`)。
READER_TROUBLE = re.compile(r"(?:^|[\s;&|(])function\s|\(\s*\)|[<>]\(|\\\n"
                            r"|(?:^|[\s;&|(])[A-Za-z_]\w*(?:\[[^\]\n]*\])?\+?=")  # 代入(`PATH=`・`functions[cat]=`)
# 書くと、あとのシェルや git(hook・設定・ssh の ProxyCommand)が読んで走らせるファイル。
# Claude Code の設定(hook)と、PATH に置かれうる bin も。macOS は既定で大文字と小文字を区別しないので re.I。
STARTUP_FILE = re.compile(r"(?:^|/)(?:\.git|\.husky|\.githooks|[\w.-]*hooks?|\.ssh|\.config|\.direnv|\.claude|bin|\.oh-my-zsh|"
                          r"\.zsh|\.codex|node_modules)(?:/|$)"
                          r"|(?:^|/)(?:\.claude\.json|\.mcp\.json|\.[\w-]+_aliases|\.z[\w-]+|[\w.-]*makefile[\w.-]*|justfile|\.[\w.-]+\.(?:zsh|bash|sh)|lefthook[\w.-]*\.ya?ml|"
                          r"\.pre-commit-config\.ya?ml)$"
                          r"|(?:^|/)\.(?:zshenv|zprofile|zlogin|zlogout|bash_profile|bash_login|bash_logout|profile|"
                          r"envrc|gitconfig|gitmodules|[\w-]*rc)(?:\.[\w-]+)?$", re.I)
# 作業場所そのものが、あとのシェルや git が読む場所(相対の書き先がそこに落ちる)。作業場所のパスの途中の
# `.claude`(Claude Code の worktree)などには当てない。
CWD_STARTUP = re.compile(r"(?:^|/)(?:\.git|\.ssh|\.config|\.husky|\.githooks|node_modules|\.oh-my-zsh)(?:/|$)"
                         r"|(?:^|/)(?:[\w.-]*hooks?|bin|\.claude|\.zsh|\.codex)/?$", re.I)
# 予約語の複合文。閉じ(`}`・`fi`・`done`)に付けたリダイレクトは、区切りの書き先として拾えない。
BLOCK_WORDS = re.compile(r"(?:^|[\s;&|(])(?:\{|\}|if|then|else|elif|fi|for|while|until|do|done|case|esac|select|"
                         r"repeat|foreach|end)(?=$|[\s;&|<>()])")


def heredoc_misread(command):
    """heredoc の区切りの語や本文の終わりを、hook がシェルと違えて読みうるか。始まりの行の `<<` と語の間や語の
    直後の字が空白・タブ・区切りの字でない(\\r・\\v・NBSP など)、始まりの行で引用が開いたまま、引用符で囲まない
    本文の行末の `\\` のつなぎ(シェルはつないだ論理行で区切りの語と比べる)で、閉じる行がずれるもの。"""
    if "<<" not in command:
        return False
    state, waiting, joined = [], [], None
    for line in command.split("\n"):
        if waiting:
            dash, word, expands = waiting[0]
            body = line.lstrip("\t") if dash else line
            if expands and re.search(r"(?<!\\)(?:\\\\)*\\$", body):
                if body == word:
                    return True
                joined = (joined or "") + body[:-1]  # 次の行とつながる
                continue
            if joined is not None:
                if body == word or joined + body == word:
                    return True  # つなぎの途中の行で hook は閉じ、シェルは閉じない(またはその逆)
                joined = None
                continue
            if body == word:
                waiting.pop(0)
            continue
        found = heredoc_starts(line, state)
        if found and state:
            return True
        for m in found:
            if re.search(r"[^ \t]", m.group(0)[2 + len(m.group(1)):m.start(2) - m.start()]) \
                    or (m.end() < len(line) and line[m.end()] not in " \t;&|<>()"):
                return True  # `<<` と区切りの語の間、語の直後が空白・タブ・区切りの字でない
            waiting.append((m.group(1) == "-", m.group(3), not m.group(2)))
    return False


def data_reader(words):
    """heredoc を渡した区切りが、本文をデータとして読む(シェルでない)と分かっている読み手なら、その種類
    ("data" かインタプリタの言語)を返す。"""
    if words.via or words.wrapped or words.grouped or words.stdin_group or words.followed_by in {"|", "|&"} \
            or "/" in words[0]:
        return None  # 包み・グループ・パイプの先、パスで呼ぶもの(`./cat`)は、本文の行き先を確かめない
    head = words[0]
    if head in DATA_READERS:
        return "data"
    if head in INTERPRETERS or re.fullmatch(r"python3\.\d+", head):
        # スクリプトのファイルを走らせるもの(`python3 x.py <<EOF`)は、本文でなくファイルがプログラム
        # ファイルを読み込むオプション(`-mx`・`-r./x`・`--require=…`)もあるので、引数は無しか `-` だけ
        return INTERPRETERS.get(head, "python") if words[1:] in ([], ["-"]) else None
    if head == "gh" and gh_sub(words) in GH_BODY_FROM_STDIN:
        args = words[1:]
        if any(a in {"--body-file=-", "-F-"} or (a in {"--body-file", "-F"} and b == "-")
               for a, b in zip(args, args[1:] + [""])):
            return "data"
    return None


def runs_program(kind, text):
    """インタプリタに渡す本文が、プロセスを起こしうるか、あとのシェルや git が読むファイルに触れうるか。"""
    first = text.lstrip("\n").split("\n", 1)[0]
    if kind == "perl" and "#!" in first and "perl" not in first:
        return True  # perl は、1 行目の #!(頭の空白や `:` も飛ばす)の解釈系が perl でなければ、それに本文を渡す
    return SPAWNS.search(text) or PROGRAM_PATHS.search(text) or (
        kind in {"perl", "ruby"} and PERL_RUBY_SPAWNS.search(text))


def without_data_heredocs(command, cwd=None):
    """シェルでないと分かっている読み手(DATA_READERS など)に渡した heredoc の本文を外した字面を返す。

    全体の字面を調べるもの(prohibited_operation・WHOLE_CHECKS)が、python3 などに渡したデータの中の
    `gh pr review -a …` を操作と見ないため。外すのは、同じコマンドのどの区切りも、heredoc を受けるデータの読み手か
    INERT_COMMANDS のときだけ(本文をファイルに書いて走らせる・git の hook にする・パイプでシェルに流す形を残す)。
    heredoc の読み方がシェルとずれうる、書き先を確かめられない・あとのシェルや git が読む、区切りの語を引用符で
    囲まない本文に展開がある、インタプリタに渡す本文がプロセスを起こしうるときは、そのまま返す(調べる側に倒す)。
    """
    stripped = strip_heredocs(command)[0]
    if heredoc_misread(command) or BLOCK_WORDS.search(stripped):
        return command  # 区切りの語の読み違え、予約語の複合文(閉じに付けたリダイレクトの書き先を読めない)
    if "$'" in stripped or odd_heredoc(stripped) or comment_trouble(stripped) or READER_TROUBLE.search(stripped) \
            or shift_in_brackets(re.sub(r"'[^']*'|\"(?:[^\"\\]|\\.)*\"", "q", stripped)):
        return command
    lines = command.split("\n")
    marked, waiting, heredocs, state = [], [], [], []
    for n, line in enumerate(lines):
        if waiting:
            dash, word, k = waiting[0]
            if (line.lstrip("\t") if dash else line) == word:
                waiting.pop(0)
                heredocs[k][2] = n
            else:
                heredocs[k][1].append(line)
            continue
        replacements = []
        for m in heredoc_starts(line, state):
            marker = f"__orca_data_input_{len(heredocs)}__"
            while marker in command:
                marker += "_"
            replacements.append((m.start(), m.end(), "<<" + marker))
            heredocs.append([marker, [], None, not m.group(2)])
            waiting.append((m.group(1) == "-", m.group(3), len(heredocs) - 1))
        if replacements and state:
            return command  # 始まりの行で引用が開いたまま(シェルの本文は、引用が閉じた行のあとから始まる)
        for start, end, replacement in reversed(replacements):
            line = line[:start] + replacement + line[end:]
        marked.append(line)
    if waiting or state:
        return command  # 閉じていない heredoc・引用
    segs = segments("\n".join(marked))
    if not segs:
        return command
    kinds, written = {}, []
    for w in segs:
        kind = data_reader(w)
        inputs = [value for op, value in w.redirects if op == "<<"]
        if kind and inputs:
            kinds.update((value, kind) for value in inputs)
        elif w.via or w.wrapped or w.grouped or w.stdin_group or w[0] not in INERT_COMMANDS:
            return command  # ファイルを走らせうる・シェルや git・gh を起こしうるコマンドが同じコマンドにある
        if any(re.search(r"[$`*?\[\]{}]", word) for word in w[1:]):
            return command  # 展開・グロブの語(書き先やほかの区切りが使うファイルを確かめられない)
        targets = [value for op, value in w.redirects
                   if ">" in op and not (op.endswith("&") and re.fullmatch(r"\d+|-", value))]  # fd の複製(`2>&1`)は除く
        if w[0] == "tee":
            targets += [a for a in w[1:] if not a.startswith("-")]
        for value in targets:
            if re.search(r"[$`*?\[\]{}!|]", value) or value.startswith(("-", "=")) \
                    or (value.startswith("~") and not re.match(r"~(?:/|$)", value)):
                # 展開・グロブの書き先、zsh の `>!`(`!` を書き先と読み違える)・`=cmd`、`~-`・`~+`・`~名前`
                return command
            written.append((value, w))
    written = [(t, w) for t, w in written if t not in {"/dev/null", "/dev/stdout", "/dev/stderr"}]
    programs = set(kinds.values()) - {"data"}
    if (written and programs) or ((written or programs) and any(w[0] == "cd" for w in segs)):
        # 書く前の cd(`cd .git/hooks && cat > pre-push`・`cd .husky && node -`)、同じコマンドで書いたファイルを
        # 読み込みうるインタプリタ
        return command
    if cwd and (CWD_STARTUP.search(cwd) or CWD_STARTUP.search(os.path.realpath(cwd))) \
            and (written or set(kinds.values()) - {"data"}):
        return command  # 作業場所が .git/hooks などで、書き込みやインタプリタ(相対パスに書きうる)がある
    for target, writer in written:
        path = os.path.normpath(os.path.expanduser(target))
        base = os.path.realpath(cwd or ".")
        resolved = os.path.realpath(os.path.join(base, path))
        inside = os.path.relpath(resolved, base) if resolved.startswith(base + os.sep) else resolved
        try:
            hard = os.stat(resolved).st_nlink > 1 and not os.path.isdir(resolved)
        except OSError:
            hard = False
        if STARTUP_FILE.search(path) or STARTUP_FILE.search(inside) or hard:
            return command  # あとのシェルや git が読む(git の hook・設定・シェルの起動ファイル・.envrc・ssh・bin)。リンクも解く
        name = re.escape(os.path.basename(target.rstrip("/")))
        uses = re.compile(r"(?:^|[/=])" + name + r"(?:$|/)")
        if any(other is not writer and any(uses.search(word) for word in other) for other in segs):
            return command  # 書いたファイルを、同じコマンドのほかの区切りが使う
    drop = set()
    for marker, body, end, expands in heredocs:
        text = "\n".join(body)
        if marker not in kinds or (expands and re.search(r"(?<!\\)(?:\\\\)*[$`]", text)):
            continue
        if kinds[marker] != "data" and (runs_program(kinds[marker], text)
                                        or (expands and re.search(r"\\$", text, re.M))):
            continue  # 囲まない本文の行末の `\` は、シェルがつないでから渡す(perl の 1 行目の #! がずれる)
        drop.update(range(end - len(body), end))
    if not drop:
        return command
    return "\n".join(line for n, line in enumerate(lines) if n not in drop)


def substitutions(command, quotes=True, spans=None):
    """$( … ) と ` … ` と <( … ) >( … ) の中身を取り出す(入れ子は外側だけ)。

    quotes のときは、シングルクォートの中(シェルが展開しない)を飛ばす。heredoc の本文では引用符を見ない。
    """
    out, i, n, double = [], 0, len(command), False
    while i < n:
        if command[i] == "\\":  # \$( と \` は展開されない(heredoc の本文でも)
            i += 2
            continue
        if quotes and command[i] == '"':
            double = not double
            i += 1
        elif quotes and command[i] == "'" and not double:
            j = command.find("'", i + 1)
            if j < 0:
                return None
            i = j + 1
        elif command[i] == "`":
            j = command.find("`", i + 1)
            if j < 0:
                return None
            out.append(command[i + 1:j])
            if spans is not None:
                spans.append((i, j + 1))
            i = j + 1
        elif command.startswith(("$(", "<("), i) or (not double and command.startswith(">(", i)):
            depth, j = 1, i + 2
            while j < n and depth:
                depth += {"(": 1, ")": -1}.get(command[j], 0)
                j += 1
            if depth:
                return None
            out.append(command[i + 2:j - 1])
            if spans is not None:
                spans.append((i, j))
            i = j
        else:
            i += 1
    return out


def directory_target(words):
    """cd・pushd の行き先。シェルの履歴やスタックが必要なら None。"""
    head, *args = words
    head = os.path.basename(head)
    if head == "popd":
        return None
    i = 0
    while i < len(args) and re.fullmatch(r"-[PLe@]+", args[i]):
        i += 1
    if i < len(args) and args[i] == "--":
        i += 1
    if i == len(args):
        return None if head == "pushd" else "~"
    target = args[i]
    if target == "-" or (head == "pushd" and re.fullmatch(r"[+-]\d+", target)):
        return None
    return target


def judged(command, cwd, unsafe_env=False, whole_command=None):
    """区切りごとの (語の列, 判定, 理由) を返す。cd は追い、コマンド置換の中も見る。読めなければ None。"""
    if whole_command is None:
        whole_command = command
    shell_inputs = {}
    command, bodies = strip_heredocs(command, shell_inputs)
    segs = segments(command)
    spans = []
    subs = substitutions(command, spans=spans)
    if segs is None or subs is None:
        return None
    out = []
    for body in bodies:
        inner = judged(body, cwd, unsafe_env, whole_command)
        if inner is None:
            return None
        for part, _, _ in inner:
            part.in_subshell = True
        out.extend(inner)
    for body, (start, _) in zip(subs, spans):
        if command.startswith(">(", start) and mentions_git_gh(whole_command):
            receivers = segments(body)
            if receivers and stdin_receiver(receivers[0]):
                out.append(uncertain_stdin(whole_command))
        inner = judged(body, cwd, unsafe_env, whole_command)
        if inner is None:
            return None
        for part, _, _ in inner:
            part.in_subshell = True
        out.extend(inner)
    created_branches = {}
    for words in segs:
        head = os.path.basename(words[0])
        if head in DIRECTORY_COMMANDS:
            if not words.in_subshell:
                target = directory_target(words)
                if target is None:
                    cwd = None  # ディレクトリスタックに積まれた場所は確かめられない。
                else:
                    path = os.path.expanduser(target)
                    if cwd is not None or os.path.isabs(path):
                        cwd = os.path.join(cwd or "", path)
            verdict, why = "ok", ""
        else:
            verdict, why = classify(words, cwd, unsafe_env, created_branches)
        # 枝の作成が成功したときだけ進む && の後続で、その字面の名前を使える。
        if words.followed_by != "&&":
            created_branches.clear()
        elif head == "git" and verdict == "ok":
            git_cwd, rest = git_args(words, cwd)
            if rest:
                name = literal_branch_name(rest)
                if name and run(["git", "check-ref-format", f"refs/heads/{name}"], git_cwd) is not None:
                    if store := git_ref_store(git_cwd):
                        created_branches.setdefault(store, set()).add(name)
                elif rest[0] in {"branch", "fetch", "pull", "symbolic-ref", "update-ref"} or changes_branch(rest[0], rest[1:]):
                    created_branches.clear()
        via = ["__via__:" + v for v in getattr(words, "via", ())]  # 控えとの照合で、使うトークンの違いも比べる
        part = Words(via + [head] + words[1:])
        part.redirects = words.redirects
        part.in_subshell = words.in_subshell
        part.auto_cd = auto_cd(words, cwd)
        if head == "gh" and gh_sub(words) == ("pr", "review") and any(map(has_expansion, words[1:])):
            part.quoted_review_args = quoted_review_args(command, words[1:])
        if head == "gh" and gh_sub(words) == ("api",) and graphql_route(api_route(api_endpoint(words))):
            part.query_expanded = query_expands(command, words[1:])
        out.append((part, verdict, why))
        supplied = stdin_payload(words, shell_inputs)
        if supplied:
            inner = judged_stdin(supplied, cwd, unsafe_env, whole_command)
            if inner is None:
                return None
            out.extend(inner)
        for payload in shell_payloads(words):
            inner = judged(payload, cwd, unsafe_env, whole_command)
            if inner is None:
                return None
            context = "__via__:shell " + json.dumps(part, ensure_ascii=False)
            for child, _, _ in inner:
                child.in_subshell = True
                child.insert(0, context)
            out.extend(inner or [])
    return out


def source_from_stdin(words):
    return (os.path.basename(words[0]) in {"source", "."} and len(words) > 1
            and (words[1] == "/dev/stdin" or words[1].startswith(("/dev/fd/", "/proc/"))))


def stdin_receiver(words):
    """標準入力を読む入口のうち、表のシェルだけを literal とする。"""
    if words.stdin_group or source_from_stdin(words):
        return "opaque"
    head = os.path.basename(words[0])
    if head in SHELL_NAMES:
        mode, _, startup = shell_invocation(words[1:])
        if mode == "script":
            return None
        if mode == "stdin" and not startup and not words.wrapped and not words.via and not words.grouped:
            return "literal"
        return "opaque"
    if head in {"su", "ssh", "script"}:
        return "opaque"
    if head in {"sudo", "doas"} and any(
            arg in {"--shell", "--login"} or re.fullmatch(r"-[EHknSbis]*[si][EHknSbis]*", arg)
            for arg in words[1:]):
        return "opaque"
    if head in COMMAND_RUNNERS and not read_only_wrapped(words) and any(
            os.path.basename(word) in SHELL_NAMES for word in words[1:]):
        return "opaque"
    return None


def stdin_payload(words, shell_inputs=None):
    receiver = stdin_receiver(words)
    for op, value in reversed(words.redirects):
        if not op.startswith("<"):
            continue
        heredoc = (shell_inputs or {}).get(value) if op == "<<" else None
        if heredoc is not None:
            return heredoc
        if receiver:
            return (value, words.here_expanded or receiver != "literal") if op == "<<<" else ("", True)
        return None
    if receiver and words.has_pipe:
        if receiver == "literal" and words.pipe_input is not None:
            return words.pipe_input, False
        return "", True
    return None


def uncertain_stdin(text):
    part = Words(["__stdin_shell__", text])
    if reason := prohibited_operation(text, explicit_review=False):
        return part, "never", reason
    return part, "ask-up", "シェルに標準入力で渡す中身を確かめられない"


def judged_stdin(supplied, cwd, unsafe_env, whole_command):
    text, expanded = supplied
    if expanded:
        return [uncertain_stdin(whole_command)] if mentions_git_gh(whole_command) else []
    if expands_risky(text):
        return [uncertain_stdin(text)]
    inner = judged(text, cwd, unsafe_env, whole_command)
    if inner is None:
        return None
    out = []
    context = "__via__:stdin " + json.dumps(text, ensure_ascii=False)
    for child, verdict, why in inner:
        words = [word for word in child if not word.startswith("__via__:")]
        child.in_subshell = True
        child.insert(0, context)
        if verdict != "never" and (operation := approval_reason(child, words)):
            verdict, why = "never", operation
        out.append((child, verdict, why))
    return out


def auto_cd(words, cwd):
    if len(words) != 1 or not (words[0] == ".." or words[0].startswith(("../", "./", "/", "~/"))):
        return False
    path = os.path.expanduser(words[0])
    if path.endswith("/") or ((cwd is None or path.startswith("~")) and not os.path.isabs(path)):
        return True
    try:
        return stat.S_ISDIR(os.stat(os.path.join(cwd or "", path)).st_mode)
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError:
        return True


def env_words(command, scoped=False, cwd=None):
    """(触る環境変数の名前, git・gh を流すか, cd するか)。読めなければ None。

    scoped ではシェルの前置き代入の効く区切りだけを見る。控えとの照合では全区切りの名前を見る。
    ENV_FILE・SOURCED は印とパスを返す。コマンド置換やシェルが読む文字列も調べる。
    """
    command, bodies = strip_heredocs(command)
    names = set()
    segs = segments(command, names, scoped)
    subs = substitutions(command)
    if segs is None or subs is None:
        return None
    runs = moved = False
    for words in segs:
        head = os.path.basename(words[0])
        if head == "printf":  # printf は -v の値だけが変数
            names.update(words[i + 1] for i, a in enumerate(words[:-1]) if a == "-v")
            if any(a == "-v" and re.search(r"[$`{*?\[]", b) or re.match(r"-v.", a) for a, b in zip(words, words[1:] + [""])):
                names.add(UNKNOWN_ENV)  # 名前が展開(`printf -v "$n" …`)か、束ねた -v
        elif head in SETS_VARS:
            names.update(m.group(1) for m in (re.match(r"(\w+)(?:\+?=|$)", a) for a in words[1:]) if m)
            if any(re.match(r"[^=]*[$`{*?\[]", a) for a in words[1:] if not a.startswith("-")) \
                    or any(re.match(r"-\w*n", a) for a in words[1:]):
                names.add(UNKNOWN_ENV)  # 名前が展開・ブレース・グロブ(`export $n=…`・`export GH_{REPO,X}=…`)、名前の参照(`declare -n`)
            if head in {"typeset", "declare", "local", "readonly"} and any(
                    re.fullmatch(r"[-+][A-Za-z]*[Tx][A-Za-z]*", arg) for arg in words[1:]):
                names.add(UNKNOWN_ENV)
            if any(re.match(r"\w+\[.*\]\+?=", arg) for arg in words[1:]):
                names.add(UNKNOWN_ENV)
        runs = runs or runs_git_gh(words)
        if head in ("source", ".") and len(words) > 1 and not source_from_stdin(words):
            names.add(SOURCED + words[1])
        if head in DIRECTORY_COMMANDS or auto_cd(words, cwd):
            moved = True
        payloads = shell_payloads(words)
        supplied = stdin_payload(words)
        if supplied and not supplied[1]:
            payloads.append(supplied[0])
        for payload in payloads:
            inner = env_words(payload, scoped, cwd)
            if inner:
                names |= inner[0]
                runs = runs or inner[1]
                moved = moved or inner[2]
    for body in bodies + subs:
        inner = env_words(body, scoped, cwd)
        if inner is None:
            return None
        names |= inner[0]
        runs = runs or inner[1]
        moved = moved or inner[2]
    return names, runs, moved


def risky_env(command, cwd=None):
    """出し先を変える環境変数の名前をコマンドの語で触り、git・gh も流す(export・set -a などで効かせていても見分けない)。

    包みの --env-file と source するファイルは、作業場所から開いて名前を見る。読めないコマンドは judged が先に
    断るので、ここでは当てない。
    """
    got = env_words(command, scoped=True, cwd=cwd)
    if not got or not got[1]:
        return set()
    names = set()
    for n in got[0]:
        names |= file_names(n, cwd, got[2]) if n.startswith((ENV_FILE, SOURCED)) else {n}
    return {n for n in names if not safe_env_name(n)}


def shell_expands(command):
    """単引用符の外に、シェルが展開する `$名前`・`${`・`$(`・`` ` ``・`$'…'`(ANSI-C の引用)・`$"…"` があるか(heredoc の本文も、引用符をおおまかに見る)。"""
    quote, skip, brace = "", False, 0
    for i, ch in enumerate(command):
        if skip:  # \ の次の1文字は、引用符でも展開でもない
            skip = False
            continue
        if quote == "'":
            if ch == "'":
                quote = ""
            continue
        if ch == "\\":
            skip = True
            continue
        if not quote and ch == "{":
            brace += 1
        elif not quote and ch == "}" and brace:
            brace -= 1
        elif not quote and ch == "," and brace:
            return True  # {a,b} のブレース展開で、語を組み替えられる
        if ch == "'" and not quote:
            quote = "'"
        elif ch == '"':
            quote = "" if quote == '"' else '"'
        elif ch == "`" or (ch == "$" and re.match(r"[A-Za-z_{(@*0-9#?!'\"=~^-]", command[i + 1:i + 2])):
            return True
    return False


def graphql_expands(command, cwd=None):
    """gh api graphql を流すコマンドで、本文にシェルの展開が入りうるか(`-f query="mutation { $Q"` など)。

    graphql の変数(`$n`)は単引用符の中に書けば通す。区切りのどこに展開があっても、本文に入りうるとして上げる。
    """
    parts = judged(command, cwd or os.getcwd()) or []
    def graphql(w):
        words = [x for x in w if not x.startswith("__via__:")]
        if not words or words[0] != "gh" or gh_sub(words)[:1] != ("api",):
            return False
        ep = re.sub(r"^https://api\.github\.com/", "", api_endpoint(words), flags=re.I).lstrip("/")
        return re.split(r"[?#]", ep, maxsplit=1)[0].rstrip("/").lower() == "graphql"
    return any(graphql(w) for w, _, _ in parts) and shell_expands(command)


def close_paren(text, i):
    """text[i] の `(` に対応する `)` の次の位置。引用符の中と \\ の次の字は数えない。閉じなければ -1。"""
    depth, q, j = 0, "", i
    while j < len(text):
        c = text[j]
        if q:
            if c == q:
                q = ""
            elif c == "\\" and q == '"':
                j += 1
        elif c == "\\":
            j += 1
        elif c in "'\"":
            q = c
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if not depth:
                return j + 1
        j += 1
    return -1


def comment_trouble(text):
    """引用符の外のコメント(語の頭の `#` から行の終わりまで)に、引用符・括弧・\\ があるか。"""
    q, i = "", 0
    while i < len(text):
        c = text[i]
        if q:
            if c == q:
                q = ""
            elif c == "\\" and q == '"':
                i += 1
        elif c == "\\":
            i += 1
        elif c in "'\"":
            q = c
        elif c == "#" and (i == 0 or text[i - 1] in " \t\n;&|()"):
            e = text.find("\n", i)
            if re.search(r"['\"()\\`]", text[i:e if e >= 0 else len(text)]):
                return True
            i = e if e >= 0 else len(text)
            continue
        i += 1
    return False


def odd_heredoc(text):
    """heredoc の区切りの語が、HEREDOC が読める語(`EOF`・`'EOF'`・`"EOF"`)でないか(`"E"OF`・`EOF-x`・`\\EOF`・`1`)。"""
    for m in re.finditer(r"(?<!<)<<-?(?!<)\s*([^\s;&|<>()]*)", text):
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*|'[A-Za-z_][A-Za-z0-9_]*'|\"[A-Za-z_][A-Za-z0-9_]*\"", m.group(1)):
            return True
    return False


def shift_in_brackets(text):
    """`((…))`・`$((…))`・`$[…]`・`${…}`・添字 `a[…]` の中に `<<` があるか(heredoc と読み違え、次の行を隠す)。"""
    for m in re.finditer(r"\(\(|\$\[|\$\{|\w\[", text):
        open_, close = {"(": "()", "[": "[]", "{": "{}"}[m.group(0)[-1]]
        depth = 0
        for j in range(m.end() - 1, len(text)):
            depth += {open_: 1, close: -1}.get(text[j], 0)
            if not depth:
                break
        if "<<" in text[m.start():j + 1]:
            return True
    return False


# コマンドの頭に来られる予約語(この後ろの `(` はサブシェル)。
SHELL_KEYWORDS = {"if", "then", "else", "elif", "do", "while", "until", "!", "time", "coproc", "{"}


def raw_segments(command):
    """引用符を見ながらコマンドを語に分け、区切りごとに語の並びを返す。読めなければ None。

    語は (字面, 引用符の外の展開があるか, 引用符の中の展開があるか, 展開から始まるか)。引用符の外の展開は、
    `$名前`・`$(…)`・`` `…` ``・グロブ(`*`・`?`・`[`)・ブレース(`{a,b}`・`{m..m}`)と、zsh・bash で語を
    作り替えうる字(語の中の `(…)`・引数の位置の `(…)`(zsh のグロブ修飾子・グロブの組)、`~名前`・語の途中の
    `~`(名前付きディレクトリ・extendedglob)、`^`、語の途中の `#`)。形を一つずつ数えずに、字の組で見る。
    語分割やグロブで、語の数や中身がシェルの中で変わりうる。heredoc の本文は先に外す。
    """
    command = strip_heredocs(command)[0]
    segs, words = [], []
    cur, unq, qexp, starts, started = [], False, False, False, False
    brace, redir = 0, False
    i, n, quote = 0, len(command), ""

    def flush():
        nonlocal cur, unq, qexp, starts, started, brace, redir
        if started and redir:
            redir = False  # リダイレクトの先(`> "$OUT"`)。シェルはコマンドに渡さない
        elif started:
            words.append(("".join(cur), unq, qexp, starts))
        cur, unq, qexp, starts, started, brace = [], False, False, False, False, 0

    def skip_sub(j):  # $( の中身を、入れ子の括弧と引用符をおおまかに見て飛ばす。閉じなければ -1
        depth, q, pending = 1, "", []
        while j < n:
            c = command[j]
            m = None if q else HEREDOC.match(command, j)
            if m:
                pending.append((m.group(1) == "-", m.group(3)))
                j = m.end()
                continue
            if c == "\n" and pending and not q:
                # 置換の中の heredoc の本文(`"$(cat <<'EOF'` …)は、引用符も括弧も字として飛ばす
                for dash, word in pending:
                    while True:
                        e = command.find("\n", j + 1)
                        line = command[j + 1:e if e >= 0 else n]
                        j = e if e >= 0 else n
                        if (line.lstrip("\t") if dash else line) == word:
                            break
                        if e < 0:
                            return -1
                pending = []
                continue
            if q:
                if c == q:
                    q = ""
            elif c in "'\"":
                q = c
            elif c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
                if not depth:
                    return j + 1
            j += 1
        return -1

    while i < n:
        c = command[i]
        if quote == "'":
            if c == "'":
                quote = ""
            else:
                cur.append(c)
            i += 1
            continue
        if c == "\\":
            if command[i + 1:i + 2] == "\n":  # 行の継ぎ(bash と segments は消す)。引用符の外でも二重引用符の中でも
                i += 2
                continue
            cur.append(command[i + 1:i + 2])
            started = True
            i += 2
            continue
        if c in "$`":
            nxt = command[i + 1:i + 2]
            if c == "`" or re.match(r"[A-Za-z_{(@*0-9#?!'\"=~^-]", nxt):
                if not cur:  # 開きの引用符のあとでも、語の最初の文字なら展開から始まる
                    starts = True
                started = True
                if quote:
                    qexp = True
                else:
                    unq = True
                if c == "`":
                    j = command.find("`", i + 1)
                elif nxt == "(":
                    j = skip_sub(i + 2)
                else:
                    j = i + 1
                if j < 0:
                    return None
                cur.append(command[i:j + (1 if c == "`" else 0)] if c == "`" else command[i:j])
                i = j + (1 if c == "`" else 0)
                continue
        if quote == '"':
            if c == '"':
                quote = ""
            else:
                cur.append(c)
            i += 1
            continue
        if c in "'\"":
            quote = c
            started = True
            i += 1
            continue
        if c in " \t\r":
            flush()
            i += 1
            continue
        if c in "<>=" and command[i + 1:i + 2] == "(" and (c != "=" or not started):
            j = close_paren(command, i + 1)  # プロセス置換(`--title <(true)`)。zsh の `=(…)` も。閉じの `)` までを語として読む
            if j < 0:
                return None
            cur.append(command[i:j])
            unq = started = True
            i = j
            continue
        m = re.match(r"<\d*-\d*>", command[i:]) if c == "<" else None
        if m:
            cur.append(m.group(0))  # zsh の数の範囲のグロブ(`pulls/<3-3>/merge`)
            unq = started = True
            i += len(m.group(0))
            continue
        if c in "<>" or (c == "&" and command[i + 1:i + 2] == ">"):
            # `>&`・`&>`・`>|`・`<&`・`>>` は1つのリダイレクト(segments と同じく、& や | で区切りを切らない)
            if started and "".join(cur).isdigit() and not (unq or qexp):
                cur, started = [], False  # `2>&1` の fd の数字は語でない(bash・segments と同じ)
            flush()
            redir = True
            i += 1
            while i < n and command[i] in "<>&|":
                i += 1
            continue
        if c == "(" and (started or (words and not all(w[0] in SHELL_KEYWORDS for w in words))):
            # 語の中・引数の位置の `(`(`x(e:…:)`・`.(:s/./merge/)`・`(merge|zz)`)。コマンドの頭(予約語のあとも)は
            # サブシェル。閉じの `)` までを語の一部として読む
            j = close_paren(command, i)
            if j < 0:
                return None
            cur.append(command[i:j])
            unq = started = True
            i = j
            continue
        if c == "~" and (started or not re.match(r"~(?:/|$|[\s;&|)])", command[i:])):
            unq = True  # `~名前`(`hash -d` の名前付きディレクトリ、bash の `~-`)・語の途中の `~`(extendedglob)
        elif c == "^" or (c == "#" and started):
            unq = True  # zsh の extendedglob(`^x`・`x#`)
        if c in ";&|()\n":
            flush()
            redir = False
            if words:
                segs.append(words)
            words = []
            i += 1
            continue
        if c in "*?[":
            unq = True
        elif c == "{":
            brace += 1
            m = re.match(r"\{([^{}]*)\}", command[i:])
            if m and m.group(1) and not (m.group(1) in ("owner", "repo", "branch") and "api" in [w[0] for w in words]
                                     and "gh" in [os.path.basename(w[0]) for w in words]):
                unq = True  # `{a,b}`・`{m..m}`・zsh の braceccl の `merg{e}`(gh の置き換えの {owner} などは除く)
        elif c == "}" and brace:
            brace -= 1
        elif (c == "," or command.startswith("..", i)) and brace:
            unq = True
        cur.append(c)
        started = True
        i += 1
    if quote:
        return None
    flush()
    if words:
        segs.append(words)
    return segs


# 値として安全なオプション(本文・題・jq など)。その値は、変数やコマンド置換から始まってもよい(引用符の中なら)。
# 値を取る gh のオプション(pr・issue などでよく使うもの)。次の語はこのオプションの値で、安全なオプションの
# 名前(`--add-label --body "$L"` の `--body`)でもオプションとして読まない。
GH_VALUE_OPTS = {"-R", "--repo", "--add-label", "--remove-label", "-l", "--label", "-B", "--base", "-H", "--head",
                 "-m", "--milestone", "-r", "--reviewer", "--add-reviewer", "--remove-reviewer", "-a", "--assignee",
                 "--add-assignee", "--remove-assignee", "-p", "--project", "--add-project", "--remove-project",
                 "-T", "--template", "--json", "-L", "--limit", "-s", "--state", "-S", "--search", "-A", "--author",
                 "-F", "--body-file", "--recover", "--app"}
SAFE_VALUE_OPTS = {"--body", "-b", "--title", "-t", "--jq", "-q", "--template", "--comment", "-c", "--notes",
                   "--body-file", "-F", "--message"}
# 読むだけのサブコマンド。位置引数が引用符の中の変数でもよい(1語の値のまま、旗になっても害が無い)。
GH_READ_SUBS = {("pr", "view"), ("pr", "list"), ("pr", "checks"), ("pr", "diff"), ("pr", "status"),
                ("issue", "view"), ("issue", "list"), ("issue", "status"), ("run", "view"), ("run", "list"),
                ("run", "watch"), ("repo", "view"), ("release", "view"), ("release", "list"),
                ("workflow", "view"), ("workflow", "list"), ("label", "list"), ("auth", "status"),
                # 0.3.12 の GH_READ にあったもの(と、同じく読むだけのもの)
                ("search", "issues"), ("search", "prs"), ("search", "code"), ("search", "repos"),
                ("search", "commits"), ("ruleset", "list"), ("ruleset", "view"), ("ruleset", "check"),
                ("repo", "list"), ("gist", "list"), ("gist", "view")}


def gh_git_args(seg):
    """raw_segments の1区切りから、包み(nix run・npx・env など)を外した git・gh と、その引数の語を返す。

    ("gh" か "git", 引数の語の並び)。git・gh を流さない区切りは None。包みを外した語が元の語の並びの
    後ろの部分と重ならない(env -S の中など)のに git・gh を流すときは "__any__"(展開があれば当てる)。
    """
    texts = [w[0] for w in seg]
    inner = strip_wrappers(texts)
    if inner and os.path.basename(inner[0]) in {"gh", "git"} | GH_ALIASES:
        head = "git" if os.path.basename(inner[0]) == "git" else "gh"
        n = len(inner) - 1
        if n == 0 or texts[len(texts) - n:] == list(inner[1:]):
            return head, seg[len(seg) - n:] if n else []
        return "__any__" if any(w[1] or w[2] for w in seg) else None
    # 頭の語に展開が混ざって、展開を外すと gh・git になるもの(`$(true)gh`・`gh$E`)は、bash では gh・git を流す
    if inner and re.search(r"[$`]", inner[0]) and os.path.basename(
            re.sub(r"\$\([^)]*\)|`[^`]*`|\$\{[^}]*\}|\$\w+", "", inner[0])) in {"gh", "git"} | GH_ALIASES:
        return "__any__"
    return None  # 頭でない引数の gh・git(`grep -rn gh "$DIR"`)は見ない


def quoted_review_args(command, args):
    """二重引用符の中で、展開しても1語のままと確かめられた引数の位置。"""
    matches = []
    for seg in raw_segments(command) or []:
        parsed = gh_git_args(seg)
        if parsed and parsed != "__any__" and parsed[0] == "gh":
            raw = parsed[1]
            if [word[0] for word in raw] == args:
                matches.append({i for i, (text, unquoted, quoted, _) in enumerate(raw, 1)
                                if quoted and not unquoted and not splits_words(text)})
    return set.intersection(*matches) if matches else set()


def query_expands(command, args):
    for seg in raw_segments(command) or []:
        parsed = gh_git_args(seg)
        if not parsed or parsed == "__any__" or parsed[0] != "gh":
            continue
        raw = parsed[1]
        if [word[0] for word in raw] != args:
            continue
        for name, value, i in api_option_values(["gh"] + args):
            if query_field(name, value) and i <= len(raw) and (raw[i - 1][1] or raw[i - 1][2]):
                return True
    return False


# 安全なオプション(SAFE_VALUE_OPTS)を値を取るものとして読むサブコマンド。ほかのサブコマンドでは、同じ名前が
# 値を取らない旗のことがある(`gh repo create -c` は --clone、`gh issue develop -c` は --checkout、`gh repo edit --template`)
SAFE_VALUE_SUBS = {("pr", "create"), ("pr", "edit"), ("pr", "comment"), ("pr", "close"), ("pr", "review"),
                   ("issue", "create"), ("issue", "edit"), ("issue", "comment"), ("issue", "close"),
                   ("release", "create"), ("release", "edit"), ("api",)}


def gh_safe_value_opts(sub):
    if sub == ("pr", "review"):
        return {"-b", "--body", "-F", "--body-file"}
    if sub in REOPEN_SUBS:
        return {"-c", "--comment"}
    if sub not in SAFE_VALUE_SUBS:
        return set()
    if sub in (("pr", "create"), ("issue", "create")):
        return SAFE_VALUE_OPTS - {"-c"}
    if sub in (("pr", "close"), ("issue", "close")):
        return SAFE_VALUE_OPTS - {"--template"}
    return SAFE_VALUE_OPTS - {"--template", "-c"}


def gh_value_opts(sub):
    if sub == ("pr", "review"):
        return set(REVIEW_LONG_VALUES) | {"-" + letter for letter in REVIEW_VALUES}
    return GH_VALUE_OPTS | gh_safe_value_opts(sub)


def splits_words(text):
    """引用符の中でも、いくつもの語に分かれうる展開を含むか(bash の "$@"・"${A[@]}"・"${A[@]:0}"・"${!R}"、
    zsh の "$A[@]"・"${(@)A}" など)。コマンド置換の中(`$(cat <<'EOF' …)` の本文)は見ない。"""
    out, i, depth = [], 0, 0
    while i < len(text):  # 釣り合いの取れた $( … ) の中だけを落とす(`"$(:)$@$(:)"` の $@ は残す)
        if text.startswith("$(", i):
            depth += 1
            i += 2
            continue
        if depth and text[i] == "(":
            depth += 1
        elif depth and text[i] == ")":
            depth -= 1
        elif not depth:
            out.append(text[i])
        i += 1
    return bool(re.search(r"\$\{?[@*=~^]|\[[@*]\]|\$\{[!(]|\$\w+\[", "".join(out)))


def expands_risky(command, cwd=None):
    """gh・git push の区切りで、シェルの展開がサブコマンドやオプションを変えうるか。

    git push の区切りの展開は、どれも当てる(`$F` が --force や main になりうる)。gh の区切りでは、引用符の外の
    展開(語分割・グロブ・ブレース展開)は当て、引用符の中の展開は、サブコマンドの2語にあるか、展開から始まる語が
    SAFE_VALUE_OPTS の値でも、読むだけのサブコマンドの引数でもないときに当てる。
    """
    # 入口は、引用符と行の継ぎを外した字面で見る(`g''h`・`g"h"`・`g\<改行>h` も bash は gh と読む)
    if not (mentions_git_gh(command) or MENTIONS_GIT_GH.search(command_text(command))):
        return False
    # 引用符の外の字面。空白の無い引用(`'setopt'`・`"set"`)と \ は外して名前として読む
    unquoted = re.sub(r"\\(.)", r"\1", re.sub(r"'([^'\s]*)'|\"([^\"\s]*)\"", r"\1\2", command))
    bare = re.sub(r"'[^']*'|\"(?:[^\"\\]|\\.)*\"", "", strip_heredocs(unquoted)[0])
    if re.search(r"setopt|emulate|shopt|\bset\b[^;&|\n]*\s[-+][\w$]*[oAa$]|\$\{\w+:{0,2}=|\$\{\([^)]*P|\bstrftime\b|(?:^|[\s;&|({])options\s*(?:\[|\+?=)|\bprint\s+-v"
                 r"|\btypeset\s+\S*\$|\bread\s+-\w*[aA]", bare):
        return True  # シェルの読み方(extendedglob・braceccl・extglob など)を変えたあとの git・gh
    if "$'" in command or shift_in_brackets(re.sub(r"'[^']*'|\"(?:[^\"\\]|\\.)*\"", "q", command)) \
            or re.search(r"(?:^|[\s;&|(])function\s|\(\s*\)", bare.replace("\\\n", "")) \
            or (re.search(r"(?:^|[\s;&|(])(?:case|for|select)\s", bare) and "(" in bare) \
            or re.search(r"(?:^|[\s;&|(])functions\s*(?:\[|\+?=)", bare) \
            or comment_trouble(strip_heredocs(command)[0]) or odd_heredoc(command) or heredoc_misread(command):
        # ANSI-C の引用(`$'a\''`)、算術・添字の中の `<<`(heredoc と読み違える)、関数の定義(`function f { … }`・
        # 空の `()`・zsh の `functions[f]=`)、case・for の `(`、引用符や括弧を含むコメント、区切りが1語でない
        # heredoc は、hook の読み方がシェルとずれる。形を一つずつ数えずに、まとめて上げる
        return True
    stripped, bodies = strip_heredocs(command)
    subs = substitutions(stripped)
    segs = raw_segments(command)
    if segs is None or subs is None:
        return True
    # コマンド置換の中と、シェルが展開する heredoc の本文の置換も、同じに見る(`echo $(gh pr "$S" 3)`)
    if any(expands_risky(body, cwd) for body in subs + bodies if body != "__unreadable__"):
        return True
    if "__unreadable__" in bodies:
        return True
    for seg in segs:
        rest = gh_git_args(seg)
        if rest is None:
            continue
        if rest == "__any__":
            return True
        head, rest = rest
        if head == "git":
            k2 = 0
            while k2 < len(rest) and rest[k2][0].startswith("-") and not (rest[k2][1] or rest[k2][2]):
                k2 += 2 if rest[k2][0] in GIT_VALUE_GLOBALS else 1
            # サブコマンドの位置とその前(前置きのオプションの値も。`git -c "$@"`)の展開
            if any(w[1] or w[2] for w in rest[:k2 + 1]):
                return True  # `P=push; git "$P" --force origin main`
            if k2 < len(rest) and rest[k2][0] == "push" and any(w[1] or w[2] for w in rest[k2 + 1:]):
                return True
            continue
        pos, j = [], 0
        while j < len(rest) and len(pos) < 2:
            if rest[j][0] in ("-R", "--repo"):
                j += 2
                continue
            if rest[j][1] or rest[j][2] or (rest[j][0] and not rest[j][0].startswith("-")):
                pos.append(j)  # 空の語は cobra と同じく飛ばす
            j += 1
        if pos and canonical_gh((rest[pos[0]][0],))[0] not in GH_SUBCOMMANDS:
            pos = pos[:1]  # 1語のコマンド。2語目は引数
        last = pos[-1] if pos else len(rest) - 1
        if any(w[1] or w[2] for w in rest[:last + 1]):
            return True  # サブコマンドの2語とその前(`gh -R "$@"` の値も)の展開
        sub = canonical_gh(tuple(rest[p][0] for p in pos))
        if sub in GH_READ_SUBS:
            continue  # 読むだけのサブコマンドは、あとの語が分かれたりグロブになったりしても読むだけのまま
        if any(w[1] for w in rest[last + 1:]):
            return True
        # 引用符の中でも、いくつもの語に分かれる展開がある(安全なオプションの値の位置でも、ラベルや出し先を足せる)
        if any(w[2] and splits_words(w[0]) for w in rest[last + 1:]):
            return True
        # オプションと値を前から組にして読む。安全なオプション(`=` の無い `--title` など)の次の語は、`-` で
        # 始まっても pflag が値として読むので飛ばす(`--body --title "$L"` の "$L" は新しい語)。`--title=x "$L"`
        # の "$L" も新しい語。展開を持つ語は、展開から始まるか `-` で始まる(`"-$X"`・`"--add-$L"`)なら当てる
        # 安全なオプションでも、サブコマンドによっては値を取らない旗(`gh repo edit --template` は bool)。
        # 硬い柵のある repo edit では飛ばさず、--template は値を取る create のときだけ飛ばす
        # そのため、安全な値として飛ばすのは、本文・題・jq を取ると分かっているサブコマンドだけにする。-c は close の --comment だけ
        safe = gh_safe_value_opts(sub)
        values = gh_value_opts(sub)
        j = last + 1
        while j < len(rest):
            w = rest[j]
            if w[0] in values - safe and not w[2]:
                j += 1  # 次の語はこのオプションの値。値そのものは下の判定にかける(安全なオプションの名前でも)
                if j < len(rest) and rest[j][2] and (rest[j][3] or rest[j][0].startswith("-")):
                    return True
                j += 1
                continue
            if w[0] in safe and not w[2]:
                j += 2  # 値の語の分かれる展開は上で当てた
                continue
            if "=" in w[0] and w[0].split("=", 1)[0] in safe:
                j += 1  # `--body="$(cat body.md)"`:引用符の中の展開は値のまま(引用符の外の展開は上で当てた)
                continue
            if sub in REOPEN_SUBS and w[0].startswith("-c") and len(w[0]) > 2:
                j += 1  # `-c"$MSG"`: -c は後続の文字をコメント値にする
                continue
            if sub == ("pr", "review"):
                body = re.fullmatch(r"-[acrh]*[bF](.*)", w[0], re.S)
                if body:
                    j += 1 if body[1] else 2
                    continue
            if w[2] and (w[3] or w[0].startswith("-")):
                return True
            j += 1
    return False


GH_RETARGETS = {("pr", "checkout"), ("repo", "fork"), ("repo", "set-default"), ("repo", "clone"), ("repo", "create")}
STATE_CHANGERS = {"clone", "init"}
CHECKOUT_PATH_FLAGS = {"-q", "--quiet", "-f", "--force", "--ours", "--theirs", "-m", "--merge", "-p", "--patch"}
BRANCH_UPSTREAM_OPTIONS = ("set-upstream-to", "unset-upstream", "track")
BRANCH_NAME_OPTIONS = ("move", "copy")
GIT_BRANCH_STABLE = set("""
    status log diff show add commit restore reset stash fetch tag blame grep ls-files ls-tree
    rev-parse rev-list describe shortlog cat-file show-ref for-each-ref reflog merge cherry-pick revert
    rm mv clean notes am apply format-patch help version pull push
""".split())
REBASE_VALUE_OPTIONS = {"--onto", "--strategy", "--strategy-option", "--empty", "--whitespace", "--trailer", "--exec"}
REBASE_FLAGS = set("""
    keep-base verify quiet verbose stat signoff committer-date-is-author-date reset-author-date
    ignore-whitespace force-rebase ff continue skip abort quit edit-todo show-current-patch
    apply merge interactive rerere-autoupdate autosquash update-refs gpg-sign autostash
    rebase-merges fork-point root reschedule-failed-exec reapply-cherry-picks
""".split())
BRANCH_QUERY_FLAGS = {"--", "--delete", "--list", "--all", "--remotes", "--verbose", "--show-current"}
BRANCH_QUERY_VALUES = {"--format", "--sort", "--points-at", "--contains", "--no-contains", "--merged", "--no-merged"}
SUBMODULE_CHANGERS = {"add", "update", "init", "set-url", "set-branch", "sync"}
READ_ONLY_COMMANDS = set("""
    cat head tail grep rg ls stat file wc test [ echo printf diff cmp
    find tree du realpath readlink basename dirname which type
""".split())
FIND_ACTIONS = {"-exec", "-execdir", "-ok", "-okdir", "-delete", "-fprint", "-fprint0", "-fprintf", "-fls"}


def reads_or_reports(head, args):
    if head == "find":
        return not FIND_ACTIONS.intersection(args)
    if head == "rg":
        return not any(arg.partition("=")[0] in {"--pre", "--pre-glob"} for arg in args)
    if head == "orca":
        return args[:2] in (["orchestration", "ask"], ["orchestration", "send"], ["orchestration", "reply"])
    return head in READ_ONLY_COMMANDS


def changes_branch(sub, args):
    options = args[:args.index("--")] if "--" in args else args
    if sub == "switch":
        return True
    if sub == "checkout":
        if len(args) <= len(options) + 1:
            return True  # パスの前の -- と、その後ろにパスが必要。
        flags = [word for word in options if word.startswith("-")]
        return (any(flag not in CHECKOUT_PATH_FLAGS for flag in flags)
                or any(map(has_expansion, options)) or len(options) - len(flags) > 1)
    if sub == "branch":
        return any(git_option_matches(w, "mMcC", BRANCH_NAME_OPTIONS) for w in options) or (
            any(not w.startswith("-") for w in args) and all(
                not w.startswith("-") or w in {"--", "-q", "--quiet", "-f", "--force", "--no-track"} for w in args))
    return False


def rebase_changes_branch(args):
    """ブランチを切り替える第2位置引数(--root の場合は第1)を探す。"""
    positions, root = 0, False
    tail = iter(args)
    for word in tail:
        if word == "--":
            positions += sum(1 for _ in tail)
            break
        if word == "-" or not word.startswith("-"):
            positions += 1
            continue
        name, eq, _ = word.partition("=")
        if name in REBASE_VALUE_OPTIONS:
            if not eq and next(tail, None) is None:
                return True
        elif word.startswith("--") and name[2:].removeprefix("no-") in REBASE_FLAGS:
            if name in {"--root", "--no-root"}:
                root = name == "--root"
        elif re.fullmatch(r"-[qvnmifr]+", word):
            continue
        elif match := re.fullmatch(r"-[qvnmifr]*([sXCxS])(.*)", word):
            flag, attached = match.groups()
            if flag != "S" and not attached and next(tail, None) is None:
                return True
        else:
            return True
    return positions > (0 if root else 1)


def changes_implicit_push_state(sub, args):
    if sub in {"fetch", "pull"}:
        options = args[:args.index("--")] if "--" in args else args
        return any(git_option_matches(word, "", ("set-upstream",)) for word in options)
    if sub == "stash":
        return next((word for word in args if not word.startswith("-")), "") == "branch"
    if sub in GIT_BRANCH_STABLE:
        return False
    if sub == "config":
        action, keys = git_config_action(args)
        return action != "read" and not (action == "write" and keys and all(map(safe_config_key, keys)))
    if sub == "remote":
        return changes_git_state(sub, args)
    if sub == "checkout":
        return changes_branch(sub, args)
    if sub == "branch":
        if changes_git_state(sub, args) or changes_branch(sub, args):
            return True
        for word in args:
            if word == "--":
                break
            if (word.startswith("-") and word not in BRANCH_QUERY_FLAGS
                    and word.partition("=")[0] not in BRANCH_QUERY_VALUES and not re.fullmatch(r"-[dDlarv]+", word)):
                return True
        return False
    if sub == "rebase":
        return rebase_changes_branch(args)
    return True


def changes_git_state(sub, args):
    options = args[:args.index("--")] if "--" in args else args
    pos = [w for w in args if not w.startswith("-")]
    if sub in STATE_CHANGERS:
        return True
    if sub == "branch":
        return any(git_option_matches(w, "ut", BRANCH_UPSTREAM_OPTIONS) for w in options)
    if sub == "remote":
        rest = [w for w in args if w != "-v"]
        return bool(rest) and rest[0] not in {"show", "get-url", "list"}
    if sub == "config":
        return git_config_action(args)[0] != "read"
    if sub == "symbolic-ref":
        i, count = 0, 0
        while i < len(args):
            if args[i] == "--":
                count += len(args) - i - 1
                break
            if not args[i].startswith("-"):
                count += 1
            i += 2 if args[i] == "-m" else 1
        return count >= 2
    if sub == "worktree":
        return pos[:1] == ["add"]
    if sub == "submodule":
        return bool(pos) and pos[0] in SUBMODULE_CHANGERS
    return sub == "update-ref" and "HEAD" in args


def path_pattern(word):
    return any(c in word for c in "*?[") or bool(re.search(r"\{[^{}]*(?:,|\.\.)[^{}]*\}", word))


def metadata_path(word, patterns=True):
    key, eq, value = word.partition("=")
    path = value if eq and (key.startswith("-") or re.fullmatch(r"[A-Za-z_]\w*", key)) else word
    path = path.lower().rstrip("/")
    parts = path.split("/")
    hidden_pattern = patterns and path_pattern(path) and any(
        (part.startswith(".") and part not in {".", ".."}) or re.search(r"[{,]\.", part)
        for part in parts)
    return (hidden_pattern or ".git" in parts
            or any(pair == (".config", "gh") for pair in zip(parts[:-1], parts[1:-1]))
            or tuple(parts[-2:]) in {(".config", "git"), (".config", "gh")}
            or tuple(parts[-2:]) in {("gh", "hosts.yml"), ("gh", "config.yml")}
            or path.endswith((".gitmodules", ".gitconfig"))
            or tuple(parts[-2:]) in {("git", "config"), ("git", "attributes"), ("git", "ignore")})


def has_expansion(word):
    return "$" in word or "`" in word


def changes_metadata(redirects):
    return any(">" in op and (metadata_path(target) or has_expansion(target)) for op, target in redirects)


GIT_MESSAGE_COMMANDS = {"commit", "tag", "notes", "merge", "revert", "cherry-pick", "stash"}


def git_path_args(sub, args):
    """本文・本文ファイル・再利用するコミットの指定をパスの判定から外す。"""
    tail = iter(args)
    short_values = "mFcC" if sub == "commit" else "mF"
    for word in tail:
        if word == "--" or sub not in GIT_MESSAGE_COMMANDS:
            yield word
            yield from tail
            return
        name, eq, _ = word.partition("=")
        if name in {"--message", "--file"} or (sub == "commit" and name in {"--reedit-message", "--reuse-message"}):
            if not eq:
                next(tail, None)
            continue
        short = re.fullmatch(rf"-[A-Za-z]*?[{short_values}](.*)", word)
        if short:
            if not short[1]:
                next(tail, None)
            continue
        yield word


def git_writes_metadata(sub, args):
    """git 自身が書く出力先だけを見る。push の -o は出力先ではない。"""
    tail = git_path_args(sub, args)
    bundled = {"format-patch": "nNskp", "archive": "vl0123456789"}.get(sub, "")
    for word in tail:
        if word == "--":
            break
        name, eq, value = word.partition("=")
        if name in {"--output", "--output-directory"}:
            path = value if eq else next(tail, "")
        elif sub != "push" and (short := re.fullmatch(rf"-[{bundled}]*o(.*)" if bundled else r"-o(.*)", word)):
            path = short[1].removeprefix("=") if short[1] else next(tail, "")
        else:
            continue
        if metadata_path(path) or has_expansion(path):
            return True
    return False


def gh_has_metadata_args(words, sub):
    """既知の本文・コメントなどの値を、作業場所やファイルのパスとして見ない。"""
    safe = gh_safe_value_opts(sub)
    takes_value = gh_value_opts(sub)
    # API の URL や query のブレースは、ローカルファイルのパスではない。
    patterns = sub not in GH_READ_SUBS and sub != ("api",)
    args = iter(words[1:])
    for word in args:
        if word == "--":
            return any(metadata_path(arg, patterns=patterns) for arg in args)
        name, eq, _ = word.partition("=")
        if name in safe:
            if not eq:
                next(args, None)
            continue
        if len(word) > 2 and word[:2] in safe and not word.startswith("--"):
            continue
        if metadata_path(word, patterns=patterns) or (word in takes_value and metadata_path(next(args, ""), patterns=patterns)):
            return True
    return False


GIT_READ_ONLY = set("""
    status log diff diff-tree show blame grep ls-files ls-tree rev-parse rev-list describe shortlog cat-file
    show-ref for-each-ref reflog ls-remote help version
""".split())


def git_metadata_args(sub, args):
    """設定を書き換える出力先になりうる位置引数を見る。"""
    if sub != "format-patch" and sub in GIT_BRANCH_STABLE | GIT_READ_ONLY:
        return False
    tail = git_path_args(sub, args)
    for arg in tail:
        if arg == "--":
            return sub != "checkout" and any(map(metadata_path, tail))
        if not arg.startswith("-") and metadata_path(arg):
            return True
    return False


FILE_WRITERS = {"cp", "mv", "tee", "dd", "sed", "ln", "install", "rsync", "ditto", "patch", "truncate", "perl"}


def creates_tag(args):
    """タグを列挙・削除・検証する形以外は、タグを作りうる。"""
    for arg in args:
        if arg == "--":
            break
        if arg[:2] in {"-l", "-d", "-v"} or (
                arg.startswith("--") and git_option_matches(arg, "", ("list", "delete", "verify"))):
            return False
        if arg[:2] in {"-m", "-F", "-u"} or arg.partition("=")[0] in {"--message", "--file", "--local-user"}:
            return True  # このあとの語はオプションに見えても値になりうる。
    return bool(args)


def push_after_tag(command, cwd=None):
    text = command_text(command)
    if "tag" not in text or "push" not in text:
        return False
    subcommands = set()
    for part, _, _ in judged(command, cwd) or []:
        words = [word for word in part if not word.startswith("__via__:")]
        if words[0] == "git":
            _, rest = git_args(words, cwd)
            if rest and (rest[0] == "push" or rest[0] == "tag" and creates_tag(rest[1:])):
                subcommands.add(rest[0])
    return subcommands == {"push", "tag"}


def retargets_push(command, cwd=None):
    """出し先を読む書き込みと、そこから読む状態を変える区切りの両方があるか。字面の順は見ない。"""
    moved = writes = branch_moved = reads_branch = False
    config_changed = gh_writes = False
    implicit_pushes = 0
    implicit_state_change = upstream_push = explicit_upstream_push = False
    for words, _, _ in judged(command, cwd) or []:
        inner = [w for w in words if not w.startswith("__via__:")]
        head = inner[0]
        moved |= changes_metadata(words.redirects)
        if head == "gh":
            sub = gh_sub(inner)
            moved |= gh_has_metadata_args(inner, sub)
            rest = inner[gh_sub_at(inner)[-1] + 1:] if sub else []
            if sub in GH_RETARGETS and (sub != ("repo", "set-default") or "--unset" in rest
                                        or any(not w.startswith("-") for w in rest)):
                moved = True
            if sub in REOPEN_SUBS | {("pr", "create"), ("pr", "review")} or (
                    sub == ("api",) and api_method(inner) != "GET"
                    and any("{owner}" in w or "{repo}" in w for w in rest)):
                writes = True
                gh_writes = True
                reads_branch |= sub != ("pr", "create")
        elif head == "git":
            _, rest = git_args(inner, cwd)
            if rest:
                sub, *args = rest
                if sub == "config":
                    config_changed |= changes_git_state(sub, args)
                    moved |= changes_implicit_push_state(sub, args)
                else:
                    moved |= changes_git_state(sub, args)
                moved |= git_writes_metadata(sub, args) or git_metadata_args(sub, args)
                branch_moved |= changes_branch(sub, args)
                if sub == "push":
                    writes = True
                    pos, sets_upstream = push_arguments(args)
                    implicit = (not pos or len(pos) < 2 or any(map(has_expansion, pos))
                                or any(map(ref_needs_branch, pos[1:])))
                    implicit_pushes += int(implicit)
                    upstream_push |= sets_upstream
                    explicit_upstream_push |= sets_upstream and not implicit
                else:
                    implicit_state_change |= changes_implicit_push_state(sub, args)
        elif head in DIRECTORY_COMMANDS:
            target = directory_target(inner)
            moved |= words.in_subshell or target is None or has_expansion(target) or metadata_path(target)
        elif words.auto_cd:
            moved = True
        elif not shell_has_command(inner) and not reads_or_reports(head, inner[1:]):
            moved |= any(metadata_path(word) or (head in FILE_WRITERS and has_expansion(word))
                         for word in inner[1:])
    # -u の push 自身は、別の暗黙の push があるときだけ出し先に影響しうる。
    return ((moved and writes) or (config_changed and gh_writes) or (branch_moved and reads_branch)
            or (implicit_pushes > 0 and (implicit_state_change or explicit_upstream_push))
            or (implicit_pushes > 1 and upstream_push))


def aliases_with_shell(command, cwd=None):
    if "alias" not in command_text(command) or not mentions_git_gh(command):
        return False
    defined = runs_shell = False
    for part, _, _ in judged(command, cwd) or []:
        words = [word for word in part if not word.startswith("__via__:")]
        defined |= bool(alias_values(words))
        runs_shell |= words[0] in {"eval", "source", "."} or shell_has_command(words)
        if defined and runs_shell:
            return True
    return False


WHOLE_CHECKS = (
    ("__risky_env__", risky_env, "許可表に無い環境変数を触るため、git・gh の出し先や流すコマンドを確かめられない"),
    ("__expands__", expands_risky, "gh・git push のサブコマンドやオプションが、シェルの展開(変数・コマンド置換・グロブ)で変わりうるので確かめられない"),
    ("__graphql_expands__", graphql_expands, "gh api graphql の引数や実行条件がシェルの展開で変わりうる"),
    ("__aliases_with_shell__", aliases_with_shell, "alias の定義とシェルで流すコマンドがあり、git・gh の流れ方を確かめられない"),
    ("__push_after_tag__", push_after_tag, "同じコマンド内でタグを作るため、タグの push かを確かめられない"),
    ("__retargets_push__", retargets_push, "同じコマンドにブランチや設定の変更(gh repo create など)があるため、git push・gh pr create・PR の再開や承認などの出し先を流す前に確かめられない"),
)


def opaque_command_text(words):
    if uncertain_command_name(words[0]):
        return " ".join(words[1:])
    if read_only_wrapped(words):
        return ""
    if words[0] == "__wrapped__" or (not shell_has_command(words) and opaque_git_gh(words)):
        return " ".join(words[1:])
    return ""


def approval_reason(part, words):
    head = words[0]
    if head != "gh":
        return ""
    sub = gh_sub(words)
    if sub == ("pr", "review"):
        modes, unreadable, _, expanded = review_reopen_options(words, quoted=part.quoted_review_args)
        if unreadable or "a" in modes or not modes.intersection({"c", "r"}) or expanded:
            return APPROVE_NEVER
    if sub == ("api",):
        endpoint = api_endpoint(words)
        route = api_route(endpoint)
        if graphql_route(route):
            if part.query_expanded or hidden_body(words) or opaque_query(words):
                return GRAPHQL_UNKNOWN
            if GRAPHQL_REVIEW.search(" ".join(words)) and approving_graphql(words):
                return APPROVE_NEVER
        elif possible_review_method(api_method(words)) and possible_rest_review(route) and approving_rest(words, endpoint):
            return APPROVE_NEVER
    return ""


def mentions_gh_operation(text, operation, stdin=False, explicit_review=False):
    separators = r"[;&|\n`]+" if stdin and operation == "review" else r"[;&|()\n`]+"
    for segment in re.split(separators, command_text(text)):
        if operation == "merge" and GRAPHQL_MERGE.search(segment):
            return True
        words = segment.split()
        # 不明な包みでは gh がパッケージ名や展開の先にあり、実行名が字面に出ないこともある。
        for i, word in enumerate(words):
            if word not in {"pr", "api"}:
                continue
            gh = ["gh"] + words[i:]
            if word == "pr":
                if gh_sub(gh) == ("pr", operation):
                    if stdin and operation == "review":
                        modes, unreadable, _, expanded = review_reopen_options(gh)
                        if not (unreadable or "a" in modes or (expanded and not explicit_review)) and modes.intersection({"c", "r"}):
                            continue
                    return True
                continue
            route = api_route(api_endpoint(gh))
            if operation == "merge":
                if re.search(r"/merges?(?:/|$)", route):
                    return True
            else:
                review_route = r"/pulls/[^/]+/reviews(?:/|$)" if explicit_review else r"/reviews(?:/|$)"
                if re.search(review_route, route, re.I) and (not stdin or approving_rest(gh, api_endpoint(gh))):
                    return True
                if graphql_route(route):
                    review_mutation = GRAPHQL_REVIEW.search(segment)
                    if explicit_review and not review_mutation:
                        continue
                    if not stdin or hidden_body(gh) or has_expansion(segment):
                        return True
                    if review_mutation:
                        if not re.search(r"\bevent\s*:\s*(?:COMMENT|REQUEST_CHANGES)\b", segment) or re.search(
                                r"\bAPPROVE\b", segment, re.I):
                            return True
                    elif not re.search(r"\bquery=(?:query|mutation)\s*(?:\{|[A-Za-z_(])", segment):
                        return True
                elif not stdin and GRAPHQL_REVIEW.search(segment):
                    return True
    return False


def prohibited_operation(command, explicit_review=True):
    if mentions_gh_operation(command, "merge"):
        return MERGE_NEVER
    if mentions_gh_operation(command, "review", stdin=True, explicit_review=explicit_review):
        return APPROVE_NEVER
    return ""


def task_bash(command, cwd):
    env_names = risky_env(command, cwd)
    parts = judged(command, cwd, bool(env_names))
    # 全体の字面を調べるときは、シェルでないと分かっている読み手に渡した heredoc の本文(データ)を外す
    scanned = without_data_heredocs(command, cwd)
    if parts is None:
        if reason := prohibited_operation(scanned):
            return "never", reason
        return "ask-up", "コマンドを読めなかった"
    for _, verdict, why in parts:
        if verdict == "never":
            return verdict, why
    reasons = []
    for tag, hit, why in WHOLE_CHECKS:
        result = env_names if tag == "__risky_env__" else hit(scanned, cwd)
        if not result:
            continue
        if tag == "__risky_env__":
            names = set(result) - {UNKNOWN_ENV}
            if UNKNOWN_ENV in result:
                names.add("名前や設定ファイルを読めないもの")
            why += f"({'・'.join(sorted(names))})"
        reasons.append(why)
    reasons += [why for _, verdict, why in parts if verdict == "ask-up"]
    if reasons:
        whole_reason = prohibited_operation(scanned)
        if whole_reason == MERGE_NEVER:
            return "never", whole_reason
        unwrapped = [[word for word in part if not word.startswith("__via__:")] for part, _, _ in parts]
        opaque = list(filter(None, map(opaque_command_text, unwrapped)))
        if any(mentions_gh_operation(value, "merge") for value in opaque):
            return "never", MERGE_NEVER
        if any(mentions_gh_operation(value, "review") for value in opaque):
            return "never", APPROVE_NEVER
        for (part, _, _), words in zip(parts, unwrapped):
            if reason := approval_reason(part, words):
                return "never", reason
        if whole_reason:
            return "never", whole_reason
        return "ask-up", "。".join(dict.fromkeys(reasons))
    return "ok", ""


def outward_parts(command, cwd):
    """判定で止まる区切りだけを、語の列で返す(控えとの照合はこの範囲で比べる)。"""
    parts = judged(command, cwd)
    if parts is None:
        return [["__raw__", command.strip()]]  # 読めないコマンドは、控えと字面で比べる
    out = [w for w, verdict, _ in parts if verdict != "ok"]
    got = env_words(command, cwd=cwd)
    if out and got and got[0]:
        # 環境変数を触るなら、値(GH_TOKEN=$(ghtkn get …) の app、GH_CONFIG_DIR=… の場所)ごと字面で比べる。
        # 承認と違うトークンやログインで流すのを別と見るため
        out.append(["__env__", strip_redirects(command)])
    for tag, hit, _ in WHOLE_CHECKS:
        if hit(command, cwd):
            out.append([tag, strip_redirects(command)])  # 中身を確かめられないので字面で比べる
    return out


def strip_redirects(command):
    return re.sub(r"\s*\d?>&\d+\s*$", "", command.strip())


def same_outward(approved, command, cwd):
    a, c = outward_parts(approved, cwd), outward_parts(command, cwd)
    return bool(a) and a == c


def take_approval(command, worktree):
    """このタスクの worktree あての承認の控えに、外向きの操作の部分が同じものがあれば消して返す。"""
    d = os.path.join(STATE, "approvals")
    try:
        names = sorted(os.listdir(d))
    except OSError:
        return None
    for n in names:
        p = os.path.join(d, n)
        try:
            with open(p) as f:
                rec = json.load(f)
        except (OSError, ValueError):
            continue
        own = rec.get("worktree") and worktree and \
            os.path.realpath(os.path.expanduser(rec["worktree"])) == os.path.realpath(worktree)
        if own and same_outward(rec.get("command", ""), command, worktree):
            os.remove(p)
            return rec
    return None


def in_git_repo(path):
    d = path if os.path.isdir(path) else os.path.dirname(path) or "."
    while d and not os.path.isdir(d):
        d = os.path.dirname(d)
    return run(["git", "-C", d, "rev-parse", "--is-inside-work-tree"], None) == "true"


def session_role(ev):
    """役はセッションの始まりに決めて控え、あとは session_id で引く(cd しても役が外れないように)。"""
    env = os.environ.get("ORCA_DESK_ROLE", "")
    if env in ROLES:
        return env  # 起動のときに決めた役は、そのプロセスのあいだずっと保つ
    sid = ev.get("session_id") or ""
    desk = load_json("desk.json", {})
    if sid and desk.get("concierge") == sid:
        return "concierge"  # 窓口は指名されたセッションだけ。毎回 desk.json を見る(引き継ぎで外れるように)
    role = own_role(ev, sid)
    pending = desk.get("clearing") or {}
    if (not role and sid and ev.get("hook_event_name") == "SessionStart" and ev.get("source") == "clear"
            and pending.get("from") == desk.get("concierge")
            and pending.get("orcaSession") == os.environ.get("ORCA_AGENT_SESSION_ID", "")
            and time.time() - pending.get("ts", 0) < CLEAR_WINDOW):
        # 窓口のセッションが /clear したときだけ(SessionEnd で印を残している)、窓口を新しい id に付け替える
        update_desk({"concierge": sid, "clearing": None})
        log("concierge", f"/clear moved the concierge: {pending.get('from')} -> {sid}")
        return "concierge"
    return role


CLEAR_WINDOW = 120  # SessionEnd(clear)の印を、続く SessionStart(clear)が引き取れる秒数


def mark_clearing(ev):
    """窓口のセッションが /clear で終わるとき、続く新しい session_id が引き取れるよう印を残す。"""
    sid = ev.get("session_id") or ""
    if ev.get("reason") != "clear" or not sid or load_json("desk.json", {}).get("concierge") != sid:
        return
    update_desk({"clearing": {"from": sid, "orcaSession": os.environ.get("ORCA_AGENT_SESSION_ID", ""),
                              "ts": time.time()}})
    log("concierge", f"/clear from {sid}")


def own_role(ev, sid):
    """窓口の指名を除いた、このセッションの役(作業場所から決めて控えたもの)。"""
    rec = load_json("sessions.json", {}).get(sid)
    fresh = ev.get("hook_event_name") == "SessionStart" and ev.get("source") in (None, "startup")
    if fresh or not isinstance(rec, dict):
        role = resolve_role(ev.get("cwd"))
        if sid:  # 役の無いセッションも控える(あとで cd しても役が付かないように)
            remember_session(sid, {"role": role, "cwd": ev.get("cwd") or os.getcwd()})
        return role
    role = rec.get("role", "")
    return "" if role == "concierge" else role


CLAIM = ("orca-desk", "claim-concierge")
CLAIM_FLAGS = {"--run": "run", "--coordinator": "coordinator", "--coordinator-session": "coordinatorSession"}
SESSION_ID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")


def session_address(value):
    """`orca_session_id:<uuid>` か `<uuid>` を `orca_session_id:<uuid>` にする。形が違えば None。"""
    v = str(value or "").strip()
    if v.startswith("orca_session_id:"):
        v = v[len("orca_session_id:"):]
    return f"orca_session_id:{v}" if SESSION_ID.fullmatch(v) else None


def claim_args(command):
    """コマンド全体が `: orca-desk claim-concierge --run <id> [--coordinator <dispatch>]
    [--coordinator-session <orca_session_id:…>]` だけなら、その引数を返す(キーは run・coordinator・coordinatorSession)。

    ほかのコマンドと混ぜたもの、heredoc の本文やコマンド置換の中に書いたものは指名と見なさない。
    """
    if "\n" in command.strip() or re.search(r"`|\$\(|<<", command):
        return None
    segs = segments(command) or []
    if len(segs) != 1:
        return None
    for words in segs:
        if words[:1] == [":"] and tuple(words[1:3]) == CLAIM:
            args, rest = {}, words[3:]
            for i, w in enumerate(rest):
                if w in CLAIM_FLAGS and i + 1 < len(rest):
                    args[CLAIM_FLAGS[w]] = rest[i + 1]
            return args
    return None


def update_desk(values):
    """desk.json に values を書き足す(ロックを取って読み直してから入れ替える)。前の値を返す。"""
    os.makedirs(STATE, exist_ok=True)
    with open(os.path.join(STATE, "desk.lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        desk = load_json("desk.json", {})
        before = dict(desk)
        desk.update(values)
        desk["at"] = datetime.now().isoformat(timespec="seconds")
        tmp = os.path.join(STATE, f"desk.json.{os.getpid()}")
        with open(tmp, "w") as f:
            json.dump(desk, f, indent=2)
        os.replace(tmp, os.path.join(STATE, "desk.json"))
    return before


def claim_concierge(ev, args):
    """このセッションを窓口にする。前の窓口は、次の hook から窓口でなくなる。"""
    values = {k: v for k, v in args.items() if v and k != "coordinatorSession"}
    session = session_address(args.get("coordinatorSession"))
    if session:
        values["coordinatorSession"] = session
    elif values.get("coordinator"):
        # 束ね役を立て直したのにセッションが無ければ、前の束ね役のセッションを残さない
        # (merged-cards が coordinator の dispatch から引き直す)
        values["coordinatorSession"] = None
    values["concierge"] = ev.get("session_id")
    values["clearing"] = None
    before = update_desk(values)
    log("concierge", f"claim (before={before.get('concierge')}) {args}")
    name_concierge_tab(before)


CONCIERGE_TAB = "窓口"


def chat_title(orca, session):
    """チャットのタブの名前。閉じている・読めないときは None。"""
    out = run([orca, "agent", "show", session, "--json"], None, timeout=5)
    try:
        places = (json.loads(out).get("result") or {}).get("places") or []
    except (TypeError, ValueError, AttributeError):
        return None
    titles = [p.get("title") for p in places if isinstance(p, dict) and isinstance(p.get("title"), str)]
    return titles[0] if titles else None


def rename_chat(orca, session, name):
    return run([orca, "chat", "rename", "--session", session, "--name", name, "--json"], None, timeout=5) is not None


def name_concierge_tab(before):
    """窓口のチャットのタブを「窓口」にし、引き継ぎなら前の窓口のタブを指名の前の名前に戻す。

    添えもの。Orca の外のセッション(ORCA_AGENT_SESSION_ID が無い)や、orca が無い・失敗・時間切れのときは
    黙って何もしない。指名そのもの(desk.json)はもう書いてある。
    """
    try:
        # chat rename は `orca_session_id:` の付かない uuid だけを受ける
        me = (session_address(os.environ.get("ORCA_AGENT_SESSION_ID", "")) or "")[len("orca_session_id:"):]
        orca = orca_bin()
        if not orca:
            return
        prev, prev_title = before.get("conciergeOrcaSession"), before.get("conciergeTitle")
        title = None
        if me and prev == me:
            title = prev_title  # 同じチャットでの指名し直し(束ね役の立て直しなど)。控えた名前を保つ
        elif me:
            title = chat_title(orca, me)
            if title == CONCIERGE_TAB:
                title = None  # 元の名前は分からない。戻すときは何もしない
        update_desk({"conciergeOrcaSession": me or None, "conciergeTitle": title})
        if me:
            ok = rename_chat(orca, me, CONCIERGE_TAB)
            log("concierge", f"tab rename {me} ok={ok}")
        if prev and prev != me and prev_title and chat_title(orca, prev) == CONCIERGE_TAB:
            # 前の窓口のチャットが開いていて、名前が「窓口」のままのときだけ戻す(閉じた・手で変えたものは触らない)
            ok = rename_chat(orca, prev, prev_title)
            log("concierge", f"tab restore {prev} ok={ok}")
    except Exception:
        pass


def session_cwd(ev):
    """セッションが始まった作業場所(タスクなら、その worktree)。"""
    rec = load_json("sessions.json", {}).get(ev.get("session_id") or "")
    return rec.get("cwd") if isinstance(rec, dict) else ev.get("cwd")


def remember_session(sid, value):
    """sessions.json に足す。並行するセッションの書き込みで控えが消えないよう、ロックを取って読み直してから入れ替える。"""
    try:
        os.makedirs(STATE, exist_ok=True)
        with open(os.path.join(STATE, "sessions.lock"), "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            roles = load_json("sessions.json", {})
            roles.pop(sid, None)
            roles[sid] = value
            while len(roles) > 1000:  # 古いものから捨てる
                roles.pop(next(iter(roles)))
            tmp = os.path.join(STATE, f"sessions.json.{os.getpid()}")
            with open(tmp, "w") as f:
                json.dump(roles, f)
            os.replace(tmp, os.path.join(STATE, "sessions.json"))
    except OSError:
        pass


def orca_bin():
    """orca の実行ファイル。Orca が渡す環境変数を先に見て、無ければ PATH から探す。見つからなければ None。"""
    cmd = os.environ.get("ORCA_CLI_COMMAND", "")
    if cmd and os.path.isfile(cmd) and os.access(cmd, os.X_OK):
        return cmd
    bindir = os.environ.get("ORCA_CLI_BIN_DIR", "")
    if bindir and os.access(os.path.join(bindir, "orca"), os.X_OK):
        return os.path.join(bindir, "orca")
    return shutil.which("orca")


PR_URL = re.compile(r"https://github\.com/[^/\s]+/[^/\s]+/pull/(\d+)")


def created_pr(command, response):
    """コマンドに gh pr create があり、その出力に PR の URL があれば、PR の番号を返す。"""
    if not any(os.path.basename(w[0]) == "gh" and gh_sub(w) == ("pr", "create")
               for w in segments(strip_heredocs(command)[0]) or []):
        return None
    if isinstance(response, dict):
        out = "\n".join(str(response.get(k) or "") for k in ("stdout", "output"))
    else:
        out = str(response or "")
    nums = PR_URL.findall(out)
    return nums[-1] if nums else None


def mark_in_review(ev):
    """タスクのセッションで gh pr create が通ったら、その worktree のカードを in-review にして PR を付ける。

    ボードの更新は添えもの。失敗しても黙って終え、コマンドの結果や判定には影響させない。
    """
    try:
        inp = ev.get("tool_input") or {}
        pr = created_pr(inp.get("command", ""), ev.get("tool_response"))
        orca = pr and orca_bin()
        if not orca:
            return
        where = session_cwd(ev) or ev.get("cwd") or os.getcwd()
        worktree = run(["git", "rev-parse", "--show-toplevel"], where) or where
        ok = run([orca, "worktree", "set", "--worktree", f"path:{worktree}",
                  "--workspace-status", "in-review", "--pr", pr, "--json"], worktree) is not None
        log("task", f"board in-review pr={pr} ok={ok}")
    except Exception:
        pass


def install_bin():
    """bin/merged-cards を状態ディレクトリに写す。添えものなので、失敗しても黙って終える。"""
    try:
        if not os.path.isfile(os.path.join(STATE, "config.json")):
            return
        src = os.path.join(HERE, "..", "bin", "merged-cards")
        dst = os.path.join(STATE, "bin", "merged-cards")
        with open(src, "rb") as f:
            body = f.read()
        try:
            with open(dst, "rb") as f:
                if f.read() == body:
                    return
        except OSError:
            pass
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        tmp = f"{dst}.{os.getpid()}"
        with open(tmp, "wb") as f:
            f.write(body)
        os.chmod(tmp, 0o755)
        os.replace(tmp, dst)
    except Exception:
        pass


UPDATE_STEPS = {
    "coordinator": "抱えているタスクが無い手の空いたときに、窓口に ask で「束ね役を立て直してほしい」と上げる"
                   "(タスクは何もしなくてよい。新しく立てたタスクは新しい版で始まる)。",
    "concierge": "区切りのよいところで、ユーザーに /reload-plugins を頼む。束ね役から立て直しを頼まれたら立て直す。"
                 "PR の段階で急ぎ(安全にかかわる hook の直し)と決めた版なら、区切りを待たずにすぐ立て直す"
                 "(スキルの「版が上がったとき」)。",
}


def version_key(v):
    """"0.3.7" を (0, 3, 7) にする。数字と点だけの形でなければ None。"""
    if not isinstance(v, str) or not re.fullmatch(r"\d+(\.\d+)*", v):
        return None
    return tuple(int(x) for x in v.split("."))


def own_version():
    """この hook が入っているプラグインの版(.claude-plugin/plugin.json の version)。"""
    with open(os.path.join(HERE, "..", ".claude-plugin", "plugin.json")) as f:
        return json.load(f)["version"]


def installed_version(cwd):
    """installed_plugins.json の orca-desk の版。決まらなければ None。

    キーは "orca-desk@<マーケットプレイス>"。いくつかあるときは、この hook のキャッシュの場所
    (…/cache/<マーケットプレイス>/orca-desk/<版>)と同じマーケットプレイスのものを使い、当たらなければ黙る。
    1つのキーに入り(スコープ)がいくつかあるときは、user のものと、cwd が projectPath の下にあるものを見て、
    版が1つに揃うときだけ使う。
    """
    base = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    with open(os.path.join(base, "plugins", "installed_plugins.json")) as f:
        plugins = json.load(f)["plugins"]
    keys = [k for k in plugins if isinstance(k, str) and k.startswith("orca-desk@")]
    if len(keys) > 1:
        root = os.path.realpath(os.path.join(HERE, ".."))
        market = os.path.basename(os.path.dirname(os.path.dirname(root)))
        keys = [k for k in keys if k == "orca-desk@" + market]
    if len(keys) != 1:
        return None
    entries = plugins[keys[0]]
    entries = entries if isinstance(entries, list) else [entries]
    cwd = os.path.realpath(cwd or os.getcwd())
    versions = set()
    for e in entries:
        if not isinstance(e, dict):
            continue
        project = e.get("projectPath")
        if e.get("scope") == "user" or (isinstance(project, str) and (
                cwd == os.path.realpath(project) or cwd.startswith(os.path.realpath(project) + os.sep))):
            versions.add(e.get("version"))
    return versions.pop() if len(versions) == 1 else None


def version_notice(ev, role):
    """インストール済みの版が自分の版より新しければ、役ごとの動き方を添えた一文を返す。

    同じセッション・同じ版の組では1回だけ(控えは version-notices.json)。読めない・形が違う・
    比べられないときは黙って None を返す(ほかの働きに影響させない)。
    """
    try:
        sid = ev.get("session_id") or ""
        own, new = own_version(), installed_version(session_cwd(ev) or ev.get("cwd"))
        if not sid or role not in UPDATE_STEPS or version_key(own) is None or version_key(new) is None:
            return None
        if version_key(new) <= version_key(own):
            return None
        pair = f"{own}->{new}"
        os.makedirs(STATE, exist_ok=True)
        with open(os.path.join(STATE, "version-notices.lock"), "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            seen = load_json("version-notices.json", {})
            if not isinstance(seen, dict):
                seen = {}
            if seen.get(sid) == pair:
                return None
            seen.pop(sid, None)
            seen[sid] = pair
            while len(seen) > 1000:  # 古いものから捨てる
                seen.pop(next(iter(seen)))
            tmp = os.path.join(STATE, f"version-notices.json.{os.getpid()}")
            with open(tmp, "w") as f:
                json.dump(seen, f)
            os.replace(tmp, os.path.join(STATE, "version-notices.json"))
        log(role, f"version notice {pair}")
        return f"[orca-desk の更新] orca-desk の新しい版 {new} がある。いまは {own}。" + UPDATE_STEPS[role]
    except Exception:
        return None


def handle(ev):
    name = ev.get("hook_event_name")
    cwd = ev.get("cwd") or os.getcwd()
    if name == "SessionStart":
        install_bin()
    if name == "SessionEnd":
        mark_clearing(ev)
        return
    if name == "PostToolUse" and ev.get("tool_name") == "Bash":  # 指名は、コマンドが実際に流れたあとで控える
        args = claim_args((ev.get("tool_input") or {}).get("command", ""))
        if args is not None:
            current = session_role(ev)
            if current in ("coordinator", "task"):
                log(current, "claim refused")
                emit({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext":
                      f"orca-desk: {current} のセッションは窓口になれない。窓口は、役の無いセッションで指名する"}})
                return
            claim_concierge(ev, args)
            with open(os.path.join(HERE, "..", "roles", "concierge.md")) as f:
                emit({"hookSpecificOutput": {"hookEventName": "PostToolUse",
                                             "additionalContext": "このセッションを窓口にした。\n\n" + f.read()}})
    role = session_role(ev)
    if not role:
        return

    if name == "PostToolUse" and role == "task" and ev.get("tool_name") == "Bash":
        mark_in_review(ev)
        return

    if name == "SessionStart":
        log(role, f"SessionStart source={ev.get('source')} cwd={cwd}")
        with open(os.path.join(HERE, "..", "roles", f"{role}.md")) as f:
            emit({"hookSpecificOutput": {"hookEventName": "SessionStart",
                                         "additionalContext": f.read()}})

    if name == "UserPromptSubmit" and role in ("coordinator", "concierge"):
        log(role, "UserPromptSubmit reminder")
        note = ROUTING if role == "coordinator" else CONCIERGE_NOTE
        notice = version_notice(ev, role)
        emit({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit",
                                     "additionalContext": note + ("\n" + notice if notice else "")}})

    if name == "PreToolUse":
        tool = ev.get("tool_name")
        inp = ev.get("tool_input") or {}
        if role == "task" and tool == "Bash":
            command = inp.get("command", "")
            verdict, why = task_bash(command, cwd)
            if verdict == "ok":
                return
            if verdict == "ask-up":
                rec = take_approval(command, session_cwd(ev))
                if rec:
                    # allow は返さない。ほかの区切りは、ふだんの許可の仕組みにそのまま任せる
                    log(role, f"pass by approval {rec.get('id')}: {command}")
                    return
            log(role, f"deny ({verdict}): {why}: {command}")
            if verdict == "never":
                decide("PreToolUse", "deny", f"orca-desk: {why}")
            decide("PreToolUse", "deny",
                   f"orca-desk: {why}。束ね役に ask で、このコマンドをそのまま添えて OK を求める。"
                   "OK が下りたら、同じコマンドを流し直す")
        if role in ("concierge", "coordinator") and tool in ("Edit", "Write", "NotebookEdit"):
            path = inp.get("file_path") or inp.get("notebook_path") or ""
            if path and in_git_repo(path):
                log(role, f"deny edit: {path}")
                decide("PreToolUse", "deny",
                       f"orca-desk: {role} はリポジトリの中を編集しない。タスクのワーカーに任せる")


def main():
    raw = sys.stdin.read()
    try:
        ev = json.loads(raw)
    except ValueError:
        sys.exit(0)
    try:
        handle(ev)
    except SystemExit:
        raise
    except Exception as e:  # 落ちたときは、PreToolUse だけ断る側に倒す
        if ev.get("hook_event_name") == "PreToolUse" and ev.get("tool_name") in ("Bash", "Edit", "Write", "NotebookEdit"):
            try:
                role = session_role(ev)
            except Exception:
                role = "unknown"
            if role:
                decide("PreToolUse", "deny", f"orca-desk: hook が落ちたので止めた({type(e).__name__}: {e})")
    sys.exit(0)


if __name__ == "__main__":
    main()
