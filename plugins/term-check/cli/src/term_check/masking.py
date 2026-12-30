"""Blank out the parts of a text that are not looked at: code, URLs, quoted lines, short 「」 quotes.

Every blanked character becomes one MASK character, so offsets into the text stay valid."""

from __future__ import annotations

import re

MASK = "■"  # a symbol to the analyzer, so it never joins the words beside it
MAX_QUOTE = 20

_FENCE = re.compile(r"^[ \t]*(?:(?:[-*+]|\d+[.)])[ \t]+)?(`{3,})([^`]*)$")
_QUOTE_LINE = re.compile(r"^[ \t]*>")
_INLINE_CODE = re.compile(r"(?<!`)(`+)(?!`).+?(?<!`)\1(?!`)")
_URL = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://[^\s<>\"'`、。,「」『』()【】]+")


def _blank(m: re.Match[str]) -> str:
    return MASK * len(m[0])


def _mask_quotes(line: str) -> str:
    out = list(line)
    opened: list[int] = []
    for i, c in enumerate(line):
        if c == "「":
            opened.append(i)
        elif c == "」" and opened:
            start = opened.pop()
            if i - start - 1 <= MAX_QUOTE:
                out[start : i + 1] = MASK * (i + 1 - start)
    return "".join(out)


def mask(text: str) -> str:
    out = []
    fence = ""  # the backticks that opened the current code block
    for line in text.split("\n"):
        body = line.rstrip("\r")
        if fence:
            out.append(MASK * len(line))
            closing = body.strip()
            if len(closing) >= len(fence) and not closing.strip("`"):
                fence = ""
        elif _QUOTE_LINE.match(line):
            out.append(MASK * len(line))
        elif m := _FENCE.match(body):
            fence = m[1]
            out.append(MASK * len(line))
        else:
            out.append(_mask_quotes(_URL.sub(_blank, _INLINE_CODE.sub(_blank, line))))
    return "\n".join(out)
