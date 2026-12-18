"""Pick a video encoder and feed it full-range (0-255) grayscale frames.

Encoders are tried in order: h264_nvenc (NVIDIA), hevc_qsv (Intel iGPU), then
hevc (libx265 on the CPU). An encoder counts as available only if it opens and
encodes a test frame, since PyAV can list e.g. h264_nvenc without a GPU present.

Frames go in as gray8 and PyAV converts them to the pixel layout each
encoder accepts (tested with PyAV 19.1.0):

- h264_nvenc: yuv420p (nv12 also works)
- hevc_qsv:   nv12 only (rejects yuv420p)
- hevc (CPU): gray, i.e. 4:0:0 (yuv420p also works; rejects nv12)

The full-range flag on both the frame and the encoder keeps 0 at 0 and 255 at
255; without it gray8 is squeezed into limited range (16-235).

Output is fragmented MP4, so a crash mid-recording loses only the last
fragment (one GOP) instead of the whole file.
"""

import logging
from fractions import Fraction

import av

FULL_RANGE = 2  # AVCOL_RANGE_JPEG

ENCODERS = {
    "h264_nvenc": {
        "pix_fmt": "yuv420p",
        "options": {"qmin": "16", "qmax": "16"},
        "cctx": {},
    },
    "hevc_qsv": {
        "pix_fmt": "nv12",
        "options": {
            "preset": "veryslow",
            "scenario": "archive",
            "global_quality": "22",  # ICQ quality mode (like CRF)
        },
        "cctx": {"gop_size": 250, "max_b_frames": 3, "bit_rate": 0},
    },
    "hevc": {
        "pix_fmt": "gray",
        "options": {"preset": "medium", "crf": "20"},
        "cctx": {},
    },
}


def _works(name, cfg):
    """Return True if the encoder opens with `cfg` and encodes a frame here."""
    if name not in av.codecs_available:
        return False
    try:
        ctx = av.CodecContext.create(name, "w")
        ctx.width, ctx.height = 256, 256
        ctx.pix_fmt = cfg["pix_fmt"]
        ctx.time_base = Fraction(1, 30)
        ctx.options = dict(cfg["options"])  # same settings as the real Encoder
        for key, value in cfg["cctx"].items():
            setattr(ctx, key, value)
        ctx.open()
        frame = av.VideoFrame(256, 256, cfg["pix_fmt"])
        frame.pts = 0
        ctx.encode(frame)
        ctx.encode()  # flush
        return True
    except Exception as e:  # driver/hardware missing, unsupported format, ...
        logging.debug(f"{name} unavailable: {e}")
        return False


def pick_encoder():
    """Return the name of the first encoder that works here."""
    for name, cfg in ENCODERS.items():
        if _works(name, cfg):
            logging.info(f"Using encoder {name}")
            return name
    raise RuntimeError(f"None of {list(ENCODERS)} work with this PyAV build")


class Encoder:
    """Encode gray8 numpy frames to `fn`, keeping full range (0-255)."""

    def __init__(self, fn, width, height, rate, codec=None):
        self.codec = codec or pick_encoder()
        cfg = ENCODERS[self.codec]

        # Fragmented MP4: a new fragment starts at each keyframe, so if the
        # program crashes the file stays playable up to the last fragment.
        self.container = av.open(
            fn,
            mode="w",
            options={"movflags": "frag_keyframe+empty_moov+default_base_moof"},
        )
        self.stream = self.container.add_stream(
            self.codec, rate=rate, options=dict(cfg["options"])
        )
        cctx = self.stream.cctx
        cctx.width = width
        cctx.height = height
        cctx.pix_fmt = cfg["pix_fmt"]
        cctx.color_range = FULL_RANGE
        for key, value in cfg["cctx"].items():
            setattr(cctx, key, value)

    def encode(self, img):
        frame = av.VideoFrame.from_ndarray(img, format="gray8")
        frame.color_range = FULL_RANGE  # PyAV converts to cctx.pix_fmt
        for packet in self.stream.encode(frame):
            self.container.mux(packet)

    def close(self):
        for packet in self.stream.encode():  # flush
            self.container.mux(packet)
        self.container.close()
