"""shot-annotate publish: put PR images on an orphan branch of the repo and print the
Markdown (or a rewritten PR body) that shows them.

Before anything leaves the machine every image is OCR-read and checked against a list of
forbidden words (read from the user's XDG config, never from this repository) and a few
built-in shapes (home-directory paths, e-mail addresses, token-like strings). The image is
re-encoded from its pixels, so EXIF / text chunks / ICC profiles are gone.

Nothing here talks to the GitHub API: the images go up with a plain `git push` (the git
credential helper decides who that is), and the PR body is written by the caller with
`gh pr edit --body-file` from the file this command produces.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import urllib.parse
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageOps

from .cli import UsageError, load_rgb

BRANCH = "pr-images"
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
MAX_OCR_SIDE = 4000
OCR_TIMEOUT = 180
PUSH_ATTEMPTS = 3
COMMIT_IDENTITY = ("shot-annotate", "shot-annotate@users.noreply.github.com")


class CheckFailed(Exception):
    """An image or text must not be uploaded (exit code 3)."""


# ---- text normalisation and the forbidden-word check ---------------------------------


_GAP_BEFORE_MARK = re.compile(r"\s+(?=[\u0300-\u036f\u3099-\u309c\uff9e\uff9f])")


def _ignorable(ch: str) -> bool:
    cp = ord(ch)
    return (
        unicodedata.category(ch) == "Cf"
        or cp in (0x034F, 0x115F, 0x1160, 0x3164, 0xFFA0)
        or 0x180B <= cp <= 0x180F
        or 0xFE00 <= cp <= 0xFE0F
        or 0xE0100 <= cp <= 0xE01EF
    )


def norm(s: str) -> str:
    """NFKC (full-width -> ASCII), no invisible characters, case-folded, katakana -> hiragana."""
    # default-ignorable characters go first: left between a base and a combining mark they would stop NFKC composing them
    s = "".join(ch for ch in s if not _ignorable(ch))
    # OCR may put a gap before a (semi-)voiced mark, and NFKC turns the spacing forms (゛ ﾞ) into "space + mark": close the gap, compose again
    s = re.sub(_GAP_BEFORE_MARK, "", s)
    s = unicodedata.normalize("NFKC", s)
    s = re.sub(_GAP_BEFORE_MARK, "", s)
    s = unicodedata.normalize("NFKC", s)
    # format/control characters and stray combining marks (zero-width joiners, variation selectors, U+034F ...)
    s = "".join(ch for ch in s if ch.isspace() or unicodedata.category(ch) not in ("Cf", "Cc", "Mn", "Me"))
    s = s.casefold()
    return "".join(chr(ord(ch) - 0x60) if "\u30a1" <= ch <= "\u30f6" else ch for ch in s)


def squash(s: str) -> str:
    return "".join(ch for ch in s if not ch.isspace())


# OCR often swaps look-alike glyphs; match on a folded form so those misreads still hit.
_FOLD = str.maketrans({"1": "l", "|": "l", "i": "l", "!": "l", "0": "o"})


def fold(s: str) -> str:
    return s.translate(_FOLD)


@dataclass(frozen=True)
class Pattern:
    name: str
    regex: re.Pattern[str]
    spaced_only: bool = False  # needs word boundaries, so never run on whitespace-less text
    per_line: bool = False  # looser shape: do not let it run over a line break


def _loose(word: str) -> str:
    """A word as a regex that also accepts the usual OCR look-alikes of its i/l/o letters."""
    return "".join("[il1|!]" if ch in "il" else "[o0]" if ch == "o" else re.escape(ch) for ch in word)


def _f(literal: str) -> str:
    """A literal piece of a pattern, folded the same way as the text it is matched against."""
    return re.escape(fold(literal))


# `Authorization: `, also as a quoted JSON/header pair ("Authorization": "Bearer ...") or with ; read for :
_AUTH_HEADER = rf"{_loose('authorization')}[\"']? ?[:;=] ?[\"']? ?"

# Matched against fold(text) (spaced_only ones against the unfolded text), so every folded literal goes through _f().
DEFAULT_PATTERNS = [
    Pattern("ホームディレクトリのパス(/Users/・/home/・C:\\Users\\)", re.compile(rf"(?:{_f('/users/')}|{_f('/home/')}[a-z0-9_.-]|[a-z]:[\\/]{_f('users')}[\\/])")),
    Pattern("メールアドレス", re.compile(r"[\w.%+-]+@[\w-]+(?:\.[\w-]+)+")),  # \w: internationalised names too
    Pattern("GitHub のトークン(ghp_・gho_・ghu_・ghs_・ghr_)", re.compile(rf"{_f('gh')}[pousr]_[a-z0-9]{{6,}}")),
    Pattern("GitHub の fine-grained トークン(github_pat_)", re.compile(rf"{_f('github_pat_')}[a-z0-9_]{{6,}}")),
    # sk- keys may come out of OCR split by spaces; matched on the unfolded text (spaced_only), so \d is a real digit.
    Pattern("sk- で始まる API キー", re.compile(r"(?<![a-z0-9])s ?k ?-(?=(?:[a-z_ -]*\d){2})[ ]?(?:[a-z0-9_-][ ]?){12,}"), spaced_only=True),
    # AKIA/ASIA + the rest as one token, possibly wrapped once, also right after the prefix (not "Asia Pacific region" run together by whitespace removal)
    Pattern("AWS のアクセスキー", re.compile(rf"(?<![a-z0-9])(?:{_loose('akia')}|{_loose('asia')})(?:(?:[a-z0-9][ ]?){{12,16}}|[ ][a-z0-9]{{16}}(?![a-z0-9]))"), spaced_only=True),
    Pattern("AWS のアクセスキー ID の設定行", re.compile(rf"{_f('aws_access_key_id')}\"? ?[:=]|{_f('accesskeyid')}\"? ?[:=]")),
    Pattern("AWS の秘密の資格情報の名前", re.compile(rf"{_f('aws_secret_access_key')}|{_f('aws_session_token')}|(?:{_f('secretaccesskey')}|{_f('sessiontoken')})\"? ?[:=]")),
    Pattern("Slack のトークン", re.compile(rf"{_f('xox')}[baprs]-[a-z0-9-]{{6,}}")),
    Pattern("JWT らしい文字列", re.compile(rf"{_f('eyj')}[a-z0-9_-]{{10,}}\.[a-z0-9_-]{{6,}}")),
    Pattern("秘密鍵のヘッダー", re.compile(rf"-----{_f('begin')}[a-z ]*{_f('private key')}")),
    Pattern("1Password の参照(op://)", re.compile(rf"{_f('op://')}[a-z0-9]")),
    # An "Authorization: Bearer|Basic" header on screen is refused whatever the value looks like: OCR and line wraps make
    # the value unreliable to read, and such a header is nearly always a real credential.
    Pattern("Authorization の Bearer / Basic ヘッダー", re.compile(rf"{_AUTH_HEADER}(?:bearer|basic)(?![a-z])"), spaced_only=True),
    Pattern("Bearer トークン", re.compile(r"bearer[: ]+[a-z0-9._~+/=-]{20,}"), spaced_only=True),
]


def default_deny_file() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "shot-annotate" / "deny.txt"


def load_deny(path: Path) -> list[tuple[int, str]]:
    """(line number, word). Blank lines and lines starting with # are skipped."""
    words: list[tuple[int, str]] = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if len(squash(norm(line))) < 2:
            raise UsageError(f"{path} の {n} 行目: 禁止の語は 2 文字以上にする(1 文字だと何でも止まる)")
        words.append((n, line))
    return words


