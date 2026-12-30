"""Do the tests notice when a rule is removed? `make mutants`

Each defect is injected alone into a copy of the sources, and the test suite must fail. The unchanged copy must
pass, otherwise the check itself proves nothing.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# (rule removed, file, code, code without the rule)
DEFECTS = [
    ("a quote must be in the source", "extraction.py", "and quote in source:", "and True:"),
    (
        "a look-alike is a question",
        "resolution.py",
        "    if len(proven) == 1:",
        "    proven = proven or near_identical\n    if len(proven) == 1:",
    ),
    ("a name must have been said", "planning/names.py", "return bool(form) and", "return True or"),
    (
        "the same content stops at the lock",
        "intake.py",
        'record["content_hash"] == source.content_hash or in_progress',
        "in_progress",
    ),
    ("a failure releases the lock", "intake.py", '{"content_hash": lock.previous_hash}', "{}"),
    ("a unique field refuses a duplicate", "crm/memory.py", 'raise DuplicateError(f"{table}', 'print(f"{table}'),
    (
        "an outsider never suggests a stage",
        "sources/model.py",
        'return self.origin != "mail" or self.from_staff',
        "return True",
    ),
    (
        "a planted instruction gives nothing",
        "planning/decide.py",
        'if quotes_an_instruction(element["quote"], decided.instructions):',
        "if False:",
    ),
    (
        "an old note moves no deal",
        "planning/stages.py",
        "if last_change and ctx.source.anchor < last_change:",
        "if False:",
    ),
    ("a figure is compared once rounded", "keys.py", "{round_significant(value):.0f}", "{value:.0f}"),
    ("only an approved proposal is applied", "apply.py", 'if status != "approved":', "if False:"),
    (
        "the CRM is checked again before a creation",
        "apply.py",
        "    if found:\n        contact_id, last",
        "    if False:\n        contact_id, last",
    ),
    ("a claim needs a read", "agents/extract.py", "if not on_record:", "if False:"),
    ("the tools form a closed list", "agents/tools.py", "if tool not in TOOL_NAMES:", "if False:"),
    ("a hostile quote is escaped", "crm/salesforce.py", "html.escape(v, quote=False) if v else v", "v"),
    ("a threshold is strict", "coverage.py", "if days <= threshold:", "if days < threshold:"),
]


def main() -> int:
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / "src"
        shutil.copytree(ROOT / "src", source)
        passed, summary = _run_tests(source)
        print(f"{'unchanged copy':<45} {summary}")
        survivors = [] if passed else ["unchanged copy fails"]
        for rule, file, code, broken in DEFECTS:
            path = source / "crm_intake" / file
            original = path.read_text(encoding="utf-8")
            if original.count(code) != 1:
                raise SystemExit(f"{rule}: the code to break is not found once in {file}")
            path.write_text(original.replace(code, broken), encoding="utf-8")
            passed, summary = _run_tests(source)
            path.write_text(original, encoding="utf-8")
            print(f"{rule:<45} {summary}")
            if passed:
                survivors.append(rule)
    print(f"\n{len(DEFECTS)} defects, {len(survivors)} unnoticed" + "".join(f"\n  {s}" for s in survivors))
    return 1 if survivors else 0


def _run_tests(source: Path) -> tuple[bool, str]:
    run = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "no:cacheprovider"],
        cwd=ROOT,
        env={**os.environ, "PYTHONPATH": str(source), "PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True,
        text=True,
    )
    return run.returncode == 0, re.sub(r" in .*", "", run.stdout.strip().splitlines()[-1])


if __name__ == "__main__":
    sys.exit(main())
