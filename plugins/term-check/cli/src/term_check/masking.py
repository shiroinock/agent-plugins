"""Blank out the parts of a text that are not looked at: code, URLs, quoted lines, short 「」 quotes.

Every blanked character becomes one MASK character, so offsets into the text stay valid."""

from __future__ import annotations

import re

# A private-use character: a symbol to the analyzer, so it never joins the words beside it, and one
# that ordinary text does not hold (■ is used as a heading mark).
MASK = "\ue000"
URL_MASK = "\ue001"  # the same for a URL: 直し after `a` belongs to it, after https://… it does not
MAX_QUOTE = 20

_FENCE = re.compile(r"^[ \t]*(?:(?:[-*+]|\d+[.)])[ \t]+)?(`{3,})([^`]*)$")
_QUOTE_LINE = re.compile(r"^[ \t]*>")
_INLINE_CODE = re.compile(r"(?<!`)(`+)(?!`).+?(?<!`)\1(?!`)", re.DOTALL)
# The host is ASCII; a path may hold Japanese words, but hiragana after it is the sentence going on
# (`http://localhost:3000で…`). The look-behind keeps a long run of letters from being scanned again
# from each of its letters.
_URL = re.compile(
    r"(?<![A-Za-z0-9+.-])[A-Za-z][A-Za-z0-9+.-]*://[A-Za-z0-9._~%:@?=&;!$*+,#\[\]-]+"
    r"(?:/[^\s<>\"'`|、。,「」『』()\uff08\uff09【】ぁ-ゖ]*)?"
)
# A line that begins a new block, so a code span of the paragraph above cannot reach into it.
_BLOCK = re.compile(r"^[ \t]*(?:$|[-*+][ \t]|\d+[.)][ \t]|#|\|)")


def _blank(m: re.Match[str]) -> str:
    return re.sub(r"[^\n]", MASK, m[0])


def _blank_url(m: re.Match[str]) -> str:
    return URL_MASK * len(m[0])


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


def _mask_paragraph(lines: list[str]) -> list[str]:
    """Mask the lines of one paragraph. A code span may run over a line break."""
    body = _INLINE_CODE.sub(_blank, "\n".join(lines))
    return [_mask_quotes(_URL.sub(_blank_url, line)) for line in body.split("\n")]


def mask(text: str) -> str:
    out: list[str] = []
    paragraph: list[str] = []

    def close() -> None:
        if paragraph:
            out.extend(_mask_paragraph(paragraph))
            paragraph.clear()

    fence = ""  # the backticks that opened the current code block
    for line in text.split("\n"):
        body = line.rstrip("\r")
        if fence:
            out.append(MASK * len(line))
            closing = body.strip()
            if len(closing) >= len(fence) and not closing.strip("`"):
                fence = ""
        elif _QUOTE_LINE.match(line):
            close()
            out.append(MASK * len(line))
        elif m := _FENCE.match(body):
            close()
            fence = m[1]
            out.append(MASK * len(line))
        else:
            if _BLOCK.match(body):
                close()
            paragraph.append(line)
    close()
    return "\n".join(out)