def find_hits(text: str | list[str], deny: list[tuple[int, str]]) -> list[str]:
    """Reasons (rule names only; the matched text is never echoed) for refusing `text`.

    A list is checked piece by piece (one piece per OCR pass), so a rule never runs on words
    that came from two different passes glued together."""
    if isinstance(text, list):
        return list(dict.fromkeys(h for t in text for h in find_hits(t, deny)))
    if "%" in text:  # a URL on screen carries percent-encoded text (?q=name%40example.invalid), maybe wrapped inside "%40"
        closed = re.sub(r"%\s*([0-9a-f])\s*([0-9a-f])", r"%\1\2", text, flags=re.I)
        once = urllib.parse.unquote(closed)
        twice = urllib.parse.unquote(once)
        pieces = list(dict.fromkeys([text, closed, once, twice]))
        return list(dict.fromkeys(h for t in pieces for h in _find_hits(t, deny)))
    return _find_hits(text, deny)


def _find_hits(text: str, deny: list[tuple[int, str]]) -> list[str]:
    normed = norm(text)
    spaced = " ".join(normed.split())
    tight = squash(spaced)
    hits: list[str] = []
    folded_spaced = fold(spaced)
    folded = fold(tight)
    for p in DEFAULT_PATTERNS:
        if p.spaced_only:
            if p.per_line:
                found = any(p.regex.search(" ".join(line.split())) for line in normed.splitlines())
            else:
                found = bool(p.regex.search(spaced))
            if found:
                hits.append(p.name)
        elif p.regex.search(folded_spaced) or p.regex.search(folded):
            hits.append(p.name)
    for n, word in deny:
        if fold(squash(norm(word))) in folded:
            hits.append(f"禁止の語の一覧の {n} 行目")
    return hits


