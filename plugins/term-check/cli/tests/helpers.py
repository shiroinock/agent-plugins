import json
import subprocess
import sys
import tempfile
from pathlib import Path

TERMS = """# 使わない言葉

見出しと説明の行は読み飛ばす。

- 直し → 修正
- 担当 → タスクリード
- リード → タスクリード
- 版 → バージョン
- 口 → API・コマンド
- 枝 → ブランチ
- 置き場 → 保存先
- 許し → 許可
- 写し → コピー
- 穴 → 見落とし
"""


def run(args, text):
    data = text if isinstance(text, bytes) else text.encode()
    return subprocess.run([sys.executable, "-m", "term_check", *args], input=data, capture_output=True)


def check(text, terms=TERMS):
    """The findings and the exit code of `term-check --terms ... --json`."""
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "terms.md"
        path.write_text(terms, encoding="utf-8")
        p = run(["--terms", str(path), "--json"], text)
    if p.returncode not in (0, 1):
        raise AssertionError(p.stderr.decode())
    return json.loads(p.stdout)["findings"], p.returncode


def words(text, terms=TERMS):
    return [f["term"] for f in check(text, terms)[0]]
