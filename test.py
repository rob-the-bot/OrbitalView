"""Unit tests for utils.py: every encoder keeps all frames and the full 0-255 range.

Each encoder in utils.ENCODERS gets its own test (test_h264_nvenc, ...), using
its parameters from utils.py. Encoders that don't work on this machine are
skipped. Run with:  python -m unittest test -v
"""

import os
import shutil
import tempfile
import unittest

import av
import numpy as np

import utils

WIDTH, HEIGHT = 320, 64
N_FRAMES = 10
MAX_ERR = 2  # allowed compression error per pixel on the ramp

# every value 0..255 (1 px each), then a solid 255 block
RAMP = np.arange(256, dtype=np.uint8)
IMG = np.full((HEIGHT, WIDTH), 255, dtype=np.uint8)
IMG[:, : RAMP.size] = RAMP


class TestEncoders(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out_dir = tempfile.mkdtemp()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.out_dir, ignore_errors=True)

    def encode_and_decode(self, codec):
        """Encode N_FRAMES of IMG with `codec` and return the decoded frames."""
        if not utils._works(codec, utils.ENCODERS[codec]["pix_fmt"]):
            self.skipTest(f"{codec} not available on this machine")
        fn = os.path.join(self.out_dir, f"test_{codec}.mp4")
        enc = utils.Encoder(fn, WIDTH, HEIGHT, rate=30, codec=codec)
        for _ in range(N_FRAMES):
            enc.encode(IMG)
        enc.close()
        with av.open(fn) as container:
            return list(container.decode(video=0))

    def check_encoder(self, codec):
        frames = self.encode_and_decode(codec)
        self.assertEqual(len(frames), N_FRAMES, "frames were dropped or added")

        for i, frame in enumerate(frames):
            with self.subTest(frame=i):
                self.assertEqual(frame.color_range, utils.FULL_RANGE, "not flagged full range")
                plane = frame.planes[0]
                y = np.frombuffer(plane, np.uint8).reshape(frame.height, plane.line_size)
                y = y[:, : frame.width].astype(int)
                self.assertEqual(y[:, 0].min(), 0, "black is not 0")
                self.assertEqual(np.median(y[:, RAMP.size :]), 255, "white is not 255")
                err = np.abs(y[:, : RAMP.size] - RAMP).max()
                self.assertLessEqual(err, MAX_ERR, "ramp values changed too much")

    def test_pick_encoder(self):
        self.assertIn(utils.pick_encoder(), utils.ENCODERS)


# one test method per encoder, so new entries in utils.ENCODERS are tested too
for _codec in utils.ENCODERS:
    setattr(
        TestEncoders,
        f"test_{_codec}",
        lambda self, codec=_codec: self.check_encoder(codec),
    )


if __name__ == "__main__":
    unittest.main(verbosity=2)
