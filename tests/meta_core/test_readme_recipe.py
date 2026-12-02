"""The recipe in tests/contracts/README.md, run as written against a fake (T03)."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
README = ROOT / "tests" / "contracts" / "README.md"


def recipe() -> str:
    blocks = re.findall(r"\x60\x60\x60python\n(.*?)\x60\x60\x60", README.read_text(), re.DOTALL)
    assert blocks, "the README shows no recipe"
    return str(blocks[0])


def test_the_readme_leads_with_the_recipe() -> None:
    text = README.read_text()
    assert text.index("## The recipe") < text.index("## What a subject is")
    assert "Subject(impl=w.engine, clock=w.clock, arrange=w.engine_arrange)" in recipe()


def test_the_recipe_runs_against_the_fake(tmp_path: Path) -> None:
    module = tmp_path / "test_recipe.py"
    module.write_text(recipe())
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            str(module),
            "-q",
            "-p",
            "no:cacheprovider",
            "-p",
            "tests.fakes.plugin_core",
            "-o",
            "asyncio_mode=auto",
            "--rootdir",
            str(ROOT),
            "-k",
            "case_1 or case_6 or can_complete",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        env={"PYTHONPATH": f"{ROOT}:{ROOT / 'src'}", "PATH": "/usr/bin:/bin"},
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert re.search(r"\b[1-9]\d* passed\b", result.stdout)
