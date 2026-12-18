# OrbitalView

This program (`OrbitalView.py`) is used for recording at fast FPS with the FLIR grasshopper camera.
It's currently used mainly in two workflows.

First workflow: high-speed low-res (~320p) imaging (the default settings)

1. shows a live view @ 50FPS (since most monitors are still only 60Hz)
2. receives inputs from keyboard/UDP trigger to start/end recording
3. saves it @ 500FPS to an mp4 file with default playback @ 25FPS

Second workflow: high-res (1080p+) low-speed imaging

1. shows a live view @ 3FPS
2. receives inputs from keyboard/UDP trigger to start/end recording
3. saves it @ 30FPS to an mp4 file

For the second workflow, set `cam.AcquisitionFrameRate = 30` and `rate=30` in the `Encoder(...)` call in `OrbitalView.py`.
The live view shows every 10th frame, so its rate is always the camera frame rate / 10.

In both workflows the encoder is picked automatically (see [Encoding](#encoding)).

## Usage

1. Launch `OrbitalView.py`
2. You can see the live view from the small GUI
3. Press `s` to start recording, `q` to quit (closing the window from the GUI doesn't do anything, sorry). The detailed info about encoding (including which encoder was picked) is shown in the terminal.
4. This program also supports receiving UDP trigger from any other programs to start/end recording: send the single byte `s` or `q` to `127.0.0.1`, port 6611 (`sock.bind` in `OrbitalView.py`).
UDP triggers are checked on every camera frame, so they take effect within one frame.
Key presses are only read when the live view updates (every 10th frame), so they can take up to 10 frames longer.
Use UDP when the start time matters.

Each recording produces two files named after the start time:

- `<date-time>.mp4`: the video, one video frame per camera frame
- `<date-time>.csv`: the capture time (`time.perf_counter()`) of every frame, one per line

The playback frame rate of the mp4 is fixed (25FPS by default) and doesn't affect which frames are saved; use the `.csv` for the real timing.

If no camera is connected, the program falls back to random frames at ~30FPS, so the GUI, triggers and encoding can be tried without hardware.

## Encoding

Encoding lives in `utils.py`, and `OrbitalView.py` only uses `Encoder(...)`, `.encode(img)` and `.close()`.

### Encoder choice

At startup `utils.pick_encoder()` tries the encoders in `utils.ENCODERS` in order and uses the first one that works on this machine:

| Order | Encoder | Hardware | Codec | Pixel format |
|---|---|---|---|---|
| 1 | `h264_nvenc` | NVIDIA GPU | h264 | `yuv420p` |
| 2 | `hevc_qsv` | Intel iGPU (Quick Sync) | h265 | `nv12` |
| 3 | `hevc` (libx265) | CPU | h265 | `gray` |

An encoder only counts as working if it actually encodes a test frame:
PyAV can list `h264_nvenc` in `av.codecs_available` even on a machine with no NVIDIA GPU.
The check takes about 0.2s (up to ~0.7s if it falls through to `hevc_qsv`), which is why it runs at startup rather than when recording starts.

To change quality or speed settings, edit the encoder's entry in `utils.ENCODERS`:
`options` are passed to the encoder (e.g. `qmin`/`qmax`, `preset`, `crf`, `global_quality`),
and `cctx` sets codec-context attributes (e.g. `gop_size`, `max_b_frames`).
A new encoder (e.g. `h264_qsv`) can be added the same way, at the position it should be tried in.
To force one encoder, pass `codec="..."` to `Encoder(...)` instead of the picked one.

### Full range (0 stays 0, 255 stays 255)

The camera gives 8-bit grayscale (`gray8`) frames.
`Encoder` passes them to PyAV as `gray8` with the full-range flag set on both the frame and the encoder,
and PyAV converts them to the pixel format the encoder accepts.
Without the full-range flag, the values are squeezed into limited range (16-235).
The pixel format has to be one the encoder accepts: `hevc_qsv` only takes `nv12` (not `yuv420p`), and `hevc` doesn't take `nv12`.

Note that `gray` (4:0:0) h265 files from the CPU fallback play in ffmpeg, mpv and PyAV, but not in some players such as browsers or the built-in Windows player.
If that matters, change its `pix_fmt` to `yuv420p`, which also keeps the full range.

### Speed

At 500FPS, hardware encoding (`h264_nvenc` or `hevc_qsv`) offloads the work from the CPU.
For the CPU fallback, the default `preset` (`medium`) may not keep up with 500FPS; change it to `veryfast` or `ultrafast` in `utils.ENCODERS`.
Frames waiting to be encoded are kept in a queue, so a slow encoder delays the end of the recording rather than dropping frames (as long as memory lasts).

### Why PyAV

`pyav` is used for encoding the frames.
With it, no serialization (converting each frame to bytes) is needed to pass frame data from Python to a separate ffmpeg process,
however this limits the hardware-accelerated encoders to the ones the `pyav` build supports.
The version from `pypi` often supports more hardware-accelerated encoders than the one from `conda-forge`.
So far, {`h264_nvenc`, `h264_qsv`, `hevc_qsv`, AMD encoders} were tested to be working on Windows with the `pyav` from `pypi`.
If you'd like to use other types of hardware acceleration,
look at the [previous version of the code](https://github.com/rob-the-bot/OrbitalView/commit/366ff4804132375f8ad5d41ced7a28b9c82615c2) where `ffmpeg-python` was used.
With this, any codecs supported by your `ffmpeg` binary are also supported by this Python program.
This shouldn't be needed most of the time, since the CPU fallback works everywhere.

## Deployment

### Windows

1. Install [miniforge](https://github.com/conda-forge/miniforge/releases/latest/download/Miniforge3-Windows-x86_64.exe)
2. Create a conda environment, `conda create -n spinview`
3. Activate the environment, `conda activate spinview`
4. Use conda to install numpy, opencv (for the live view)
`conda install python=3.12 numpy opencv`
5. `pip install simple_pyspin "av>=19.1.0"`
6. Download the Python 3.12 Spinnaker SDK 4.4.0.246 for Windows (August 13, 2026) [here](https://flir.netx.net/file/asset/76883/original/attachment).
Unzip and install the wheel (whl) file&mdash;navigate to the directory, and do `pip install the_whl_file_that_got_unzipped.whl`
7. Make sure to have the latest NVIDIA (or Intel) GPU driver to enable GPU-accelerated encoding
8. Run the tests (see [Testing](#testing)) to see which encoders work on this machine

### Linux

Follow the same steps, then run the tests to see which encoders work.

### Mac

`h264_nvenc` and `hevc_qsv` aren't available on Mac, so the CPU fallback (`hevc`) is picked automatically.
CPU encoding with the default preset usually isn't fast enough for 500FPS,
so change its `preset` to `ultrafast` (and pick a sensible `crf`) in `utils.ENCODERS`.
Other hardware encoders (e.g. `hevc_videotoolbox`) could be added to `utils.ENCODERS` but are untested.

## Testing

`test.py` contains unit tests for `utils.py`. From the project folder, with the `spinview` environment active:

```
python -m unittest test -v
```

Each encoder in `utils.ENCODERS` gets its own test (`test_h264_nvenc`, `test_hevc_qsv`, `test_hevc`), using its settings from `utils.py`.
Each test encodes 10 small (320x64) frames holding every value from 0 to 255, decodes the file, and checks that:

- no frames were dropped or added
- every frame is flagged full range
- 0 is still 0 and 255 is still 255
- no pixel on the 0-255 ramp changed by more than 2

Encoders that don't work on the machine are reported as skipped, not failed.
`test_pick_encoder` checks that `pick_encoder()` returns one of the encoders.
New entries in `utils.ENCODERS` are tested automatically.
The test videos are written to a temporary folder that is deleted afterwards.

Example output on a PC with an NVIDIA GPU and an Intel iGPU:

```
test_h264_nvenc (test.TestEncoders.test_h264_nvenc) ... ok
test_hevc (test.TestEncoders.test_hevc) ... ok
test_hevc_qsv (test.TestEncoders.test_hevc_qsv) ... ok
test_pick_encoder (test.TestEncoders.test_pick_encoder) ... ok
----------------------------------------------------------------------
Ran 4 tests in 2.386s

OK
```

To try the whole program without a camera, run `OrbitalView.py` with no camera connected: it uses random frames.
After pressing `s` and `q`, the number of lines in the `.csv` should match the number of frames in the `.mp4`.

## Known issues

From SpinView (the proper GUI), we can see the recording rate fluctuates around 500FPS.
This is possibly due to hardware limitations in keeping a perfectly stable FPS.

Basic benchmark was run using OrbitalView and the timestamp output was analysed.
The first 20 frames were recorded at much lower FPS than 500.
For the subsequent frames, they have mean of 502 and standard deviation of 7.8 (tested on 2021-06-23).

Recording starts slightly after the start signal: the file is created after the signal arrives (`Encoder(...)`, up to ~30ms), and the frame already grabbed at that moment is replaced by the next one.
The encoder itself (e.g. `nvenc`) starts up in the saving thread when the first frame arrives (~0.1-0.4s); frames are queued meanwhile, so this delays encoding but doesn't lose frames.
In tests with random frames, a UDP `s` led to the first saved frame after 42-59ms with the built-in fallback (1920x1080 at ~30FPS) and after 2-4ms with a 320x240 stand-in at 500FPS (8 runs), and the video and `.csv` always had the same number of frames.
