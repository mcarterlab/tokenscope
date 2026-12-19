"""The package imports, reports a version, and declares no runtime dependencies."""

import os
import re
import unittest

import tokenscope

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class PackageTest(unittest.TestCase):
    def read_pyproject(self):
        with open(os.path.join(ROOT, "pyproject.toml"), encoding="utf-8") as fh:
            return fh.read()

    def test_version_is_a_version(self):
        self.assertRegex(tokenscope.__version__, r"^\d+\.\d+\.\d+$")

    def test_pyproject_version_matches_package(self):
        text = self.read_pyproject()
        m = re.search(r'^version\s*=\s*"([^"]+)"', text, re.MULTILINE)
        self.assertIsNotNone(m, "pyproject has no version")
        self.assertEqual(m.group(1), tokenscope.__version__)

    def test_no_runtime_dependencies(self):
        text = self.read_pyproject()
        m = re.search(r"^dependencies\s*=\s*(\[[^\]]*\])", text, re.MULTILINE)
        self.assertIsNotNone(m, "pyproject declares no dependencies line at all")
        self.assertEqual(m.group(1).strip(), "[]",
                         "tokenscope ships with no runtime dependencies; "
                         "a new one needs a deliberate reason")


if __name__ == "__main__":
    unittest.main()
