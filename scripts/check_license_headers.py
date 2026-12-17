# SPDX-License-Identifier: Apache-2.0 AND LicenseRef-Soflution-1.1
# Modified by Soflution to recognize new and historical license headers.
"""Fail if a source file does not say its license.

Every Python, TypeScript, JavaScript, shell, Swift, Objective-C and Kotlin file PhoneSimulator writes starts with a
valid project SPDX comment in its first lines. Generated files that carry another license (the idb
protocol stubs) and built bundles are left out.

Run directly, or via `make lint`.
"""

from __future__ import annotations

import sys
from collections.abc import Iterable
from pathlib import Path

from _repo import REPO_ROOT, read_text, repo_files

HEADER = "SPDX-License-Identifier: Apache-2.0"
HEADERS = (HEADER, "SPDX-License-Identifier: LicenseRef-Soflution-1.1")
SUFFIXES = frozenset({".py", ".ts", ".js", ".mjs", ".sh", ".swift", ".h", ".m", ".kt", ".kts", ".rs", ".cjs"})
#: How far down the header may be: after a shebang, a coding line, a `/// <reference>` or a Swift tools version.
WITHIN_LINES = 5
EXCLUDED_PREFIXES = (
    "src/phonesimulator/connectors/idb/proto/",
    "src/phonesimulator/server/static/viewer/",
    "viewer/dist/",
)


def missing(root: Path, files: Iterable[str]) -> list[str]:
    """The source files whose first lines do not carry the header."""
    found: list[str] = []
    for rel in files:
        if Path(rel).suffix not in SUFFIXES or rel.startswith(EXCLUDED_PREFIXES):
            continue
        text = read_text(root / rel)
        if text is None or not any(
            any(tag in line for tag in HEADERS) for line in text.splitlines()[:WITHIN_LINES]
        ):
            found.append(rel)
    return found


def main(root: Path = REPO_ROOT) -> int:
    found = missing(root, repo_files(root))
    if not found:
        print("license headers ok")
        return 0
    print(f"source files without a project SPDX identifier in their first {WITHIN_LINES} lines:\n", file=sys.stderr)
    for rel in found:
        print(f"  {rel}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