# ---- images ----------------------------------------------------------------------------


def safe_stem(path: Path) -> str:
    s = unicodedata.normalize("NFKC", path.stem)
    s = re.sub(r"[^A-Za-z0-9._-]+", "-", s).strip("-._")[:40]
    return s or "image"


def strip_metadata(img: Image.Image) -> bytes:
    """Re-encode from raw pixels into a fresh PNG: nothing but the pixels survives."""
    img = img.convert("RGB")
    clean = Image.frombytes("RGB", img.size, img.tobytes())
    buf = io.BytesIO()
    clean.save(buf, format="PNG", optimize=True)
    data = buf.getvalue()
    left = Image.open(io.BytesIO(data))
    if left.info or left.getexif():
        raise CheckFailed("メタデータが消えなかった")
    return data


@dataclass
class Staged:
    source: Path
    caption: str
    name: str  # file name on the branch
    data: bytes
    image: Image.Image


def check_ocr_languages(lang: str) -> None:
    """tesseract falls back to the languages it can load and still exits 0: refuse that."""
    if shutil.which("tesseract") is None:
        raise CheckFailed("tesseract が PATH に無い。OCR の検査ができないので上げない")
    try:
        r = subprocess.run(["tesseract", "--list-langs"], capture_output=True, text=True, errors="replace", timeout=60)
    except (subprocess.TimeoutExpired, OSError) as e:
        raise CheckFailed(f"tesseract を流せなかった({e})。OCR の検査ができないので上げない") from e
    have = {ln.strip() for ln in r.stdout.splitlines()[1:] if ln.strip()}
    missing = [x for x in lang.split("+") if x not in have]
    if r.returncode != 0 or not have or missing:
        raise CheckFailed(f"tesseract に言語 {', '.join(missing) or lang} が入っていない。OCR の検査が欠けるので上げない")


TILE = 1600  # a side above 2 * this is cut into overlapping tiles so small text can still be enlarged
TILE_OVERLAP = 400
TILE_OVERLAP_BIG = 1000  # no whole-image pass for these, so a word up to this wide must still fit whole in some tile
MAX_WHOLE_SIDE = 8000  # beyond this the whole-image pass runs on a shrunk copy (tesseract stops at 32767 px); the tiles cover the rest


