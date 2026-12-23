"""Local scratch fixtures only. No checkout publication or host namespace operations."""

import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "scripts/phase-2b"))

from validate import read_file


class ReviewReaderTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(dir=HERE)
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        (self.root / "docs").mkdir()
        (self.root / "docs/file").write_text("fixture")

    def test_regular_file(self):
        self.assertEqual(read_file(self.root, "docs/file"), "fixture")

    def test_noncanonical_paths(self):
        for name in ("/docs/file", "../file", "docs/../docs/file", "docs//file",
                     "docs/./file", "docs/file\n", "docs\\file", "docs/%2e%2e/file"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                read_file(self.root, name)

    def test_link_in_directory_or_leaf(self):
        (self.root / "link").symlink_to("docs")
        (self.root / "leaf").symlink_to("docs/file")
        for name in ("link/file", "leaf"):
            with self.subTest(name=name), self.assertRaises(OSError):
                read_file(self.root, name)

    def test_link_outside_selected_root(self):
        (self.root / "other").write_text("sibling fixture")
        (self.root / "docs/outside").symlink_to("../other")
        with self.assertRaises(OSError):
            read_file(self.root / "docs", "outside")

    def test_hardlink(self):
        (self.root / "copy").hardlink_to(self.root / "docs/file")
        with self.assertRaises(ValueError):
            read_file(self.root, "copy")

    def test_fifo(self):
        os.mkfifo(self.root / "pipe")
        with self.assertRaises(ValueError):
            read_file(self.root, "pipe")

    def test_size_cap(self):
        with self.assertRaises(ValueError):
            read_file(self.root, "docs/file", size_limit=3)
