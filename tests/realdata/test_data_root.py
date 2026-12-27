import os
from pathlib import Path


def test_data_root_is_a_directory():
    assert Path(os.environ["CQGATE_DATA_ROOT"]).is_dir()
