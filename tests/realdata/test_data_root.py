import os
from pathlib import Path


def test_data_root_is_a_directory():
    assert Path(os.environ["QPKG_DATA_ROOT"]).is_dir()
