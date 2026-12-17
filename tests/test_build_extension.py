import unittest
from unittest.mock import patch

from scripts.build_extension import download_wheel


class WheelTests(unittest.TestCase):
    @patch("scripts.build_extension.subprocess.run")
    def test_python_tags(self, run):
        for tag, expected in [
            ("py313", "313"),
            ("cp313", "313"),
            ("py3", "3.11"),
            ("py2.py3", "3.11"),
        ]:
            with (
                self.subTest(tag=tag),
                patch("os.path.isfile", side_effect=[False, True]),
            ):
                download_wheel(f"wheels/sample-1-{tag}-none-any.whl")
                args = run.call_args.args[0]
                self.assertEqual(args[args.index("--python-version") + 1], expected)
