"""Decide whether a listed word appears in a sentence *as a word*.

The analyzer (Sudachi, split mode C = longest units) cuts the sentence. A listed word is reported
only where it lines up with those cuts, and only when the parts of speech around it say that it is
neither a piece of a longer word nor an inflected verb. The rules below speak only of parts of
speech; no listed word is treated specially."""

from __future__ import annotations

import re
from bisect import bisect_left, bisect_right
from collections.abc import Iterator
from dataclasses import dataclass

from .masking import MASK
from .termlist import Entry

CONTEXT = 15
_CHUNK = 10_000  # Sudachi refuses inputs over 49,149 bytes

_INFLECTED = {"動詞", "形容詞", "助動詞"}
_HIRAGANA = re.compile(r"[ぁ-ゖー]+")
# A name just before a word makes the word its tail, like a noun does (Linux+版). To the analyzer the end
# of a name is often a symbol, so the characters before the word are looked at instead. A name ends with
#   - a letter, a digit or a code span:            `Linux` 版, **macOS** 版, C++ 版
#   - brackets attached to a word:                 macOS (arm64) 版, デスクトップ(Mac)版
#   - 『』 or "" around it, or a link:              『macOS 26』版, "Linux" 版, [Linux](https://…) 版
# Brackets that open a line or a clause are labels, not names: (1), [WIP], 【PR】. Nor is a link to a
# number, [#62](https://…), nor a bare URL.
_NAME = re.compile(
    rf"""(?:{MASK}|[A-Za-z0-9\u0370-\u03ff][+#]*
      |[\w{MASK}]\**[ ]?[(\uff08][^()\uff08\uff09]*[)\uff09]
      |『[^』]*』
      |\[(?:[^\]#]|\#(?!\d))*\]\([^()]*\)
    )\**[ ]?$""",
    re.VERBOSE,
)
_NAME_LENGTH = 300  # long enough for the URL of a link
_QUOTED = re.compile(r'"\**[ ]?$')
# What can follow a noun but never the conjunctive form (連用形) of a verb. The analyzer sometimes
# calls a noun such as 入れ直し a verb; one of these right after it proves the noun reading.
_AFTER_NOUN_ONLY = {("助詞", "が"), ("助詞", "を"), ("助詞", "の"), ("助詞", "へ"), ("助動詞", "だ"), ("助動詞", "です")}


@dataclass(frozen=True)
class Token:
    start: int
    end: int
    surface: str
    pos: tuple[str, ...]
    lemma: str

    @property
    def inflected(self) -> bool:
        return self.pos[0] in _INFLECTED or self.pos[1] in ("動詞的", "形容詞的")

    @property
    def conjunctive_verb(self) -> bool:
        return self.pos[0] == "動詞" and self.pos[5].startswith("連用形")


@dataclass(frozen=True)
class Finding:
    entry: Entry
    start: int
    end: int
    text: str


class Analyzer:
    def __init__(self) -> None:
        from sudachipy import Dictionary, SplitMode

        self._tokenizer = Dictionary(dict="core").create(mode=SplitMode.C)

    def tokens(self, line: str) -> list[Token]:
        out = []
        for at, chunk in chunks(line):
            for m in self._tokenizer.tokenize(chunk):
                pos = tuple(m.part_of_speech())
                if pos[0] != "空白" and m.end() > m.begin():
                    out.append(Token(at + m.begin(), at + m.end(), m.surface(), pos, m.dictionary_form()))
        return out


def chunks(line: str) -> Iterator[tuple[int, str]]:
    at = 0
    while len(line) - at > _CHUNK:
        cut = line.rfind("。", at, at + _CHUNK) + 1 or at + _CHUNK
        yield at, line[at:cut]
        at = cut
    yield at, line[at:]


class _Line:
    def __init__(self, text: str, tokens: list[Token]) -> None:
        self.text = text
        self.tokens = tokens
        self.starts = {t.start: i for i, t in enumerate(tokens)}
        self.ends = {t.end: i for i, t in enumerate(tokens)}

    def _joined(self, i: int) -> bool:
        """Whether tokens i and i+1 are written as one. The space people put between Latin letters
        and Japanese is typography, not a gap between words: `Linux 版` is read like `Linux版`."""
        a, b = self.tokens[i], self.tokens[i + 1]
        gap = self.text[a.end : b.start]
        return not gap or (gap == " " and _latin(a.surface[-1]) != _latin(b.surface[0]))

    def before(self, i: int) -> Token | None:
        return self.tokens[i - 1] if i > 0 and self._joined(i - 1) else None

    def after(self, i: int) -> Token | None:
        return self.tokens[i + 1] if i + 1 < len(self.tokens) and self._joined(i) else None

    def occurrences(self, word: str) -> Iterator[int]:
        at = self.text.find(word)
        while at >= 0:
            yield at
            at = self.text.find(word, at + 1)

    def extends_right(self, i: int) -> bool:
        """The noun at i goes on into a longer word (担当+者, リード+タイム). A number does not
        extend it: 直し 3 件 is 直し and a count."""
        n = self.after(i)
        return n is not None and (n.pos[0] in ("接尾辞", "形状詞") or (n.pos[0] == "名詞" and n.pos[1] != "数詞"))

    def extends_left(self, i: int) -> bool:
        """The noun at i is the tail of a longer word (タスク+リード, 第+2+版, 貼り+直し)."""
        start = self.tokens[i].start
        near = self.text[max(0, start - _NAME_LENGTH) : start]
        if _NAME.search(near):
            return True
        # The same mark opens and closes "Linux"; it closes when the line has an even number so far.
        if _QUOTED.search(near) and self.text.count('"', 0, start) % 2 == 0:
            return True
        p = self.before(i)
        return p is not None and (p.pos[0] in ("名詞", "接頭辞", "接尾辞", "形状詞") or p.conjunctive_verb)


