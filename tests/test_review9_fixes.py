"""Code review 9 of 2026-12-04, command-line findings 1 and 2."""

import os
import tomllib
import unicodedata
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
FOLDERS = ("src", "tests", "web")
BINARY = (".woff2",)


def hidden(char):
    """Controls, direction marks, other format characters, line and paragraph separators, spaces
    that are not the plain space, and code points with no meaning: none can be seen for what it is
    in an editor or a diff. Tab and the two line-ending characters are fine."""
    if char in "\t\r\n ":
        return False
    return unicodedata.category(char) in ("Cc", "Cf", "Zs", "Zl", "Zp", "Co", "Cn", "Cs")


def source_files():
    yield from (path for path in REPO.iterdir() if path.is_file())
    for folder in FOLDERS:
        for root, directories, names in os.walk(REPO / folder):
            directories[:] = [d for d in directories if d != "__pycache__" and not d.endswith(".egg-info")]
            yield from (Path(root) / name for name in names)


class NoHiddenCharacters(unittest.TestCase):
    def test_the_rule(self):
        for code in (0x202E, 0x2066, 0x200B, 0x200F, 0xFEFF, 0x00AD, 0x00A0, 0x2028, 0x2029, 0x0B, 0x1B, 0x85):
            self.assertTrue(hidden(chr(code)), hex(code))
        for char in "a \t\r\n\u00e9\u8a9e\u0661\u201c":
            self.assertFalse(hidden(char), ascii(char))

    def test_no_file_holds_one_as_it_stands(self):
        # Write the escape (such as backslash u202e) instead: the string is the same.
        read, found = 0, []
        for path in source_files():
            if path.suffix in BINARY:
                continue
            read += 1
            text = path.read_bytes().decode("utf-8")
            for number, line in enumerate(text.split("\n"), start=1):
                found += [f"{path.relative_to(REPO)}:{number} U+{ord(c):04X}" for c in line if hidden(c)]
        self.assertEqual(found, [])
        self.assertGreater(read, 40)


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
