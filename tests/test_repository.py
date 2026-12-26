"""Rules for the repository itself."""
import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class RepositoryTest(unittest.TestCase):
    def test_no_cyrillic(self):
        names = subprocess.run(
            ["git", "ls-files", "-co", "--exclude-standard", "-z"], cwd=ROOT, capture_output=True, check=True
        ).stdout.decode("utf-8").split("\0")
        found = []
        for name in filter(None, names):
            if re.search("[\u0400-\u052f]", name):
                found.append(name)
            try:
                text = (ROOT / name).read_text(encoding="utf-8")
            except (UnicodeDecodeError, FileNotFoundError):
                continue
            if re.search("[\u0400-\u052f]", text):
                found.append(name)
        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()
