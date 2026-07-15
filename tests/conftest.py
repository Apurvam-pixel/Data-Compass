"""No pytest-specific fixtures required.

The test suite is written against the standard library's ``unittest``
module (using ``tempfile.TemporaryDirectory`` and ``unittest.mock``) so it
runs with zero third-party dependencies via:

    python -m unittest discover -s tests

If pytest is installed (see the ``dev`` extra in pyproject.toml), pytest
will also discover and run these same ``unittest.TestCase`` classes without
any changes, since pytest natively supports unittest-style tests. This file
is kept as a placeholder/explanation and intentionally defines no fixtures.
"""

from __future__ import annotations
