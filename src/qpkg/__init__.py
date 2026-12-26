"""qpkg - working name of a general-purpose, FAIR-oriented, MIQE-informed qPCR analysis package.

What is built and what still raises `NotImplementedInPhase` (see `qpkg._unimplemented`) is listed in
`docs/package-overview.md`.
"""

from importlib import metadata as _metadata

from ._identity import PACKAGE_NAME

try:
    __version__ = _metadata.version(PACKAGE_NAME)
except _metadata.PackageNotFoundError:  # pragma: no cover - running from a source tree without install
    __version__ = "0+unknown"

__all__ = ["__version__"]