def tiles(size: tuple[int, int]) -> list[tuple[int, int, int, int]]:
    """Crop boxes covering the image: just the whole of it when it is small enough to enlarge as is."""
    w, h = size
    if max(w, h) * 2 <= MAX_OCR_SIDE:
        return [(0, 0, w, h)]

    overlap = TILE_OVERLAP_BIG if max(w, h) > MAX_WHOLE_SIDE else TILE_OVERLAP

    def spans(n: int) -> list[tuple[int, int]]:
        if n <= TILE:
            return [(0, n)]
        step = TILE - overlap
        starts = list(range(0, n - TILE, step)) + [n - TILE]
        return [(a, a + TILE) for a in starts]

    return [(x0, y0, x1, y1) for y0, y1 in spans(h) for x0, x1 in spans(w)]


def ocr_text(img: Image.Image, lang: str) -> list[str]:
    """The text of each tesseract pass: per tile, over contrast variants (light, dark, per colour channel)."""
    check_ocr_languages(lang)
    boxes = tiles(img.size)
    if len(boxes) == 1:
        return _ocr_tile(img, lang, 2)
    # Enlarged tiles read small text; the whole image (not enlarged) reads long words that would straddle a seam.
    whole = img
    if max(img.size) > MAX_WHOLE_SIDE:  # shrunk, not skipped: it still reads the very long words no tile holds
        k = MAX_WHOLE_SIDE / max(img.size)
        whole = img.resize((max(1, round(img.width * k)), max(1, round(img.height * k))), Image.LANCZOS)
    chunks = _ocr_tile(whole, lang, 1)
    for box in boxes:
        chunks += _ocr_tile(img.crop(box), lang, 2)
    return chunks


def _ocr_tile(img: Image.Image, lang: str, scale: int) -> list[str]:
    # Text can differ from its background in hue only (same luminance): read each colour channel as well.
    rgb = img.convert("RGB")
    planes = [rgb.convert("L"), *rgb.split()]
    if scale != 1:
        planes = [p.resize((p.width * scale, p.height * scale), Image.LANCZOS) for p in planes]
    planes = [ImageOps.autocontrast(p) for p in planes]
    chunks: list[str] = []
    for i, picture in enumerate([x for p in planes for x in (p, ImageOps.invert(p))]):
        buf = io.BytesIO()
        picture.save(buf, format="PNG")
        for psm in ("11", "6") if i < 2 else ("11",):
            try:  # the image goes in on stdin: tesseract mis-reads some temp-dir paths
                r = subprocess.run(
                    ["tesseract", "stdin", "stdout", "-l", lang, "--psm", psm],
                    input=buf.getvalue(), capture_output=True, timeout=OCR_TIMEOUT,
                )
            except (subprocess.TimeoutExpired, OSError) as e:
                raise CheckFailed(f"tesseract を流せなかった({e})。OCR の検査ができないので上げない") from e
            if r.returncode != 0:
                detail = " ".join(r.stderr.decode("utf-8", "replace").split())[:200]
                raise CheckFailed(f"tesseract が失敗した(終わりのコード {r.returncode}: {detail})。OCR の検査ができないので上げない")
            err = r.stderr.decode("utf-8", "replace")
            if re.search(r"failed loading language|could not initialize tesseract|error opening data file", err, re.I):
                raise CheckFailed("tesseract が言語を読み込めなかった。OCR の検査が欠けるので上げない")
            chunks.append(r.stdout.decode("utf-8", "replace"))
    return chunks


# ---- git -------------------------------------------------------------------------------


_GIT_ENV_DROP = re.compile(
    r"^GIT_(DIR|WORK_TREE|INDEX_FILE|OBJECT_DIRECTORY|ALTERNATE_OBJECT_DIRECTORIES|COMMON_DIR|NAMESPACE|CEILING_DIRECTORIES"
    r"|DISCOVERY_ACROSS_FILESYSTEM|PREFIX|SHALLOW_FILE|REPLACE_REF_BASE|NO_REPLACE_OBJECTS|CONFIG_COUNT|CONFIG_PARAMETERS)$"
    r"|^GIT_CONFIG_(KEY|VALUE)_\d+$"
)


