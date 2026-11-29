#!/usr/bin/env python3
"""orca-desk の hook。役が決まらないセッションでは何もしない。

役の決め方(先に当たったもの):
  1. 環境変数 ORCA_DESK_ROLE
  2. desk.json で窓口に指名されたセッション(`: orca-desk claim-concierge …` を流したセッション)なら concierge
  3. 状態ディレクトリの roles.json({"<パス>": "<役>"})で、cwd とぴったり同じパス(束ね役の作業場所。
     前方一致にしないのは、その下のリポジトリまで同じ役にしないため。窓口はここでは決めない)
  4. config.json の taskRoots のどれかの下なら task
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
import fcntl
import functools
import time
import json
import os
import re
import shlex
import shutil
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


def segments(command, names=None):
    """コマンドを ; && | 改行 などで区切り、各区切りの語の列を返す。読めなければ None。

    # はコメントとして扱わない(コメントの中に隠した操作も見るため、断る側に倒す)。
    names に集合を渡すと、区切りの前置き(`VAR=`・env の引数)で触る環境変数の名前を足す。
    """
    command = command.replace("\\\n", " ")  # 行末の \ で継いだ行は1行として見る
    try:
        lex = shlex.shlex(command, posix=True, punctuation_chars=";&|()<>\n")
        lex.whitespace = " \t\r"
        lex.commenters = ""
        lex.whitespace_split = True
        tokens = list(lex)
    except ValueError:
        return None
    out, seg = [], []
    skip = False
    for tok in tokens + [";"]:
        if skip:  # リダイレクトの行き先
            skip = False
            continue
        if tok and set(tok) <= set("<>&|") and set(tok) & set("<>"):
            # 2>&1・>file・<file などのリダイレクトは語から外す(直前の fd の数字も)
            if seg and seg[-1].isdigit():
                seg.pop()
            skip = True
            continue
        if tok and set(tok) <= set(";&|()\n"):
            words = strip_wrappers(seg, names)
            if words:
                out.append(words)
            seg = []
        else:
            seg.append(tok)
    return out


# 先頭に付いて、そのあとのコマンドを流すだけのもの。(名前, 値を取るオプション, 先頭の位置引数の数)
WRAPPERS = {
    "env": ({"-u", "--unset", "-C", "--chdir", "-S", "--split-string"}, 0),
    "timeout": ({"-s", "--signal", "-k", "--kill-after"}, 1),
    "nice": ({"-n", "--adjustment"}, 0),
    "ionice": ({"-c", "-n", "-p"}, 0),
    "stdbuf": ({"-i", "-o", "-e"}, 0),
    "caffeinate": ({"-t", "-w"}, 0),
    "command": (set(), 0), "builtin": (set(), 0), "time": (set(), 0), "nohup": (set(), 0),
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
    if any(MENTIONS_GIT_GH.search(w) for w in words[1:]):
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
    """ENV_FILE・SOURCED の印のファイルを開き、出し先を変える環境変数の名前の集合を返す。値は読まない。

    env ファイルは KEY=… の行の名前を、source するファイルはシェルなので名前の語をどこでも拾う。
    読めない、または相対パスなのに同じコマンドの中で cd している(どこから開くか追えない)なら UNKNOWN_ENV。
    """
    kind, path = mark[:len(ENV_FILE)], os.path.expanduser(mark[len(ENV_FILE):])
    if not os.path.isabs(path) and moved:
        return {UNKNOWN_ENV}
    try:
        with open(os.path.join(cwd or os.getcwd(), path)) as f:
            text = f.read()
    except (OSError, UnicodeDecodeError):
        return {UNKNOWN_ENV}
    if kind == SOURCED:
        # 値を読むだけの形($NAME・${NAME}・${#NAME}・${NAME:-…}・${NAME:+…}・${NAME:?…})を外し、残りのどこかに
        # 名前が出れば拾う("$HOME/bin" は見ず、${GH_REPO:=…}・printf -v GH_REPO などは拾う)
        text = re.sub(r"\$\{#?[A-Za-z_]\w*(?:\}|:?[-+?])|\$[A-Za-z_]\w*", " ", text)
        return {n for n in re.findall(r"[A-Za-z_]\w*", text) if is_risky_env(n)}
    return {m.group(1) for m in (re.match(r"\s*(?:export\s+)?(\w+)\s*=", line) for line in text.splitlines()) if m}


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
# 出し先や作業場所を変える環境変数。コマンドの語で名前を触り(前置きの `VAR=`・env の引数・export などの組み込み・
# for の変数)、かつ git・gh を流すなら上げる。引用符の中・heredoc の本文・ほかのコマンドの引数に名前が出るだけなら見ない。
RISKY_ENV = ("GH_ENTERPRISE_TOKEN", "GH_HOST", "GH_REPO", "GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "HOME",
             "XDG_CONFIG_HOME", "EDITOR", "VISUAL", "SSH_ASKPASS")
# HOME・XDG_CONFIG_HOME は git が読む ~/.gitconfig・git/config の場所を、EDITOR・VISUAL・SSH_ASKPASS は git が
# シェルで流すコマンドを変える(GIT_EDITOR・core.editor と同じ働き)
# この形で始まる名前も同じに見る(GIT_CONFIG_PARAMETERS・GIT_CONFIG_COUNT/KEY_<n>/VALUE_<n>・GIT_CONFIG_GLOBAL など、
# git の設定を足して push 先をずらせるもの)。
RISKY_ENV_PREFIX = "GIT_CONFIG"
# GIT_ で始まる名前は、許す表のもののほかを出し先・流すものを変えうると見る(GIT_EDITOR・GIT_SSH_COMMAND・
# GIT_EXTERNAL_DIFF・GIT_EXEC_PATH・GIT_NAMESPACE・GIT_ASKPASS・GIT_PAGER など。-c で上げるものと同じ働き)。
GIT_SAFE_ENV = re.compile(r"GIT_(?:AUTHOR|COMMITTER)_(?:NAME|EMAIL|DATE)|GIT_TERMINAL_PROMPT|GIT_TRACE\w*|"
                          r"GIT_OPTIONAL_LOCKS|GIT_LITERAL_PATHSPECS|GIT_FLUSH|GIT_MERGE_AUTOEDIT|GIT_PROGRESS_DELAY|"
                          r"GIT_ADVICE|GIT_NO_REPLACE_OBJECTS")


def is_risky_env(name):
    """出し先・流すものを変えうる環境変数の名前か。"""
    return name in RISKY_ENV or name == UNKNOWN_ENV or name.startswith(RISKY_ENV_PREFIX) or \
        (name.startswith("GIT_") and not GIT_SAFE_ENV.fullmatch(name))
# 引数の名前の変数を触る組み込み(export -n・unset・read・printf -v なども、効き方は見分けずに上げる)。
SETS_VARS = {"export", "declare", "typeset", "local", "readonly", "unset", "read", "printf", "mapfile", "readarray",
             "getopts", "let"}
# コマンドの語としての git・gh(x.git や github のような語の一部には当てない)。
GIT_GH_RE = re.compile(r"(?:^|[\s;&|(`/'\"])(?:gh-upstream|gh|git)(?=$|[\s;&|)`'\"])")
# gh と同じ判定にかける別名(dotfiles の gh-upstream は、gh の OAuth のログインで流す gh)。
GH_ALIASES = {"gh-upstream"}


class Words(list):
    """区切りの語の列。via に、外した前置きのうち使うトークンを変えうるもの(ghtkn exec・op run などの包みと
    そのオプション、gh-upstream)を控える。控えとの照合で、承認したトークンと違うもので流すのを別と見るため。"""
    via = ()


def strip_wrappers(words, names=None):
    """前置き・予約語・env などを外す。names に集合を渡すと、外した `VAR=` と env -u の名前、for の変数を足す。"""
    names = set() if names is None else names
    words = list(words)
    via = []
    changed = True
    while words and changed:
        changed = False
        m = re.fullmatch(r"(\w+)\+?=.*", words[0], re.S)
        if m:
            names.add(m.group(1))
            words = words[1:]
            changed = True
            continue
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
        head = os.path.basename(words[0])
        if head in WRAPPERS:
            takes, npos = WRAPPERS[head]
            words = words[1:]
            while words and words[0].startswith("-"):
                opt = words.pop(0)
                if head == "env" and opt != "--" and not (opt in ("-i", "--ignore-environment", "-0", "--null", "-v",
                                                                  "--debug", "-", "-u", "--unset", "-S",
                                                                  "--split-string", "-C", "--chdir")
                                                          or opt.startswith(("--unset=", "--split-string=", "--chdir="))
                                                          or (opt[:2] in ("-u", "-S", "-C") and len(opt) > 2)):
                    # まとめた短いオプション(-vC dir)・長い名前の略(--chd=dir・--split-s=…)は読み違えうるので上げる
                    return with_via(wrapped(["env", opt] + words), via)
                if head == "env" and opt == "--":
                    break
                if head == "env" and (opt in ("-C", "--chdir") or opt.startswith(("--chdir=",))
                                      or (opt.startswith("-C") and len(opt) > 2)):
                    return with_via(wrapped(["env", opt] + words), via)  # 中のコマンドが流れる場所を追えない
                if head == "env" and (opt in ("-S", "--split-string") or opt.startswith(("-S", "--split-string="))):
                    value = opt.split("=", 1)[1] if "=" in opt else (opt[2:] if len(opt) > 2 and not opt.startswith("--") else (words.pop(0) if words else ""))
                    try:
                        words = shlex.split(value) + words  # -S の値はコマンドそのもの
                    except ValueError:
                        return with_via(["__unreadable__"], via)
                    continue
                if head == "env" and (opt in ("-u", "--unset") or opt.startswith(("-u", "--unset="))):
                    names.add(words[0] if opt in ("-u", "--unset") and words else
                              opt.split("=", 1)[1] if "=" in opt else opt[2:])
                if opt in takes and words:
                    words.pop(0)
            for _ in range(npos):
                if words:
                    words.pop(0)
            changed = True
    if words and os.path.basename(words[0]) in GH_ALIASES:
        via.append(os.path.basename(words[0]))
        words = ["gh"] + words[1:]  # 包みの中や前置きのあとでも、gh と同じに判定する
    return with_via(words, via)


def with_via(words, via):
    """語の列に、外した前置きの控え(via)を付けて返す。途中で返すときも落とさないため。"""
    out = Words(words)
    out.via = tuple(via)
    return out


# git の大域オプションのうち、値を取らず、push 先も変えないもの。
GIT_SAFE_FLAGS = {"-p", "--paginate", "-P", "--no-pager", "--no-replace-objects", "--literal-pathspecs",
                  "--glob-pathspecs", "--noglob-pathspecs", "--icase-pathspecs", "--no-optional-locks",
                  "--no-advice", "--version", "-v", "-h", "--help", "--exec-path", "--html-path", "--man-path",
                  "--info-path"}
# -c で足しても push 先を変えず、値をコマンドとして流さない設定のキーの頭。それ以外の -c(remote.*・url.*・
# alias.*、値を git がコマンドとして流す credential.helper・core.editor・core.pager・pager.*・gpg.program・
# diff.external など)は、確かめられないものと見る。
GIT_SAFE_CONFIG = ("user.", "color.", "advice.", "core.quotepath", "i18n.", "log.", "format.")
# push のように外へ送る、push のほかの git のサブコマンド(出し先も force も確かめないので上げる)。
GIT_PUSHES = {"send-pack", "http-push", "subtree"}


def git_runs_commands(rest):
    """引数をコマンドとして流す git のサブコマンドか(rebase -x・submodule foreach・bisect run・difftool -x・
    filter-branch など)。"""
    if not rest:
        return False
    sub, args = rest[0], rest[1:]

    def opt(shorts, longs):
        # 長い名前は略(--exe・--extc)も、短いものはまとめた形(-qx)も当たりと見る(git の parse-options が受け付ける)
        for a in args:
            if a == "--":
                break
            if a.startswith("--") and len(a) > 3:
                name = a[2:].split("=", 1)[0]
                if any(l.startswith(name) for l in longs):
                    return True
            elif a.startswith("-") and not a.startswith("--") and set(a[1:]) & set(shorts):
                return True
        return False
    runs = {  # サブコマンドと、コマンドを値に取る (短い名前の文字, 長い名前)
        "rebase": ("x", ("exec",)), "difftool": ("x", ("extcmd", "tool")), "mergetool": ("", ("tool",)),
        "fetch": ("", ("upload-pack",)), "pull": ("", ("upload-pack",)), "ls-remote": ("", ("upload-pack",)),
        "clone": ("u", ("upload-pack",)), "archive": ("", ("exec",)), "push": ("", ("receive-pack", "exec")),
    }
    if sub in runs and opt(*runs[sub]):
        return True
    return sub in ("filter-branch", "filter-repo") or (sub == "submodule" and "foreach" in args) or \
        (sub == "bisect" and "run" in args)


def git_args(words, cwd):
    """git の大域オプション(-C dir、-c k=v)を外し、(作業ディレクトリ, サブコマンド以降, 確かめられるか)を返す。

    --git-dir・--work-tree・--namespace・--config-env・push 先を変えうる -c(remote.*・url.* など)・表に無い
    大域オプションがあれば、確かめられない(False)と返す。hook が引く push 先と、実際の push 先がずれうるため。
    """
    i, sure = 1, True
    while i < len(words) and words[i].startswith("-"):
        w = words[i]
        if w == "-C" and i + 1 < len(words):
            cwd = os.path.join(cwd, os.path.expanduser(words[i + 1]))
            i += 2
        elif w == "-c" and i + 1 < len(words):
            sure = sure and words[i + 1].lower().startswith(GIT_SAFE_CONFIG)
            i += 2
        elif w.startswith("-c") and len(w) > 2:  # -ck=v
            sure = sure and w[2:].lower().startswith(GIT_SAFE_CONFIG)
            i += 1
        elif w in GIT_SAFE_FLAGS:
            i += 1
        else:
            sure = False
            i += 2 if "=" not in w and w in ("--git-dir", "--work-tree", "--namespace", "--config-env",
                                              "--super-prefix", "--attr-source") else 1
    return cwd, words[i:], sure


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


def check_push(rest, cwd):
    """git push が前もって OK の範囲か。(True/False, 理由)"""
    args = rest[1:]
    risky = ("--force", "--mirror", "--delete", "--all", "--branches", "--prune", "--tags", "--follow-tags")
    short_risky = lambda a: bool(re.fullmatch(r"-[A-Za-z]+", a)) and bool(set(a[1:]) & set("fd"))
    if any(a in risky or a.startswith("--force") or short_risky(a) for a in args):
        return False, "force push・削除・一括の push は前もって OK の範囲の外"
    pos = [a for a in args if not a.startswith("-")]
    current = run(["git", "branch", "--show-current"], cwd) or ""
    remote = pos[0] if pos else (run(["git", "config", f"branch.{current}.remote"], cwd) or "origin")
    target = repo_of_url(run(["git", "remote", "get-url", "--push", remote], cwd))
    base = own_repo(target)
    if not base:
        return False, f"push 先 {remote} が自分のリポジトリ(フォーク以外)ではない(または確かめられなかった)"
    refs = pos[1:] or [current]
    for ref in refs:
        if ref.startswith("+"):
            return False, "force push は前もって OK の範囲の外"
        if any(c in ref for c in "*?["):
            return False, "glob の refspec は前もって OK の範囲の外"
        name = ref.partition(":")[0].removeprefix("refs/heads/")
        if ref.startswith("refs/tags/") or ref.partition(":")[2].startswith("refs/tags/") or (
                name and run(["git", "show-ref", "--verify", "--quiet", f"refs/tags/{name}"], cwd) is not None
                and run(["git", "show-ref", "--verify", "--quiet", f"refs/heads/{name}"], cwd) is None):
            return False, "タグの push は前もって OK の範囲の外"
        src, _, dst = ref.partition(":")
        if _ and not src:
            return False, "リモートのブランチの削除は前もって OK の範囲の外"
        dst = (dst or src)
        if dst in ("HEAD", "@"):
            dst = current
        dst = dst.removeprefix("refs/heads/")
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


def flag_repos(words):
    """gh の引数のうち -R/--repo に見えるものの値を、(owner, repo) か None で返す(ほかの引数の値かは見分けない)。"""
    out = []
    for i, a in enumerate(words):
        if a in ("-R", "--repo") and i + 1 < len(words):
            out.append(repo_of_flag(words[i + 1]))
        elif a.startswith("--repo="):
            out.append(repo_of_flag(a.split("=", 1)[1]))
        elif a.startswith("-R") and len(a) > 2:
            out.append(repo_of_flag(a[2:].lstrip("=")))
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


def check_pr_create(words, cwd):
    # 引数を全部は読まないので、-R に見えるものがタイトルなどの値だったときに備え、既定のリポジトリも見る
    if not all_own(flag_repos(words) + list(default_repos(cwd))):
        return False, "PR の出し先が自分のリポジトリ(フォーク以外)ではない(または確かめられなかった)"
    return True, ""


# gh pr edit で前もって OK にする引数(タイトルと本文の書き換え)。どれも値を1つ取る。
PR_EDIT_OK = {"-t", "--title", "-b", "--body", "-F", "--body-file"}


def check_pr_edit(words, cwd):
    """gh pr edit が前もって OK の範囲(自分のリポジトリの PR のタイトルと本文だけ)か。(True/False, 理由)"""
    sub = gh_sub_at(words)
    args = [a for i, a in enumerate(words) if i and i not in sub]  # -R などの大域オプションも一緒に読む
    repos, picks = [], []
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--":
            picks += args[i + 1:]
            break
        key = a.split("=", 1)[0] if a.startswith("--") else a[:2]  # --title=… や -t… の形も同じ引数と見る
        if not a.startswith("-") or a == "-":
            picks.append(a)
        elif key in ("-R", "--repo"):
            repos.append(repo_of_flag(a[len(key):].lstrip("=") if a != key else
                                      (args[i + 1] if i + 1 < len(args) else "")))
            i += a == key  # 値を読み飛ばす
        elif key in PR_EDIT_OK:
            i += a == key
        else:
            return False, f"gh pr edit の {key} は前もって OK の範囲の外(タイトルと本文の書き換えだけが範囲)"
        i += 1
    if len(picks) > 1:
        return False, "gh pr edit の PR の指定が2つ以上あり、どの PR か確かめられない"
    for pick in picks:
        if "://" in pick:  # URL で指定した PR は、その URL のリポジトリで確かめる(ブランチ名には : が入らない)
            m = re.fullmatch(r"(https?://github\.com/[^/]+/[^/]+)/pull/\d+/?(?:[#?].*)?", pick)
            if not m:
                return False, f"gh pr edit の PR の指定 {pick} からリポジトリを確かめられない"
            repos.append(repo_of_url(m.group(1)))
    if not all_own(repos or list(default_repos(cwd))):
        return False, "書き換える PR が自分のリポジトリ(フォーク以外)のものではない(または確かめられなかった)"
    return True, ""


def writes_via_api(words):
    """gh api が GET 以外で叩くか(-X/--method、または -f/-F/--field/--raw-field/--input があると POST になる)。"""
    for i, w in enumerate(words):
        if w in ("-X", "--method") and i + 1 < len(words):
            return words[i + 1].upper() != "GET"
        if w.startswith("--method=") or (w.startswith("-X") and len(w) > 2):
            return w.split("=", 1)[-1].removeprefix("-X").upper() != "GET"
    return any(w in ("-f", "-F", "--field", "--raw-field", "--input") or re.fullmatch(r"-[fF].+", w) or
               w.startswith(("--field=", "--raw-field=", "--input=")) for w in words)


# 読むだけの gh のサブコマンド。これと pr create(出し先を確かめる)、pr edit(タイトルと本文だけ。PR のリポジトリを確かめる)、
# api の GET のほかは、すべて上げる。
GH_READ = {
    ("pr", "view"), ("pr", "list"), ("pr", "checks"), ("pr", "diff"), ("pr", "status"),
    ("issue", "view"), ("issue", "list"), ("issue", "status"),
    ("repo", "view"), ("run", "view"), ("run", "list"), ("run", "watch"),
    ("workflow", "list"), ("workflow", "view"), ("release", "view"), ("release", "list"),
    ("search", "issues"), ("search", "prs"), ("search", "code"), ("search", "repos"), ("search", "commits"),
    ("auth", "status"), ("label", "list"), ("ruleset", "list"), ("ruleset", "view"),
}
# シェルそのもの。-c もスクリプトの引数も無ければ、標準入力のコマンドを流す。
SHELL_NAMES = ("bash", "sh", "zsh", "dash", "ksh", "fish")
# 引数の文字列をコマンドとして読むもの。その文字列も、コマンドとして判定する。
RUNS_STRINGS = SHELL_NAMES + ("eval", "ssh", "watch")
# 引数や標準入力をコマンドとして流すもの。
SHELLS = SHELL_NAMES + ("eval", "xargs", "sudo", "exec", "watch", "parallel", "ssh", "source", ".")


def gh_sub_at(words):
    """gh の大域オプション(-R など)を外して、サブコマンドの2語の位置(words の添字)を返す。"""
    out = []
    i = 1
    while i < len(words) and len(out) < 2:
        if words[i] in ("-R", "--repo"):
            i += 2
            continue
        if not words[i].startswith("-"):
            out.append(i)
        i += 1
    return out


def gh_sub(words):
    """サブコマンドの2語を返す。"""
    return tuple(words[i] for i in gh_sub_at(words))


def classify(words, cwd):
    """区切り1つの判定。("ok"|"ask-up"|"never", 理由)。"""
    head = os.path.basename(words[0])
    if head == "__unreadable__":
        return "ask-up", "コマンドを読めなかった"
    if head == "__wrapped__":
        return "ask-up", "nix・npx などの包み越しの git・gh は、流すコマンドを確かめられない"
    if head in SHELLS and re.search(r"\bgit\b[^\n]*\b(?:" + "|".join(map(re.escape, sorted(GIT_PUSHES | {"push"})))
                                    + r")\b|\bgh\b", " ".join(words[1:])):
        return "ask-up", "シェルや xargs などに包まれた git push・gh は中身を確かめられない"
    if head == "git":
        wcwd, rest, sure = git_args(words, cwd)
        if not sure:
            return "ask-up", "git の大域オプション(--git-dir・--work-tree、remote.*・url.*・alias.*・コマンドを流す -c など)で、流すものや push 先が変わりうるので確かめられない"
        if rest[:1] and rest[0] in GIT_PUSHES:
            return "ask-up", f"git {rest[0]} は push と同じく外へ送るが、出し先を確かめられない"
        if rest[:1] == ["config"] and git_config_write(words) and not config_key_safe(rest[1:]):
            return "ask-up", "git config で書く設定(alias.*・core.editor などのコマンドを流すキーなど)は、あとの git の流すものを変えうる"
        if git_runs_commands(rest):
            return "ask-up", f"git {rest[0]} は引数のコマンドを流すので、中身を確かめられない"
        if rest[:1] == ["push"]:
            ok, why = check_push(rest, wcwd)
            if not ok:
                return "ask-up", why
    elif head == "gh":
        sub = gh_sub(words)
        if sub == ("pr", "merge"):
            return "never", "エージェントはマージしない。マージ予約からの自動マージに任せる"
        if sub == ("pr", "create"):
            ok, why = check_pr_create(words, cwd)
            if not ok:
                return "ask-up", why
        elif sub == ("pr", "edit"):
            ok, why = check_pr_edit(words, cwd)
            if not ok:
                return "ask-up", why
        elif sub[:1] == ("api",):
            if writes_via_api(words):
                return "ask-up", "gh api での書き込み(GET 以外)はそのたびに OK が要る"
        elif sub not in GH_READ:
            return "ask-up", f"gh {' '.join(sub)} は読むだけのコマンドではないので、そのたびに OK が要る"
    return "ok", ""


HEREDOC = re.compile(r"(?<!<)<<(?!<)(-?)\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\2")
# 本文をコマンドとして読むもの。これに渡した heredoc の本文は、コマンドとして判定する。
RUNS_BODY = re.compile(r"(^|[\s;&|(])(" + "|".join(re.escape(x) for x in SHELLS) + r")(\s|$)")


def outside_quotes(line, pos):
    """line の pos が、引用符の外にあるか(エスケープや入れ子はおおまかに見る)。"""
    quote = ""
    for ch in line[:pos]:
        if quote:
            if ch == quote:
                quote = ""
        elif ch in ("'", '"'):
            quote = ch
    return not quote


def strip_heredocs(command):
    """heredoc の本文(<<EOF の次の行から EOF の行まで)を外し、(外したコマンド, シェルなどに渡した本文の一覧) を返す。

    ふつうの本文はデータなので判定しない。bash <<EOF のように、本文をコマンドとして読むものに渡した本文は判定に回す。
    区切りの語を引用符で囲まない本文(<<EOF)はシェルが展開するので、その中のコマンド置換も判定に回す。
    """
    lines = command.split("\n")
    out, waiting, texts = [], [], []
    for line in lines:
        if waiting:
            dash, word, k = waiting[0]
            if (line.lstrip("\t") if dash else line) == word:
                waiting.pop(0)
            else:
                texts[k][1] += line + "\n"
            continue
        out.append(line)
        for m in HEREDOC.finditer(line):
            if not outside_quotes(line, m.start()):
                continue
            runs = bool(RUNS_BODY.search(line[:m.start()]))
            texts.append([runs, "", not m.group(2)])
            waiting.append((m.group(1) == "-", m.group(3), len(texts) - 1))
    bodies = []
    for runs, text, expands in texts:
        if runs:
            bodies.append(text)
        elif expands:
            subs = substitutions(text, quotes=False)
            bodies += ["__unreadable__"] if subs is None else subs
    return "\n".join(out), bodies


def substitutions(command, quotes=True):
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
            i = j + 1
        elif command.startswith(("$(", "<(", ">("), i):
            depth, j = 1, i + 2
            while j < n and depth:
                depth += {"(": 1, ")": -1}.get(command[j], 0)
                j += 1
            if depth:
                return None
            out.append(command[i + 2:j - 1])
            i = j
        else:
            i += 1
    return out


def judged(command, cwd):
    """区切りごとの (語の列, 判定, 理由) を返す。cd は追い、コマンド置換の中も見る。読めなければ None。"""
    command, bodies = strip_heredocs(command)
    segs = segments(command)
    subs = substitutions(command)
    if segs is None or subs is None:
        return None
    out = []
    for body in bodies:
        inner = judged(body, cwd)
        if inner is None:
            return None
        out.extend(inner)
    for body in subs:
        inner = judged(body, cwd)
        if inner is None:
            return None
        out.extend(inner)
    for words in segs:
        head = os.path.basename(words[0])
        if head in ("cd", "pushd"):
            cwd = os.path.join(cwd, os.path.expanduser(words[1])) if len(words) > 1 else os.path.expanduser("~")
            continue
        verdict, why = classify(words, cwd)
        via = ["__via__:" + v for v in getattr(words, "via", ())]  # 控えとの照合で、使うトークンの違いも比べる
        out.append((via + [head] + words[1:], verdict, why))
        if head in RUNS_STRINGS:  # bash -c '…' の中の gh pr merge などを、そのまま断る
            for a in words[1:]:
                inner = judged(a, cwd) if not a.startswith("-") else []
                out.extend(inner or [])
    return out


def reads_stdin(words):
    """シェルが、-c もスクリプトも無しに標準入力のコマンドを流すか。"""
    args = words[1:]
    return not any(a == "-c" or (a.startswith("-") and "c" in a[1:] and not a.startswith("--")) or not a.startswith("-") for a in args)


def stdin_shell(command, cwd=None):
    return any(os.path.basename(w[0]) in SHELL_NAMES and reads_stdin(w)
               for w in segments(strip_heredocs(command)[0]) or []) and bool(GIT_GH_RE.search(command))


def env_words(command):
    """コマンドの語から、(触る環境変数の名前の集合, git・gh を流すか, cd するか) を返す。読めなければ None。

    名前は、区切りの前置き(`VAR=`・env の引数)、for の変数、export などの組み込みの引数から取る。
    包みの --env-file と source するファイルは、印(ENV_FILE・SOURCED)とパスで返す(開くのは risky_env)。
    git・gh は、区切りの頭の語か、シェルや xargs などに渡した引数の中から探す。コマンド置換の中と、
    シェルに読ませる heredoc の本文も同じように見る。ほかの heredoc の本文と、引用符の中の文字は見ない。
    """
    command, bodies = strip_heredocs(command)
    names = set()
    segs = segments(command, names)
    subs = substitutions(command)
    if segs is None or subs is None:
        return None
    runs = moved = False
    for words in segs:
        head = os.path.basename(words[0])
        if head == "printf":  # printf は -v の値だけが変数
            names.update(words[i + 1] for i, a in enumerate(words[:-1]) if a == "-v")
        elif head in SETS_VARS:
            names.update(m.group(1) for m in (re.match(r"(\w+)(?:\+?=|$)", a) for a in words[1:]) if m)
        if head in ("git", "gh") or (head in SHELLS and (
                any(os.path.basename(a) in {"git", "gh"} | GH_ALIASES for a in words[1:])
                or GIT_GH_RE.search(" ".join(words[1:])))):
            runs = True
        if head in ("source", ".") and len(words) > 1:
            names.add(SOURCED + words[1])
        if head in ("cd", "pushd"):
            moved = True
        if head in RUNS_STRINGS:  # bash -c '…'・eval などに渡した文字列も、コマンドとして見る
            for a in words[1:]:
                inner = env_words(a) if not a.startswith("-") else None
                if inner:
                    names |= inner[0]
                    runs = runs or inner[1]
                    moved = moved or inner[2]
    for body in bodies + subs:
        inner = env_words(body)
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
    got = env_words(command)
    if not got or not got[1]:
        return False
    names = set()
    for n in got[0]:
        names |= file_names(n, cwd, got[2]) if n.startswith((ENV_FILE, SOURCED)) else {n}
    return any(is_risky_env(n) for n in names)


# git config のオプションのうち、値を取るもの(値の語を、動詞やキーと読み違えないため)。
GIT_CONFIG_VALUES = {"-f", "--file", "--blob", "--comment", "--type", "--default", "--value", "--url"}
GIT_CONFIG_WRITES = {"--unset", "--unset-all", "--add", "--replace-all", "--rename-section", "--remove-section",
                     "-e", "--edit"}
GIT_CONFIG_VERBS = {"get": False, "list": False, "get-color": False, "get-colorbool": False, "set": True,
                    "unset": True, "edit": True, "rename-section": True, "remove-section": True}


def parse_git_config(args):
    """git config の引数を読み、(書き込みか, キー, 確かめられないオプションがあるか) を返す。

    値を取るオプション(--comment・--file など)の値は語から外す(`--comment get alias.p …` の get を動詞と見ない)。
    """
    opts, pos, i = [], [], 0
    while i < len(args):
        a = args[i]
        if a.startswith("-"):
            name = a.split("=", 1)[0]
            opts.append(name)
            i += 2 if name in GIT_CONFIG_VALUES and "=" not in a else 1
            continue
        pos.append(a)
        i += 1
    if pos and pos[0] in GIT_CONFIG_VERBS:  # git 2.46 からの動詞の形
        write, key = GIT_CONFIG_VERBS[pos[0]], (pos[1] if len(pos) > 1 else "")
    elif any(o in GIT_CONFIG_WRITES for o in opts):
        write, key = True, (pos[0] if pos else "")
    elif any(o.startswith("--get") or o in ("-l", "--list") for o in opts):
        write, key = False, (pos[0] if pos else "")
    else:
        write, key = len(pos) != 1, (pos[0] if pos else "")  # 名前1つだけなら読むだけ
    odd = any(o in ("-f", "--file", "--blob", "--config-env", "-e", "--edit", "--rename-section",
                    "--remove-section") for o in opts) or (pos[:1] and pos[0] in ("edit", "rename-section",
                                                                                   "remove-section"))
    return write, key, bool(odd)


def git_config_write(words):
    """git の設定やリモートを書き換える区切りか(git config の書き込み、git remote set-url・add など)。"""
    if os.path.basename(words[0]) != "git":
        return False
    rest = git_args(words, "")[1]
    if rest[:1] == ["remote"]:
        return len(rest) > 1 and rest[1] not in ("-v", "--verbose", "show", "get-url")
    if rest[:1] != ["config"]:
        return False
    return parse_git_config(rest[1:])[0]


# git config で書いても、あとの check_push がその場で読み直すキー(remote.<名前>.url・pushurl、url.*)。
# remote.pushDefault・remote.<名前>.push・mirror・receivepack・push.*・branch.* などは check_push が読まないので許さない。
GIT_PUSH_READ_CONFIG = re.compile(r"remote\.[^.]+\.(?:url|pushurl|fetch)|url\..+\.(?:insteadof|pushinsteadof)", re.I)


def config_key_safe(args):
    """git config で書くキーが、-c で許すもの(GIT_SAFE_CONFIG)か、あとの check_push がその場で読み直すもの
    (GIT_PUSH_READ_CONFIG)か。キーを読めない・別のファイルに書くなら False。"""
    _, key, odd = parse_git_config(args)
    if odd or not key:
        return False
    return key.lower().startswith(GIT_SAFE_CONFIG) or bool(GIT_PUSH_READ_CONFIG.fullmatch(key))


def config_then_git(command, cwd=None):
    """同じコマンドで git の設定・リモートを書き換え、ほかの git・gh も流すか(check_push が確かめる先とずれる)。"""
    segs = segments(strip_heredocs(command)[0])
    if not segs:
        return False
    writes = [w for w in segs if git_config_write(w)]
    return bool(writes) and any(os.path.basename(w[0]) in ("git", "gh") and w not in writes for w in segs)


# コマンド全体を見る判定。区切りごとの判定では見えないもの。(控えで比べるときの印, 当たるか, 理由)
WHOLE_CHECKS = (
    ("__stdin_shell__", stdin_shell, "パイプなどでシェルの標準入力に流した git・gh は中身を確かめられない"),
    ("__config_then_git__", config_then_git,
     "同じコマンドで git の設定やリモートを書き換えてから流す git・gh は、push 先や流すものを確かめられない"),
    ("__risky_env__", risky_env, f"{'・'.join(RISKY_ENV)}・{RISKY_ENV_PREFIX}…・GIT_EDITOR などの GIT_… を触るコマンドの git・gh は出し先を確かめられない"),
)


def task_bash(command, cwd):
    parts = judged(command, cwd)
    if parts is None:
        return "ask-up", "コマンドを読めなかった"
    for _, verdict, why in parts:
        if verdict == "never":
            return verdict, why
    for _, hit, why in WHOLE_CHECKS:
        if hit(command, cwd):
            return "ask-up", why
    for _, verdict, why in parts:
        if verdict != "ok":
            return verdict, why
    return "ok", ""


def outward_parts(command, cwd):
    """判定で止まる区切りだけを、語の列で返す(控えとの照合はこの範囲で比べる)。"""
    parts = judged(command, cwd)
    if parts is None:
        return [["__raw__", command.strip()]]  # 読めないコマンドは、控えと字面で比べる
    out = [w for w, verdict, _ in parts if verdict != "ok"]
    got = env_words(command)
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
