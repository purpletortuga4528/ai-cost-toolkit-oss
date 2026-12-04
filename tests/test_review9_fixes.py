"""Code review 9 of 2026-12-04, command-line findings 1 and 2."""

import os
import shutil
import subprocess
import tempfile
import tomllib
import unicodedata
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
# The project's own files, by name and kind, so that what a user leaves in the checkout (a usage
# export, a coverage file) is not read.
ROOT_FILES = (".gitignore", "CHANGELOG.md", "CONTRIBUTING.md", "LICENSE", "LICENSE-CONTENT", "README.md",
              "SECURITY.md", "pyproject.toml")
FOLDERS = ("src", "tests", "web")
TEXT = (".css", ".csv", ".html", ".js", ".json", ".jsonl", ".md", ".py", ".toml", ".txt")
BINARY = (".woff2",)


def hidden(char):
    """Controls, direction marks, other format characters, line and paragraph separators, spaces
    that are not the plain space, and code points with no meaning: none can be seen for what it is
    in an editor or a diff. Tab and the two line-ending characters are fine."""
    if char in "\t\r\n ":
        return False
    return unicodedata.category(char) in ("Cc", "Cf", "Zs", "Zl", "Zp", "Co", "Cn", "Cs")


def source_files(repo):
    yield from (repo / name for name in ROOT_FILES)
    for folder in FOLDERS:
        for root, directories, names in os.walk(repo / folder):
            directories[:] = [d for d in directories if not d.endswith(".egg-info")]
            yield from (Path(root) / name for name in names if name.endswith(TEXT))


class NoHiddenCharacters(unittest.TestCase):
    def test_the_rule(self):
        for code in (0x202E, 0x2066, 0x200B, 0x200F, 0xFEFF, 0x00AD, 0x00A0, 0x2028, 0x2029, 0x0B, 0x1B, 0x85):
            self.assertTrue(hidden(chr(code)), hex(code))
        for char in "a \t\r\n\u00e9\u8a9e\u0661\u201c":
            self.assertFalse(hidden(char), ascii(char))

    def test_no_file_holds_one_as_it_stands(self):
        # Write the escape (such as backslash u202e) instead: the string is the same.
        read, found = 0, []
        for path in source_files(REPO):
            read += 1
            text = path.read_bytes().decode("utf-8")
            for number, line in enumerate(text.split("\n"), start=1):
                found += [f"{path.relative_to(REPO)}:{number} U+{ord(c):04X}" for c in line if hidden(c)]
        self.assertEqual(found, [])
        self.assertGreater(read, 40)
        # In a checkout, a tracked file of a new name or kind must be added to the lists above.
        if (REPO / ".git").exists() and shutil.which("git"):
            listed = subprocess.run(["git", "ls-files", "-z"], cwd=REPO, capture_output=True, check=True)
            tracked = {name for name in listed.stdout.decode("utf-8").split("\0") if name}
            covered = {path.relative_to(REPO).as_posix() for path in source_files(REPO)}
            self.assertEqual([n for n in sorted(tracked - covered) if not n.endswith(BINARY)], [])

    def test_files_a_user_leaves_in_the_checkout_are_not_read(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            own = [*ROOT_FILES, "src/a/b.py", "tests/fixtures/u.csv", "web/index.html"]
            others = ["usage.csv", ".coverage", "notes.md", "tests/.coverage", "web/photo.png",
                      "src/a/__pycache__/b.cpython-312.pyc", "src/x.egg-info/SOURCES.txt", ".venv/c.py"]
            for name in own + others:
                (repo / name).parent.mkdir(parents=True, exist_ok=True)
                (repo / name).write_bytes(b"\xef\xbb\xbf\xff")
            found = sorted(path.relative_to(repo).as_posix() for path in source_files(repo))
            self.assertEqual(found, sorted(own))


class PackageLicense(unittest.TestCase):
    def test_the_expression_names_the_code_and_the_data_licenses(self):
        # The package ships Python code (Apache-2.0) and the seed prices (CC BY 4.0).
        pyproject = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))
        project = pyproject["project"]
        self.assertEqual(project["license"], "Apache-2.0 AND CC-BY-4.0")
        self.assertEqual(project["license-files"], ["LICENSE", "LICENSE-CONTENT"])
        # String license expressions need setuptools 77 or later.
        self.assertEqual(pyproject["build-system"]["requires"], ["setuptools >= 77.0.3"])


if __name__ == "__main__":
    unittest.main()
