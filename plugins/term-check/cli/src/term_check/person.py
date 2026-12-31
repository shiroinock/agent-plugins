"""List sentences that write about a thing as if it were a person (テストが間違いに気付きます).

Selectional restriction: a verb of feeling or will wants a person as its subject. The dependency
parser gives subject-predicate pairs; a pair is listed when the predicate is such a verb and the
subject is not known to be a person. Meant for keeping records, not for stopping anything."""

from __future__ import annotations

from .masking import MASK, URL_MASK
from .matcher import CONTEXT, chunks

MODEL = "ja_core_news_sm"

# Written by hand for this tool, in dictionary form. Words with an ordinary technical sense for
# machines (待つ, 期待する, 判断する, 分かる) are left out.
MENTAL_VERBS = frozenset(
    "気付く 気づく 嫌う 怒る 喜ぶ 悲しむ 悩む 困る 迷う 驚く 恐れる 怯える 怖れる 考える 思う 信じる 疑う "
    "望む 願う 諦める あきらめる 忘れる 好む 憎む 恨む 妬む 悔やむ 悔いる 焦る 慌てる 甘える 嘆く 感じる "
    "楽しむ 苦しむ 戸惑う とまどう ためらう 怠ける 張り切る 頑張る がんばる 誓う 企む 惜しむ 恥じる 拗ねる 飽きる 懲りる".split()
)
# Nouns that make a verb with する.
MENTAL_NOUNS = frozenset(
    "納得 理解 心配 安心 後悔 反省 遠慮 満足 感謝 油断 我慢 躊躇 決心 決意 感動 興奮 落胆 失望 同情 尊敬 嫉妬 混乱 緊張 希望 勘違い".split()
)
PERSON_NOUNS = frozenset(
    "人 人間 人々 方 皆 みんな 誰 自分 本人 他人 友人 家族 子供 子ども 大人 男性 女性 先生 学生 生徒 客 顧客 利用者 ユーザー ユーザ "
    "開発者 エンジニア プログラマー プログラマ デザイナー レビュアー レビューア マネージャー リーダー メンバー チーム 持ち主 オーナー "
    "作者 著者 筆者 読者 読み手 書き手 担当 担当者 管理者 社員 会社員 上司 部下 同僚 社長 医者 医師 作業者 参加者".split()
)
# Suffixes that make a word for people (担当+者, 田中+さん).
PERSON_SUFFIXES = frozenset("者 さん 様 さま 氏 君 くん ちゃん 員 家 師 士 手 人 たち 達 ら".split())
_VOICE = {"れる", "られる", "せる", "させる"}  # passive and causative: the subject is not the one who feels


def _predicate(token) -> str | None:
    """The mental predicate this token heads, in dictionary form, or None."""
    children = list(token.children)
    if any(c.tag_.startswith("助動詞") and c.lemma_ in _VOICE for c in children):
        return None
    if token.tag_.startswith("動詞"):
        return token.lemma_ if token.lemma_ in MENTAL_VERBS else None
    follow = {c.lemma_ for c in children if c.i > token.i}
    if token.tag_.startswith(("形状詞", "形容詞")) and "がる" in follow:  # 嫌+がる, 怖+がる: showing a feeling
        return token.lemma_.removesuffix("い") + "がる"
    if token.lemma_ in MENTAL_NOUNS and "する" in follow:
        return token.lemma_ + "する"
    return None


def _is_person(token) -> bool:
    return (
        token.tag_.startswith("代名詞")
        or "人名" in token.tag_
        or token.lemma_ in PERSON_NOUNS
        or (token.tag_.startswith("接尾辞") and token.lemma_ in PERSON_SUFFIXES)
    )


def _tokens(nlp, line: str):
    """The tokens of a line, with where their piece of it begins. Masked pieces are not parsed."""
    for begin, piece in chunks(line):
        if piece.strip(MASK + URL_MASK + " \t\r"):
            for token in nlp(piece):
                yield begin, token


def find(text: str, masked: str) -> list[dict]:
    try:
        import spacy

        nlp = spacy.load(MODEL, exclude=["ner"])
    except (ImportError, OSError) as e:
        raise RuntimeError(f"係り受けの解析器が無い。--person は term-check-person パッケージで動く ({e})") from e
    out = []
    at = 0
    for raw, body in zip(text.split("\n"), masked.split("\n"), strict=True):
        for begin, token in _tokens(nlp, body):
            if token.dep_ == "acl":  # テストが気付いた箇所: the clause only says which 箇所
                continue
            predicate = _predicate(token)
            if predicate is None:
                continue
            for subject in (c for c in token.children if c.dep_ == "nsubj"):
                if _is_person(subject) or subject.is_punct:
                    continue
                start, end = begin + subject.left_edge.idx, begin + token.idx + len(token)
                first = min([subject.i] + [c.i for c in subject.children if c.dep_ == "compound"])
                name = body[begin + subject.doc[first].idx : begin + subject.idx + len(subject)]
                out.append(
                    {
                        "subject": name,
                        "predicate": predicate,
                        "reason": f"主語「{name}」は人を表す語ではないが、述語「{predicate}」は人の心の動きや意思を表す",
                        "text": raw[max(0, start - CONTEXT) : end + CONTEXT].strip(),
                        "start": at + start,
                        "end": at + end,
                    }
                )
        at += len(raw) + 1
    return sorted(out, key=lambda f: (f["start"], f["end"]))