def run_git(cwd: Path, *args: str, check: bool = True, input: bytes | None = None, extra: dict[str, str] | None = None) -> subprocess.CompletedProcess[bytes]:
    # Never let the caller's repository (GIT_DIR and friends) or extra config leak into the scratch repo;
    # the user's ordinary config files (credential helper, url rewrites) stay.
    env = {k: v for k, v in os.environ.items() if not _GIT_ENV_DROP.match(k)}
    env["GIT_TERMINAL_PROMPT"] = "0"
    # Credential helpers stay; an askpass program (a GUI prompt, a hung script) must not be started.
    env["GIT_ASKPASS"] = env["SSH_ASKPASS"] = "false"
    env.update(extra or {})
    cmd = ["git", "-c", f"core.hooksPath={os.devnull}", "-c", "core.askPass=false", "-c", "commit.gpgsign=false", "-c", "gc.auto=0", *args]
    try:
        r = subprocess.run(cmd, cwd=cwd, env=env, input=input, capture_output=True, timeout=300)
    except (subprocess.TimeoutExpired, OSError) as e:
        raise UsageError(f"git を流せなかった: {e}") from e
    if check and r.returncode != 0:
        raise UsageError(f"git {args[0]} が失敗した: {' '.join(r.stderr.decode('utf-8', 'replace').split())[:400]}")
    return r


def out(r: subprocess.CompletedProcess[bytes]) -> str:
    return r.stdout.decode("utf-8", "replace")


