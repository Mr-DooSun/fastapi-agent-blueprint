"""Keep unit tests from changing a server that has already booted (#518).

pytest imports every test module before it runs the first test, and several of
them import the server app. Its dependency wiring is process-wide, so a unit test
that wires or unwires a module would change it for every later e2e test.
"""

import sys
from collections.abc import Iterator

import pytest
from dependency_injector import wiring

_SERVER = "src._apps.server.app"


@pytest.fixture(autouse=True)
def _restore_dependency_wiring() -> Iterator[None]:
    if _SERVER not in sys.modules:
        # There is no wiring to protect yet. If the server boots inside this test, its
        # wiring has to stay, and what an earlier test wired must not replace it.
        yield
        return
    # The library has no public way to read what a function is wired to.
    functions = wiring._patched_registry._callables  # noqa: SLF001
    before = {
        patched: (dict(patched.injections), dict(patched.closing))
        for patched in functions.values()
    }
    yield
    for patched, (injections, closing) in before.items():
        patched.injections = injections
        patched.closing = closing
