"""M0 smoke test: proves the package imports and CI is wired. Delete once real tests exist."""

import poagent


def test_package_has_version() -> None:
    assert poagent.__version__ == "0.1.0"
