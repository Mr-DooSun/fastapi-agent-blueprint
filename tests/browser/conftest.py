"""The browser tests are skipped where Playwright is absent, except where they must run."""

import os

# The CI job made for them sets this. A skip there would leave it green with
# nothing checked, so a missing package stops the run instead. A missing browser
# needs nothing here: starting it fails.
if os.environ.get("BROWSER_TESTS_REQUIRED"):
    import nicegui  # noqa: F401
    import playwright  # noqa: F401
