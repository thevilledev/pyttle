"""Every relative link of the Markdown files leads to a file, and every `#anchor` to a heading of that file."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PAGES = sorted(path for path in ROOT.rglob("*.md")
               if not any(part == "build" or part.startswith(".") for part in path.relative_to(ROOT).parts))
FENCE = re.compile(r"^```.*?^```$", re.S | re.M)
LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
# A path of this repository in backticks: `tools/x.py`, `crates/pyttle/src`
PATH = re.compile(r"`((?:crates|docs|examples|tests|tools)/[\w./-]*\w/?)`")


def anchors(page):
    """GitHub's anchor of each heading."""
    text = FENCE.sub("", page.read_text())
    titles = re.findall(r"^#+ (.+)$", text, re.M)
    return {re.sub(r"[^\w\- ]", "", re.sub(r"[`*]", "", title)).strip().lower().replace(" ", "-") for title in titles}


@pytest.mark.parametrize("page", PAGES, ids=lambda page: str(page.relative_to(ROOT)))
def test_links_and_paths(page):
    text = FENCE.sub("", page.read_text())
    for link in LINK.findall(text):
        if re.match(r"[a-z]+:", link):
            continue
        name, _, anchor = link.partition("#")
        target = (page.parent / name).resolve() if name else page
        assert target.exists(), f"{link} does not exist"
        if anchor:
            assert anchor in anchors(target), f"no heading for {link}"
    for name in PATH.findall(text):
        assert (ROOT / name).exists(), f"`{name}` does not exist"