def push_images(remote: str, pr: int, staged: list[Staged]) -> bool:
    """Add <pr>/<name> to the orphan branch. False when every file was already there.

    The commit is built with plumbing (hash-object / update-index / commit-tree), never from a
    checkout: no attributes or clean filters touch the checked bytes, and no file is written
    through a symlink that the existing branch might hold.
    """
    last = ""
    for _ in range(PUSH_ATTEMPTS):
        with tempfile.TemporaryDirectory(prefix="shot-annotate-git-") as tmp:
            work = Path(tmp)
            run_git(work, "init", "-q")
            run_git(work, "remote", "add", "origin", remote)
            fetch_to = out(run_git(work, "remote", "get-url", "--all", "origin")).splitlines()
            push_to = out(run_git(work, "remote", "get-url", "--push", "--all", "origin")).splitlines()
            if len(fetch_to) != 1 or push_to != fetch_to:  # pushInsteadOf / pushurl would send the push elsewhere than the check
                raise UsageError("push 先が取得元と一致しない(url.<base>.pushInsteadOf や pushurl の設定を確かめる)")
            exists = bool(out(run_git(work, "ls-remote", "--heads", "origin", f"refs/heads/{BRANCH}")).strip())
            parent: list[str] = []
            if exists:
                run_git(work, "fetch", "-q", "--depth", "1", "origin", BRANCH)
                head = out(run_git(work, "rev-parse", "FETCH_HEAD^{commit}")).strip()
                names = out(run_git(work, "ls-tree", "-r", "-z", "--name-only", head)).split("\0")
                if any(t == ".github" or t.startswith(".github/") for t in names):
                    raise UsageError(f"{BRANCH} の枝に .github がある(push で Actions が動きうるので上げない)")
                top = [e for e in out(run_git(work, "ls-tree", "-z", head)).split("\0") if e]
                if any(not re.fullmatch(r"040000 tree [0-9a-f]+\t\d+", e) for e in top):  # only real <PR 番号>/ directories
                    raise UsageError(f"{BRANCH} の枝に <PR 番号>/ のディレクトリ以外がある(この道具が作った枝ではない。main から作った枝かもしれないので上げない)")
                run_git(work, "read-tree", head)
                parent = ["-p", head]
            for s in staged:
                blob = out(run_git(work, "hash-object", "-w", "--no-filters", "--stdin", input=s.data)).strip()
                run_git(work, "update-index", "--add", "--cacheinfo", f"100644,{blob},{pr}/{s.name}")
            tree = out(run_git(work, "write-tree")).strip()
            if exists and tree == out(run_git(work, "rev-parse", f"{head}^{{tree}}")).strip():
                return False
            name, email = COMMIT_IDENTITY
            who = {"GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email, "GIT_COMMITTER_NAME": name, "GIT_COMMITTER_EMAIL": email}
            commit = out(  # the environment wins over user.name, so a caller's GIT_AUTHOR_* must be overwritten, not left alone
                run_git(work, "commit-tree", tree, *parent, "-m", f"shot-annotate publish: PR #{pr} の画像", extra=who)
            ).strip()
            r = run_git(work, "push", "-q", "origin", f"{commit}:refs/heads/{BRANCH}", check=False)
            if r.returncode == 0:
                return True
            last = " ".join(r.stderr.decode("utf-8", "replace").split())[:400]
            if not re.search(r"non-fast-forward|fetch first|rejected|already exists|cannot lock ref", last):
                break
    raise UsageError(f"{BRANCH} の枝に push できなかった: {last}")


# ---- body ------------------------------------------------------------------------------

# A placeholder line may sit in a list item ("- ", "* ", "+ ", "1. ", "1) ", "- [ ] "): the marker is kept when the image goes in.
PLACEHOLDER_RE = re.compile(
    r"^(?P<indent>\s*)(?P<mark>(?:(?:[-*+]|\d{1,9}[.)])[ \t]+(?:\[[ xX]\][ \t]+)?)?)[(（]画像[:：]\s*(?P<cap>.*?)\s*[)）]\s*$"
)


LIST_ITEM_RE = re.compile(r"^[ \t]*(?:[-*+]|\d{1,9}[.)])[ \t]+")


def md_image(caption: str, url: str) -> str:
    alt = re.sub(r"([\[\]\\])", r"\\\1", " ".join(caption.split()))
    return f"![{alt}]({url})"


def rewrite_body(body: str, images: dict[str, str]) -> tuple[str, set[str], list[str]]:
    """Swap `(画像:<説明>)` lines (also as list items) for images. Returns (body, captions used, placeholders left)."""
    used: set[str] = set()
    left: list[str] = []
    out: list[str] = []
    in_list = False  # the last non-blank line was a list item (or indented under one)
    for line in body.splitlines():
        m = PLACEHOLDER_RE.match(line)
        if m:
            cap = " ".join(m.group("cap").split())
            if cap in images:
                used.add(cap)
                # Only a list item keeps its indent, and only when it is not deep enough to be an indented code block
                # (4 spaces or a tab) unless it is nested under a list above.
                indent, mark = "".join(c for c in m.group("indent") if c in " \t"), m.group("mark")  # U+3000 etc. match, but only ASCII indents are written back
                shallow = len(indent) < 4 and "\t" not in indent
                keep = in_list or (bool(mark) and shallow)
                out.append((indent if keep else "") + mark + images[cap])  # an image under a list item stays under it
                in_list = bool(mark) or (in_list and bool(indent))
                continue
            left.append(cap)
        if line.strip():
            in_list = bool(LIST_ITEM_RE.match(line)) or (in_list and line[0] in " \t")
        out.append(line)
    return "\n".join(out) + ("\n" if body.endswith("\n") else ""), used, left


# ---- command ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="shot-annotate publish",
        description=(
            f"PR の画像を OCR で検査してメタデータを消し、リポジトリの孤立した枝 {BRANCH} の <PR 番号>/ に push して、"
            "本文に入れる Markdown を出す。GitHub の API には触らない(本文は gh pr edit --body-file で書く)。"
        ),
    )
    p.add_argument("--repo", required=True, metavar="owner/name", help="画像を置くリポジトリ")
    p.add_argument("--pr", required=True, type=int, help="PR の番号")
    p.add_argument("--image", action="append", default=[], required=True, type=Path, help="上げる画像(何度でも)")
    p.add_argument("--caption", action="append", default=[], help="画像の説明(--image と同じ順・同じ数。無ければファイル名)")
    p.add_argument("--deny-file", type=Path, help="禁止の語の一覧(1 行 1 語、# は注釈)。既定は $XDG_CONFIG_HOME/shot-annotate/deny.txt")
    p.add_argument("--allow-missing-deny-file", action="store_true", help="禁止の語の一覧が無くても、組み込みの検査だけで進める")
    p.add_argument("--ocr-lang", default="jpn+eng", help="tesseract の言語(既定 jpn+eng)")
    p.add_argument("--body-file", type=Path, help="今の PR の本文。(画像:<説明>) の行を画像に差し替える")
    p.add_argument("--body-out", type=Path, help="差し替えた本文の書き出し先(--body-file と一緒に渡す)")
    p.add_argument("--remote-url", help="push 先(既定 https://github.com/<repo>.git。試験や別の資格のため)")
    p.add_argument("--dry-run", action="store_true", help="検査と出力だけして、push はしない")
    return p