def _latin(c: str) -> bool:
    return c.isalnum() and c < "\u2e80"  # Greek too (β 版); Japanese begins later


class _Word:
    """A listed word that is one word (直し, 置き場): report it only where it stands as a noun."""

    def __init__(self, term: str) -> None:
        self.term = term

    def spans(self, line: _Line) -> Iterator[tuple[int, int]]:
        for start in line.occurrences(self.term):
            end = start + len(self.term)
            if start not in line.starts or end not in line.ends:
                continue
            first, last = line.starts[start], line.ends[end]
            if not line.extends_left(first) and not line.extends_right(last) and self._noun(line, last):
                yield start, end

    @staticmethod
    def _noun(line: _Line, i: int) -> bool:
        token, following = line.tokens[i], line.after(i)
        if token.inflected:
            return token.conjunctive_verb and following is not None and (following.pos[0], following.lemma) in _AFTER_NOUN_ONLY
        # 担当+する, 担当+できる: the noun is the stem of a verb
        return not ("サ変可能" in token.pos and following is not None and following.pos[0] == "動詞")


class _Phrase:
    """A listed run of words (を流す, 検査が通, 守りのファイル), or a verb or adjective in its
    dictionary form. It has to start at a word; its last word may be inflected or cut at the stem."""

    def __init__(self, term: str, tokens: list[Token]) -> None:
        self.term = term
        self.last = tokens[-1]
        self.head = term[: self.last.start]
        self.by_lemma = self.last.inflected and self.last.surface == self.last.lemma

    def spans(self, line: _Line) -> Iterator[tuple[int, int]]:
        for start, first in line.starts.items():
            if line.tokens[first].pos[0] == "動詞" and (p := line.before(first)) and p.conjunctive_verb:
                continue  # the tail of a compound verb
            end = self._literal_end(line, start) or self._lemma_end(line, start)
            if end:
                yield start, end

    def _literal_end(self, line: _Line, start: int) -> int | None:
        end = start + len(self.term)
        if not line.text.startswith(self.term, start):
            return None
        if end in line.ends:
            i = line.ends[end]
            return None if line.tokens[i].pos[0] == "名詞" and line.extends_right(i) else end
        # ends inside a verb: fine when only its kana ending is left out (通|り)
        t = line.tokens[bisect_left(line.tokens, end, key=lambda t: t.start) - 1]
        # A particle is whole, so 守り+に is not the beginning of 守り+にくい. (塞が alone is read as 塞+が, but
        # in 塞がる it is the beginning of one verb.)
        cut = start == t.start or self.last.pos[0] != "助詞"
        if cut and start <= t.start < end < t.end and t.inflected:
            stem = line.text[t.start : end]
            if t.lemma.startswith(stem) and _HIRAGANA.fullmatch(t.lemma[len(stem) :]):
                return end
        return None

    def _lemma_end(self, line: _Line, start: int) -> int | None:
        at = start + len(self.head)
        if not self.by_lemma or not line.text.startswith(self.head, start) or at not in line.starts:
            return None
        t = line.tokens[line.starts[at]]
        return t.end if t.pos[0] == self.last.pos[0] and t.lemma == self.last.lemma else None


def _pattern(term: str, analyzer: Analyzer) -> _Word | _Phrase:
    tokens = analyzer.tokens(term)
    if not tokens:
        return _Word(term)
    last = tokens[-1]
    has_function_word = any(t.pos[0] in ("助詞", "助動詞") for t in tokens)
    if has_function_word or (last.inflected and last.surface == last.lemma):
        return _Phrase(term, tokens)
    return _Word(term)


class Matcher:
    def __init__(self, entries: list[Entry], analyzer: Analyzer) -> None:
        self._analyzer = analyzer
        self._entries = [(e, _pattern(e.term, analyzer), [(w, _pattern(w, analyzer)) for w in e.excepts]) for e in entries]

    def find(self, text: str, masked: str) -> list[Finding]:
        """Findings in reading order. `masked` is `text` after masking.mask()."""
        found = []
        at = 0
        for raw, body in zip(text.split("\n"), masked.split("\n"), strict=True):
            line = None
            for entry, pattern, excepts in self._entries:
                head = pattern.head if isinstance(pattern, _Phrase) else entry.term
                if head not in body:  # cheap test first: most lines hold none of the words
                    continue
                line = line or _Line(body, self._analyzer.tokens(body))
                spans = list(pattern.spans(line))
                allowed = _excepted(line, excepts) if spans else []
                for start, end in spans:
                    if not _within(allowed, start, end):
                        around = raw[max(0, start - CONTEXT) : end + CONTEXT].strip()
                        found.append(Finding(entry, at + start, at + end, around))
            at += len(raw) + 1
        return sorted(found, key=lambda f: (f.start, f.end))  # stable: ties keep the list's order


def _excepted(line: _Line, excepts: list[tuple[str, _Word | _Phrase]]) -> list[tuple[int, int]]:
    """Where the excepted words are, by start. Of those that begin together only the longest is kept,
    and one that ends inside an earlier one is dropped, so the ends are in order too."""
    spans = []
    for word, pattern in excepts:
        spans += [(s, s + len(word)) for s in line.occurrences(word)]
        if isinstance(pattern, _Phrase):
            spans += pattern.spans(line)
    out: list[tuple[int, int]] = []
    for start, end in sorted(spans, key=lambda s: (s[0], -s[1])):
        if not out or end > out[-1][1]:
            out.append((start, end))
    return out


def _within(spans: list[tuple[int, int]], start: int, end: int) -> bool:
    i = bisect_right(spans, start, key=lambda s: s[0]) - 1
    return i >= 0 and end <= spans[i][1]
