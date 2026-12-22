import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import cv2
import numpy as np


class PlayerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        folder = self.root / "My Videos"
        folder.mkdir()
        self.clip = folder / "test clip.AVI"
        writer = cv2.VideoWriter(str(self.clip), cv2.VideoWriter_fourcc(*"MJPG"), 25, (64, 48))
        self.assertTrue(writer.isOpened())
        writer.write(np.full((48, 64, 3), 255, np.uint8))
        writer.release()

    def play(self, *args, choices="", encoding="utf-8"):
        return subprocess.run(
            [sys.executable, str(Path(__file__).with_name("movie.py").absolute()),
             "--no-audio", "--width", "8", "--mode", "threshold", *args],
            cwd=self.root, input=choices, capture_output=True, text=True, encoding=encoding,
            env=dict(os.environ, PYTHONIOENCODING=encoding), timeout=15,
        )

    def test_browse(self):
        result = self.play(choices="0\n1\n..\n1\n1\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Choose a listed number", result.stdout)
        self.assertIn("\u28ff" * 8, result.stdout)

    def test_pasted_path(self):
        result = self.play("--charset", "dots", choices='"My Videos/test clip.AVI"\n')
        self.assertIn("........", result.stdout)

    def test_direct_ascii(self):
        result = self.play(str(self.clip), encoding="ascii")
        self.assertEqual(result.stdout.splitlines(), ["........"] * 3, result.stderr)

    def test_cancel(self):
        result = self.play("My Videos", choices="q\n")
        self.assertEqual(result.returncode, 0)
        self.assertIn("test clip.AVI", result.stdout)

    def test_missing(self):
        self.assertNotEqual(self.play("missing.mp4").returncode, 0)
