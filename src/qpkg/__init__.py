"""qpkg - working name of a general-purpose, FAIR-oriented, MIQE-informed qPCR analysis package.

Phase 0 ships the skeleton, the committed JSON Schemas, the synthetic-fixture tooling and a red acceptance
suite. Everything else raises `NotImplementedInPhase` (see `qpkg._unimplemented`).
"""

from importlib import metadata as _metadata

from ._identity import PACKAGE_NAME

try:
    __version__ = _metadata.version(PACKAGE_NAME)
except _metadata.PackageNotFoundError:  # pragma: no cover - running from a source tree without install
    __version__ = "0+unknown"

__all__ = ["__version__"]
