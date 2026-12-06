"""Every test run gets its own data folder, set before the engine is first imported.

Without this, importing djint.config would use (and, on first start, move) the real
~/Library/Application Support folders. Tests must never touch them."""
import os
import tempfile

os.environ["DJINT_HOME"] = tempfile.mkdtemp(prefix="arc-tests-")
