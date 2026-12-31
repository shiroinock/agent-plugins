"""Read the Markdown list of words: `- 言葉、言葉 → 代わり(除く:語、語)`."""

from __future__ import annotations

import re
from dataclasses import dataclass

_ITEM = re.compile(r"^- (?P<terms>[^→]+)→(?P<instead>.+)$")
_EXCEPT = re.compile(r"[(\uff08]除く[:\uff1a](?P<words>[^()\uff08\uff09]*)[)\uff09]\s*$")
_MARK = re.compile(r"〔[^〕]*〕")  # 〔単独〕 and 〔名詞〕: an older notation, ignored


@dataclass(frozen=True)
class Entry:
    term: str
    instead: str
    excepts: tuple[str, ...] = ()


def _words(text: str) -> tuple[str, ...]:
    return tuple(w for w in (part.strip() for part in text.split("、")) if w)


def parse(text: str) -> list[Entry]:
    entries: dict[Entry, None] = {}  # a dict keeps the order and drops repeated entries
    for line in text.splitlines():
        m = _ITEM.match(line)
        if not m:
            continue
        instead, excepts = m["instead"], ()
        if e := _EXCEPT.search(instead):
            instead, excepts = instead[: e.start()], _words(e["words"])
        instead = instead.strip()
        if not instead:
            continue
        for term in _words(_MARK.sub("", m["terms"])):
            entries[Entry(term, instead, excepts)] = None
    return list(entries)
