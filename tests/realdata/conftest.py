"""The `realdata` tier is opt-in (design 8.1, 10.5): collected only when CQGATE_DATA_ROOT names a directory.

No plate data is bundled, read or referenced by Phase 0; the policy for shipping data (F1) is open.
"""

from __future__ import annotations

import os

import pytest


def pytest_collection_modifyitems(config, items):
    if os.environ.get("CQGATE_DATA_ROOT"):
        return
    skip = pytest.mark.skip(reason="realdata tier: set CQGATE_DATA_ROOT to opt in (never part of default CI)")
    for item in items:
        if "realdata" in item.nodeid.split("/"):
            item.add_marker(skip)
