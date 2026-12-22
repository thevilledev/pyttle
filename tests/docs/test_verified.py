"""docs/verified.md and the example isprime: the code that the page shows is the example's. With a prover ($RATTLE,
$RATTLE_STD, $RATTLE_PROOFS), the core is proved with the output that both pages show, and wrong versions are refused."""

import os
import re
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PAGE, README = ROOT / "docs" / "verified.md", ROOT / "examples" / "isprime" / "README.md"
# what the README quotes of the refusal of `divisor * divisor <= n`
GOAL = ("goal mul-allowed, line 15 : ((2 ^ 64) ≤ (loop-divisor.divisor * loop-divisor.divisor)) → "
        "(is_prime-panics_only_if this-call args.n)")
EXCERPT = re.compile(r"^( *)<!-- from: (\S+) -->\n\1```\w+\n(.*?)^\1```$", re.S | re.M)


def excerpts():
    return [(path, textwrap.dedent(text)) for _, path, text in EXCERPT.findall(PAGE.read_text())]


def test_the_page_shows_the_code_of_the_example():
    found = excerpts()
    assert len(found) == PAGE.read_text().count("<!-- from:") == 3
    for path, text in found:
        lines = [line.strip() for line in (ROOT / path).read_text().splitlines()]
        shown = [line.strip() for line in text.splitlines()]
        assert any(lines[start : start + len(shown)] == shown for start in range(len(lines))), f"{path} has no such lines:\n{text}"
    definition = "\n".join(line.strip() for line in found[1][1].splitlines()[1:])
    assert definition in README.read_text().replace("\n  ", "\n") and GOAL in README.read_text()


@pytest.fixture()
def prove(tmp_path):
    """Runs tools/prove.py on a copy of the example's core, after `edit`."""
    if not all(os.environ.get(name) for name in ("RATTLE", "RATTLE_STD", "RATTLE_PROOFS")):
        pytest.skip("no prover ($RATTLE, $RATTLE_STD, $RATTLE_PROOFS)")
    core = tmp_path / "examples" / "isprime" / "core"
    shutil.copytree(ROOT / "examples" / "isprime" / "core", core)
    (tmp_path / "rattle.toml").write_text('[crates.isprime_core]\npath = "examples/isprime/core"\nproved = true\n')

    def run(old="", new=""):
        source = (core / "src" / "lib.rt").read_text()
        assert old in source
        (core / "src" / "lib.rt").write_text(source.replace(old, new))
        env = {key: value for key, value in os.environ.items() if key != "RATTLE_OUT"}
        return subprocess.run([sys.executable, ROOT / "tools" / "prove.py", "isprime_core"], cwd=tmp_path, env=env,
                              capture_output=True, text=True, timeout=1800)

    return run


def test_the_core_is_proved(prove):
    result = prove()
    assert result.returncode == 0, result.stderr
    for page in PAGE, README:
        assert f"```text\n{result.stdout}```" in page.read_text(), f"{page.name} shows another output than\n{result.stdout}"


@pytest.mark.parametrize("old, new, message", [
    ("divisor <= n / divisor", "divisor * divisor <= n", GOAL),
    ("divisor <= n / divisor", "divisor < n / divisor", "expected type `known.loop-divisor.divisor ≤"),
    ("n < 2", "n < 1", "found 1 error"),
    ("divisor += 1", "divisor += 2", "known.divisor.result ≡ known.loop-divisor.divisor + 1"),
])
def test_a_wrong_core_is_refused(prove, old, new, message):
    result = prove(old, new)
    assert result.returncode == 1 and "`isprime_core` is NOT PROVED: the step `theorem` failed" in result.stderr
    assert message in result.stderr, result.stderr
    assert ": PROVED" not in result.stdout
