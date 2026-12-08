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
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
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


def norm(s: str) -> str:
    """NFKC (full-width -> ASCII), no invisible characters, case-folded, katakana -> hiragana."""
    s = unicodedata.normalize("NFKC", s)
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Cf")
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


DEFAULT_PATTERNS = [
    Pattern("ホームディレクトリのパス(/Users/・/home/・C:\\Users\\)", re.compile(r"(?:/users/|/home/[a-z0-9_.-]|[a-z]:[\\/]users[\\/])")),
    Pattern("メールアドレス", re.compile(r"[a-z0-9._%+-]+@[a-z0-9-]+(?:\.[a-z0-9-]+)+")),
    Pattern("GitHub のトークン(ghp_・gho_・ghu_・ghs_・ghr_)", re.compile(r"gh[pousr]_[a-z0-9]{6,}")),
    Pattern("GitHub の fine-grained トークン(github_pat_)", re.compile(r"github_pat_[a-z0-9_]{6,}")),
    Pattern("sk- で始まる API キー", re.compile(r"(?<![a-z0-9])sk-[a-z0-9_-]{8,}"), spaced_only=True),
    Pattern("AWS のアクセスキー", re.compile(r"akia[a-z0-9]{12,}")),
    Pattern("Slack のトークン", re.compile(r"xox[baprs]-[a-z0-9-]{6,}")),
    Pattern("JWT らしい文字列", re.compile(r"eyj[a-z0-9_-]{10,}\.[a-z0-9_-]{6,}")),
    Pattern("秘密鍵のヘッダー", re.compile(r"-----begin[a-z ]*private key")),
    Pattern("1Password の参照(op://)", re.compile(r"op://[a-z0-9]")),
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


def find_hits(text: str, deny: list[tuple[int, str]]) -> list[str]:
    """Reasons (rule names only; the matched text is never echoed) for refusing `text`."""
    spaced = " ".join(norm(text).split())
    tight = squash(spaced)
    hits: list[str] = []
    for p in DEFAULT_PATTERNS:
        if p.regex.search(spaced) or (not p.spaced_only and p.regex.search(tight)):
            hits.append(p.name)
    folded = fold(tight)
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


def ocr_text(img: Image.Image, lang: str) -> str:
    """All text tesseract can find, over a few contrast variants (light and dark themes)."""
    if shutil.which("tesseract") is None:
        raise CheckFailed("tesseract が PATH に無い。OCR の検査ができないので上げない")
    gray = ImageOps.autocontrast(img.convert("L"))
    if max(gray.size) * 2 <= MAX_OCR_SIDE:
        gray = gray.resize((gray.width * 2, gray.height * 2), Image.LANCZOS)
    chunks: list[str] = []
    for picture in (gray, ImageOps.invert(gray)):
        buf = io.BytesIO()
        picture.save(buf, format="PNG")
        for psm in ("11", "6"):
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
            chunks.append(r.stdout.decode("utf-8", "replace"))
    return "\n".join(chunks)


# ---- git -------------------------------------------------------------------------------


def run_git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    cmd = ["git", "-c", f"core.hooksPath={os.devnull}", "-c", "commit.gpgsign=false", "-c", "gc.auto=0", *args]
    try:
        r = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, errors="replace", timeout=300)
    except (subprocess.TimeoutExpired, OSError) as e:
        raise UsageError(f"git を流せなかった: {e}") from e
    if check and r.returncode != 0:
        raise UsageError(f"git {args[0]} が失敗した: {' '.join(r.stderr.split())[:400]}")
    return r


