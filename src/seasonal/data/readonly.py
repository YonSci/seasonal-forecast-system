"""Checks that the read-only data folders of other projects stay unchanged."""

from __future__ import annotations

import os
from pathlib import Path


def snapshot(folders: list[Path]) -> dict[str, tuple[int, int]]:
    """Size and modification time (ns) of every file under the folders."""
    state = {}
    for root in folders:
        for dirpath, _, names in os.walk(root):
            for name in names:
                path = os.path.join(dirpath, name)
                st = os.stat(path)
                state[path] = (st.st_size, st.st_mtime_ns)
    return state


def compare_snapshots(before: dict, after: dict) -> list[str]:
    """Every file added, removed or changed between two snapshots."""
    changes = [f"added: {p}" for p in sorted(after.keys() - before.keys())]
    changes += [f"removed: {p}" for p in sorted(before.keys() - after.keys())]
    changes += [
        f"changed: {p}"
        for p in sorted(before.keys() & after.keys())
        if before[p] != after[p]
    ]
    return changes
