import pytest

from ._support import Results, run_package


@pytest.fixture
def core(tmp_path) -> Results:
    """`cqgate run` on syn-core. In Phase 0 this raises NotImplementedInPhase, which the stubs expect."""
    return run_package("syn-core", tmp_path)
