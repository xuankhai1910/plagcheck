from importlib.metadata import version

import plagcheck


def test_version_matches_installed_metadata() -> None:
    assert plagcheck.__version__ == version("plagcheck")