def push_images(remote: str, pr: int, staged: list[Staged]) -> bool:
    """Add <pr>/<name> to the orphan branch. False when every file was already there."""
    last = ""
    for _ in range(PUSH_ATTEMPTS):
        with tempfile.TemporaryDirectory(prefix="shot-annotate-git-") as tmp:
            work = Path(tmp)
            run_git(work, "init", "-q")
            run_git(work, "remote", "add", "origin", remote)
            ls = run_git(work, "ls-remote", "--heads", "origin", f"refs/heads/{BRANCH}")
            if ls.stdout.strip():
                run_git(work, "fetch", "-q", "--depth", "1", "origin", BRANCH)
                run_git(work, "checkout", "-q", "-f", "-B", BRANCH, "FETCH_HEAD")
                tree = run_git(work, "ls-tree", "-r", "--name-only", "HEAD").stdout.splitlines()
                if any(t == ".github" or t.startswith(".github/") for t in tree):
                    raise UsageError(f"{BRANCH} の枝に .github がある(push で Actions が動きうるので上げない)")
            else:
                run_git(work, "symbolic-ref", "HEAD", f"refs/heads/{BRANCH}")  # no parent: shares nothing with main
            dest = work / str(pr)
            dest.mkdir(exist_ok=True)
            for s in staged:
                (dest / s.name).write_bytes(s.data)
            run_git(work, "add", "-A", "--", str(pr))
            if run_git(work, "diff", "--cached", "--quiet", check=False).returncode == 0 and ls.stdout.strip():
                return False
            name, email = COMMIT_IDENTITY
            run_git(
                work, "-c", f"user.name={name}", "-c", f"user.email={email}",
                "commit", "-q", "-m", f"shot-annotate publish: PR #{pr} の画像",
            )
            r = run_git(work, "push", "-q", "origin", f"HEAD:refs/heads/{BRANCH}", check=False)
            if r.returncode == 0:
                return True
            last = " ".join(r.stderr.split())[:400]
            if not re.search(r"non-fast-forward|fetch first|rejected|already exists|cannot lock ref", last):
                break
    raise UsageError(f"{BRANCH} の枝に push できなかった: {last}")


# ---- body ------------------------------------------------------------------------------

PLACEHOLDER_RE = re.compile(r"^\s*[(（]画像[:：]\s*(.*?)\s*[)）]\s*$")


def md_image(caption: str, url: str) -> str:
    alt = re.sub(r"([\[\]\\])", r"\\\1", " ".join(caption.split()))
    return f"![{alt}]({url})"


def rewrite_body(body: str, images: dict[str, str]) -> tuple[str, set[str], list[str]]:
    """Swap `(画像:<説明>)` lines for images. Returns (body, captions used, placeholders left)."""
    used: set[str] = set()
    left: list[str] = []
    out: list[str] = []
    for line in body.splitlines():
        m = PLACEHOLDER_RE.match(line)
        if m:
            cap = " ".join(m.group(1).split())
            if cap in images:
                used.add(cap)
                out.append(images[cap])
                continue
            left.append(cap)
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
    for src, cap in zip(args.image, captions):
        img = load_rgb(src)
        data = strip_metadata(img)
        name = f"{safe_stem(src)}-{hashlib.sha256(data).hexdigest()[:10]}.png"
        label = f"{safe_stem(src)}"
        if name in seen_names:
            raise UsageError(f"同じ画像が 2 枚ある: {src.name}")
        seen_names.add(name)
        for reason in find_hits(f"{name}\n{cap}", deny):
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
    new_body = None
    if body is not None:
        new_body, used, left = rewrite_body(body, lines)
        missing = [s.caption for s in staged if s.caption not in used]
        if missing:
            raise UsageError("本文に置き場の行 (画像:<説明>) が無い画像がある: " + " / ".join(missing))
        for reason in find_hits(new_body, deny):
            problems.append(f"本文が {reason} に当たった")
        for cap in left:
            print(f"shot-annotate: 画像を渡していない置き場の行が残った: (画像:{cap})", file=sys.stderr)
    if problems:
        raise CheckFailed("検査に引っかかったので何も上げない:\n  " + "\n  ".join(dict.fromkeys(problems)))

    if args.dry_run:
        print("shot-annotate: --dry-run なので push しない", file=sys.stderr)
    else:
        remote = args.remote_url or f"https://github.com/{args.repo}.git"
        pushed = push_images(remote, args.pr, staged)
        print(f"shot-annotate: {BRANCH} の枝に{'push した' if pushed else '同じ画像があった(push なし)'}", file=sys.stderr)
    if new_body is not None:
        args.body_out.write_text(new_body, encoding="utf-8")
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
