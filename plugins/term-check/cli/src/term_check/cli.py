"""Find the words a list says not to use, in Japanese text on standard input."""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
from pathlib import Path

from . import masking, termlist

FOUND, CLEAN, UNDECIDED = 1, 0, 2


class CannotDecide(Exception):
    pass


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="term-check",
        description="標準入力の日本語の文から、一覧にある言葉が語として出ている所を見つける。",
        epilog="終了コード:0 = 見つからない、1 = 見つかった、2 = 判定できない(一覧が読めない、辞書が無いなど)",
    )
    what = p.add_mutually_exclusive_group(required=True)
    what.add_argument("--terms", type=Path, metavar="FILE", help="言葉の一覧(Markdown。`- 言葉、言葉 → 代わり` の行を読む)")
    what.add_argument("--person", action="store_true", help="物を人のように書いた文を挙げる(記録用。term-check-person パッケージで動く)")
    p.add_argument("--json", action="store_true", help="JSON で出す")
    return p


def _decode(data: bytes, what: str) -> str:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as e:
        raise CannotDecide(f"{what}が UTF-8 ではない: {e}") from e


def _check_terms(path: Path, text: str) -> list[dict]:
    try:
        data = path.read_bytes()
    except OSError as e:
        raise CannotDecide(f"一覧を読めない: {path} ({e.strerror})") from e
    entries = termlist.parse(_decode(data, "一覧").removeprefix("\ufeff"))
    if not entries:
        raise CannotDecide(f"一覧に `- 言葉 → 代わり` の行が無い: {path}")
    from .matcher import Analyzer, Matcher

    found = Matcher(entries, Analyzer()).find(text, masking.mask(text))
    return [{"term": f.entry.term, "instead": f.entry.instead, "text": f.text, "start": f.start, "end": f.end} for f in found]


def _check_person(text: str) -> list[dict]:
    from . import person

    return person.find(text, masking.mask(text))


def _human(finding: dict, text: str) -> str:
    line = text.count("\n", 0, finding["start"]) + 1
    column = finding["start"] - (text.rfind("\n", 0, finding["start"]) + 1) + 1
    if "term" in finding:
        return f"{line}:{column}: 「{finding['term']}」→「{finding['instead']}」: {finding['text']}"
    return f"{line}:{column}: {finding['reason']}: {finding['text']}"


def run(args: argparse.Namespace) -> int:
    text = _decode(sys.stdin.buffer.read(), "標準入力")
    findings = _check_person(text) if args.person else _check_terms(args.terms, text)
    if args.json:
        out = json.dumps({"findings": findings}, ensure_ascii=False) + "\n"
    else:
        out = "".join(_human(f, text) + "\n" for f in findings)
    sys.stdout.buffer.write(out.encode("utf-8"))
    sys.stdout.buffer.flush()
    return FOUND if findings else CLEAN


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return run(args)
    except Exception as e:  # Python would exit with 1, which means "found" here
        if isinstance(e, OSError):  # the output cannot be written; keep Python from failing again on exit
            with contextlib.suppress(Exception):
                os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        message = str(e) if isinstance(e, CannotDecide) else f"判定できない: {type(e).__name__}: {e}"
        with contextlib.suppress(Exception):  # there may be no standard error to write to
            sys.stderr.buffer.write(f"term-check: {message}\n".encode("utf-8", "replace"))
        return UNDECIDED
