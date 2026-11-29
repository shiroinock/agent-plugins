#!/usr/bin/env python3
"""orca-desk の hook。役が決まらないセッションでは何もしない。

役の決め方(先に当たったもの):
  1. 環境変数 ORCA_DESK_ROLE
  2. 状態ディレクトリの roles.json({"<パス>": "<役>"})で、cwd とぴったり同じパス
     (窓口と束ね役の作業場所。前方一致にしないのは、その下のリポジトリまで同じ役にしないため)
  3. config.json の taskRoots のどれかの下なら task
状態ディレクトリは $ORCA_DESK_STATE、無ければ $XDG_STATE_HOME/orca-desk(既定は ~/.local/state/orca-desk)。
"""
import json
import os
import re
import shlex
import subprocess
import sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.environ.get("ORCA_DESK_STATE") or os.path.join(
    os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "orca-desk")
ROLES = ("concierge", "coordinator", "task")

SEPARATORS = {";", "&&", "||", "|", "&", "(", ")"}
NEEDS_OK = [("gh", "pr", "comment"), ("gh", "pr", "review"), ("gh", "issue", "create"),
            ("gh", "issue", "comment"), ("gh", "release", "create")]
ROUTING = (
    "[orca-desk 束ね役の注意] タスクと規則から答えが決まる質問は自分で reply する。"
    "ユーザーの判断が要るもの(前もって OK の範囲の外の外向きの操作、仕様の選択、方針の衝突、止まったタスク)だけ窓口へ ask で上げる。"
    "完了と進捗はタスクが終わるたびにまとめて一通。細かいやり取りは上げない。"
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
        if role in ROLES and cwd == os.path.realpath(os.path.expanduser(path)):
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


def run(args, cwd):
    r = subprocess.run(args, cwd=cwd, capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else ""


def segments(command):
    """コマンドを ; && | などで区切り、各区切りの語の列を返す。読めなければ None。"""
    try:
        lex = shlex.shlex(command, posix=True, punctuation_chars=";&|()")
        lex.whitespace_split = True
        tokens = list(lex)
    except ValueError:
        return None
    out, seg = [], []
    for tok in tokens + [";"]:
        if tok in SEPARATORS:
            words = seg
            while words and re.fullmatch(r"\w+=.*", words[0]):  # 先頭の VAR=... を飛ばす
                words = words[1:]
            if words:
                out.append(words)
            seg = []
        else:
            seg.append(tok)
    return out


def git_args(words, cwd):
    """git の大域オプション(-C dir、-c k=v)を外し、(作業ディレクトリ, サブコマンド以降)を返す。"""
    i = 1
    while i < len(words) and words[i].startswith("-"):
        if words[i] in ("-C", "-c") and i + 1 < len(words):
            if words[i] == "-C":
                cwd = os.path.join(cwd, words[i + 1])
            i += 2
        else:
            i += 1
    return cwd, words[i:]


def repo_of_url(url):
    m = re.search(r"github\.com[:/]([^/]+)/([^/]+?)(?:\.git)?/?$", url or "")
    return (m.group(1), m.group(2)) if m else None


def own_repo(owner_repo):
    if not owner_repo or not OWNER or owner_repo[0] != OWNER:
        return False
    fork = run(["gh", "api", f"repos/{owner_repo[0]}/{owner_repo[1]}", "--jq", ".fork"], None)
    return fork == "false"


def default_branch(owner_repo):
    return run(["gh", "api", f"repos/{owner_repo[0]}/{owner_repo[1]}", "--jq", ".default_branch"], None)


def check_push(rest, cwd):
    """git push が前もって OK の範囲か。(True/False, 理由)"""
    args = rest[1:]
    if any(a in ("-f", "--force", "--force-with-lease", "--mirror", "--delete", "-d") or
           a.startswith("--force") for a in args):
        return False, "force push や削除は前もって OK の範囲の外"
    pos = [a for a in args if not a.startswith("-")]
    remote = pos[0] if pos else (run(["git", "config", f"branch.{run(['git', 'branch', '--show-current'], cwd)}.remote"], cwd) or "origin")
    target = repo_of_url(run(["git", "remote", "get-url", remote], cwd))
    if not own_repo(target):
        return False, f"push 先 {remote} が自分のリポジトリ(フォーク以外)ではない"
    refs = pos[1:] or [run(["git", "branch", "--show-current"], cwd)]
    base = default_branch(target)
    for ref in refs:
        dst = ref.split(":")[-1].removeprefix("+").removeprefix("refs/heads/")
        if ref.startswith("+"):
            return False, "force push は前もって OK の範囲の外"
        if not dst or dst == base or dst == "HEAD":
            return False, f"既定ブランチ({base})や HEAD への push は前もって OK の範囲の外"
    return True, ""


def check_pr_create(rest, cwd):
    args = rest[2:]
    repo = None
    for i, a in enumerate(args):
        if a in ("-R", "--repo") and i + 1 < len(args):
            repo = tuple(args[i + 1].split("/")[-2:])
        elif a.startswith("--repo="):
            repo = tuple(a.split("=", 1)[1].split("/")[-2:])
    if repo is None:
        repo = repo_of_url(run(["git", "remote", "get-url", "origin"], cwd))
    if not own_repo(repo):
        return False, "PR の出し先が自分のリポジトリ(フォーク以外)ではない"
    return True, ""


def outward_parts(command):
    """外向きの操作に当たる区切りだけを、語の列で返す(2>&1 などの付け足しは比べない)。"""
    out = []
    for words in segments(command) or []:
        words = [w for w in words if not re.fullmatch(r"\d?>&?\d*|\d?>>?|&>", w)]
        if words[:1] == ["git"] and "push" in words or words[:1] == ["gh"]:
            out.append(words)
    return out


def same_outward(approved, command):
    a, c = outward_parts(approved), outward_parts(command)
    return bool(a) and a == c


def take_approval(command):
    """束ね役が書いた承認の控えに、このコマンドとぴったり同じものがあれば消して True。"""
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
        if same_outward(rec.get("command", ""), command):
            os.remove(p)
            return rec
    return None


def writes_via_api(words):
    """gh api が GET 以外で叩くか(-X/--method、または -f/-F/--field/--raw-field/--input があると POST になる)。"""
    for i, w in enumerate(words):
        if w in ("-X", "--method") and i + 1 < len(words):
            return words[i + 1].upper() != "GET"
        if w.startswith("--method=") or (w.startswith("-X") and len(w) > 2):
            return w.split("=", 1)[-1].removeprefix("-X").upper() != "GET"
    return any(w in ("-f", "-F", "--field", "--raw-field", "--input") or
               w.startswith(("--field=", "--raw-field=", "--input=")) for w in words)


def task_bash(command, cwd):
    segs = segments(command)
    if segs is None:
        return "ask-up", "コマンドを読めなかった"
    for words in segs:
        if words[0] == "git":
            wcwd, rest = git_args(words, cwd)
            if rest[:1] == ["push"]:
                ok, why = check_push(rest, wcwd)
                if not ok:
                    return "ask-up", why
        elif words[0] == "gh":
            sub = tuple(w for w in words[1:3])
            if sub == ("pr", "merge"):
                return "never", "エージェントはマージしない。マージ予約からの自動マージに任せる"
            if sub == ("pr", "create"):
                ok, why = check_pr_create(words, cwd)
                if not ok:
                    return "ask-up", why
            if ("gh",) + sub in NEEDS_OK:
                return "ask-up", "issue・コメント・リリースの投稿はそのたびに OK が要る"
            if sub[:1] == ("api",) and writes_via_api(words):
                return "ask-up", "gh api での書き込み(GET 以外)はそのたびに OK が要る"
    return "ok", ""


def in_git_repo(path):
    d = path if os.path.isdir(path) else os.path.dirname(path) or "."
    while d and not os.path.isdir(d):
        d = os.path.dirname(d)
    return run(["git", "-C", d, "rev-parse", "--is-inside-work-tree"], None) == "true"


def main():
    ev = json.load(sys.stdin)
    role = resolve_role(ev.get("cwd"))
    if not role:
        sys.exit(0)
    name = ev.get("hook_event_name")
    cwd = ev.get("cwd") or os.getcwd()

    if name == "SessionStart":
        log(role, f"SessionStart source={ev.get('source')} cwd={cwd}")
        with open(os.path.join(HERE, "..", "roles", f"{role}.md")) as f:
            emit({"hookSpecificOutput": {"hookEventName": "SessionStart",
                                         "additionalContext": f.read()}})

    if name == "UserPromptSubmit" and role == "coordinator":
        log(role, "UserPromptSubmit reminder")
        emit({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit",
                                     "additionalContext": ROUTING}})

    if name == "PreToolUse":
        tool = ev.get("tool_name")
        inp = ev.get("tool_input") or {}
        if role == "task" and tool == "Bash":
            command = inp.get("command", "")
            verdict, why = task_bash(command, cwd)
            if verdict == "ok":
                sys.exit(0)
            if verdict == "ask-up":
                rec = take_approval(command)
                if rec:
                    log(role, f"allow by approval {rec.get('id')}: {command}")
                    decide("PreToolUse", "allow", f"orca-desk: 承認の控え {rec.get('id')} で通した")
            log(role, f"deny ({verdict}): {why}: {command}")
            if verdict == "never":
                decide("PreToolUse", "deny", f"orca-desk: {why}")
            decide("PreToolUse", "deny",
                   f"orca-desk: {why}。束ね役に ask で、このコマンドをそのまま添えて OK を求める。"
                   "OK が下りたら、同じコマンドを一字も変えずに流し直す")
        if role in ("concierge", "coordinator") and tool in ("Edit", "Write", "NotebookEdit"):
            path = inp.get("file_path") or inp.get("notebook_path") or ""
            if path and in_git_repo(path):
                log(role, f"deny edit: {path}")
                decide("PreToolUse", "deny",
                       f"orca-desk: {role} はリポジトリの中を編集しない。タスクのワーカーに任せる")
    sys.exit(0)


if __name__ == "__main__":
    main()