def run(args: argparse.Namespace) -> int:
    if not REPO_RE.match(args.repo):
        raise UsageError(f"--repo は owner/name の形で渡す: {args.repo!r}")
    if args.pr < 1:
        raise UsageError("--pr は 1 以上")
    if len(args.caption) > len(args.image) or (args.caption and len(args.caption) != len(args.image)):
        raise UsageError("--caption は --image と同じ数だけ渡す(渡さないなら 1 つも渡さない)")
    if bool(args.body_file) != bool(args.body_out):
        raise UsageError("--body-file と --body-out は一緒に渡す")
    body = args.body_file.read_text(encoding="utf-8") if args.body_file else None
    deny_path = args.deny_file or default_deny_file()
    if args.body_out:
        # never delete or overwrite an input (body, deny list, image) — also through another name (case, hard link)
        for other in (args.body_file, deny_path, *args.image):
            if other.resolve() == args.body_out.resolve() or (args.body_out.exists() and other.exists() and os.path.samefile(other, args.body_out)):
                raise UsageError("--body-out は入力(--body-file・禁止の語の一覧・--image)と別のファイルにする")
        args.body_out.unlink(missing_ok=True)  # a failed run must not leave an old body for `gh pr edit` to send

    if deny_path.is_file():
        deny = load_deny(deny_path)
    elif args.allow_missing_deny_file:
        print(f"shot-annotate: 禁止の語の一覧が無い({deny_path.name})。組み込みの検査だけで進める", file=sys.stderr)
        deny = []
    else:
        raise UsageError(f"禁止の語の一覧が無い: {deny_path}(作るか、--deny-file で渡す。無しで進めるなら --allow-missing-deny-file)")

    captions = [" ".join(c.split()) for c in args.caption] or [safe_stem(p) for p in args.image]
    if len(set(captions)) != len(captions):
        raise UsageError("--caption が重複している")

    staged: list[Staged] = []
    problems: list[str] = []
    seen_names: set[str] = set()
    for n, (src, cap) in enumerate(zip(args.image, captions), 1):
        label = f"画像 {n} 枚目(--image の順)"  # never the file name: it may hold the very word that was caught
        img = load_rgb(src)
        data = strip_metadata(img)
        name = f"{safe_stem(src)}-{hashlib.sha256(data).hexdigest()[:10]}.png"
        if name in seen_names:
            raise UsageError(f"{label}: 同じ画像が 2 枚ある")
        seen_names.add(name)
        # the raw name too: sanitising turns "@" into "-" and would hide an e-mail address
        # the caption becomes image alt text: "zz&#117;ser" renders as the plain word, so check the decoded form too
        plain_cap = html.unescape(html.unescape(cap))
        for reason in find_hits([f"{src.name}\n{name}\n{cap}", plain_cap, re.sub(r"[*_`~\\]|<[^>\n]*>", "", plain_cap)], deny):
            problems.append(f"{label}: ファイル名か説明が {reason} に当たった")
        try:
            text = ocr_text(img, args.ocr_lang)
        except CheckFailed as e:
            raise CheckFailed(f"{label}: {e}") from e
        for reason in find_hits(text, deny):
            problems.append(f"{label}: 画像の文字が {reason} に当たった")
        staged.append(Staged(src, cap, name, data, img))

    base = f"https://github.com/{args.repo}/blob/{BRANCH}/{args.pr}"
    urls = {s.caption: f"{base}/{s.name}?raw=true" for s in staged}
    lines = {cap: md_image(cap, url) for cap, url in urls.items()}
    new_body, left = None, []
    if body is not None:
        new_body, used, left = rewrite_body(body, lines)
        missing = [str(n) for n, s in enumerate(staged, 1) if s.caption not in used]
        if missing:
            raise UsageError(f"本文に置き場の行 (画像:<説明>) が無い画像がある(--image の {', '.join(missing)} 枚目。--caption を本文の説明に合わせる)")
        # HTML character references (zz&#117;ser) render as the plain word on GitHub: check both forms
        # ... and so does "zz**user**" (emphasis), `zz<b></b>user` (tags): check with that markup removed too
        plain = html.unescape(html.unescape(new_body))
        unmarked = re.sub(r"[*_`~\\]|<[^>\n]*>", "", plain)
        for reason in find_hits([new_body, plain, unmarked], deny):
            problems.append(f"本文が {reason} に当たった")
    # the repo name is part of every URL we print (the fixed /blob/ part is not checked)
    for reason in find_hits([args.repo, f"https://github.com/{args.repo}", f"https://github.com/{args.repo}/"], deny):
        problems.append(f"--repo が {reason} に当たった")
    if problems:
        raise CheckFailed("検査に引っかかったので何も上げない:\n  " + "\n  ".join(dict.fromkeys(problems)))
    if new_body is not None and left:  # only after the checks: the text of a placeholder may be what was caught
        print(f"shot-annotate: 画像を渡していない置き場の行が {len(left)} 個残った", file=sys.stderr)

    # Write the new body next to its destination BEFORE pushing, so a bad --body-out fails while nothing has left
    # the machine; it only takes its real name once the images are up.
    staging = None
    if new_body is not None:
        fd, tmp_name = tempfile.mkstemp(prefix=args.body_out.name + ".", suffix=".shot-annotate-tmp", dir=args.body_out.parent)
        staging = Path(tmp_name)  # exclusive: never a file that was already there
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(new_body)
    try:
        if args.dry_run:
            print("shot-annotate: --dry-run なので push しない", file=sys.stderr)
        else:
            remote = args.remote_url or f"https://github.com/{args.repo}.git"
            pushed = push_images(remote, args.pr, staged)
            print(f"shot-annotate: {BRANCH} の枝に{'push した' if pushed else '同じ画像があった(push なし)'}", file=sys.stderr)
        if staging is not None:
            os.replace(staging, args.body_out)
    finally:
        if staging is not None:
            staging.unlink(missing_ok=True)
    sys.stdout.write("\n".join(lines[s.caption] for s in staged) + "\n")
    return 0


def main(argv: list[str]) -> int:
    args = build_parser().parse_args(argv)
    try:
        return run(args)
    except CheckFailed as e:
        print(f"shot-annotate publish: {e}", file=sys.stderr)
        return 3
    except (UsageError, OSError, MemoryError) as e:
        print(f"shot-annotate publish: {e}", file=sys.stderr)
        return 2
