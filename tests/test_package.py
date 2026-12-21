"""Smoke test: the package installs and imports."""


def test_package_imports():
    import seasonal

    assert seasonal.__version__
