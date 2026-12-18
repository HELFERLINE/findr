import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOT = re.compile("\u00b7|\\\\u00b7|&middot;|\\\\b7\\b", re.IGNORECASE)
COMMENT = re.compile(r"/\*.*?\*/|^\s*(//|#).*?$", re.DOTALL | re.MULTILINE)


def test_no_center_dots_on_any_page():
    files = [p for d, ends in (("web/src", {".ts", ".tsx", ".css"}), ("server", {".py"})) for p in (ROOT / d).rglob("*") if p.suffix in ends]
    assert files
    found = []
    for p in files:
        text = COMMENT.sub(lambda m: "\n" * m[0].count("\n"), p.read_text())
        found += [f"{p.relative_to(ROOT)}:{n}: {line.strip()[:120]}" for n, line in enumerate(text.splitlines(), 1) if DOT.search(line) and "re.split" not in line]
    assert not found, "Center dots between facts. Use a comma, or <Parts of={[a, b]} /> from web/src/ui.tsx, which sets them apart by space:\n" + "\n".join(found)
