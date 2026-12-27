"""Every identity constant of the package, in one place (design 3.6, 10.5).

The import name, the console script, the schema-id prefix and the entry-point group prefix all derive
from here. `scripts/rename_package.py` rewrites this file, `pyproject.toml` and the directory name;
nothing else may hard-code them. Ownership and repository metadata are deliberately placeholders: the
repository-home and licence question (F9) is open, and `T-META` only tests that the values agree.
"""

PACKAGE_NAME = "cqgate"
CLI_NAME = "cqgate"
SCHEMA_PREFIX = "cqgate"
ENTRYPOINT_GROUP_PREFIX = "cqgate"
ENV_PREFIX = "CQGATE"

# Placeholders until F9 (repository home and ownership lineage) is decided. Do not fill in.
REPOSITORY_URL = "TBD-F9"
LICENSE_ID = "TBD-F9"
