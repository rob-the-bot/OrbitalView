import csv
import logging
from datetime import datetime
import threading, queue
import multiprocessing
import socket
import time

import av
import numpy as np
import cv2
from simple_pyspin import Camera, CameraError

from utils import Encoder, pick_encoder


def save():  # saving to mp4
    while True:
        img = q.get()
        encoder.encode(img)  # encode the image
        q.task_done()


def view(displayq, exit_flag, start_flag):
    """Show the live view and read the keyboard (s = start, q = quit)."""
    while True:
        img = displayq.get()
        if img is None:  # quit requested by UDP, from the main process
            break
        cv2.imshow("Video", img)
        key = cv2.waitKey(1) & 0xFF
        if key == ord("s"):
            start_flag.put(True)
        elif key == ord("q"):
            exit_flag.put(True)
            break
    cv2.destroyAllWindows()


def read_udp(sock):
    """Return all bytes received on the non-blocking UDP socket since the last call."""
    data = b""
    while True:
        try:
            data += sock.recv(1024)
        except BlockingIOError:  # nothing (more) waiting
            return data
        except OSError:  # e.g. ConnectionResetError on Windows; ignore
            return data


class Dummy():
    def get_array(self):
        time.sleep(1/30)
        return np.random.randint(0, 255, (1080, 1920), dtype=np.uint8)

    init = start = stop = close = lambda self: None


if __name__ == "__main__":
    logging.basicConfig(level=logging.DEBUG, force=True)
    av.logging.restore_default_callback()  # print libav/encoder messages
    av.logging.set_libav_level(av.logging.VERBOSE)

    try:
        cam = Camera()  # Acquire Camera
    except CameraError as e:
        logging.error(f"{e} Use random frames.")
        cam = Dummy()

    # h264_nvenc -> hevc_qsv -> hevc (CPU), whichever works first.
    # Done now so the ~0.2-0.7 s check doesn't delay the start of recording.
    codec = pick_encoder()

    cam.init()  # Initialize camera
    cam.AcquisitionMode = "Continuous"
    cam.start()  # Start recording

    # try make the frame rate 500
    cam.AcquisitionFrameRateAuto = "Off"
    cam.AcquisitionFrameRateEnabled = True
    cam.AcquisitionFrameRate = 500

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 6611))
    sock.setblocking(0)  # non-blocking, important!!!

    q = queue.Queue()  # queue for ffmpeg
    time_list = []
    displayq = multiprocessing.Queue()
    exit_flag = multiprocessing.Queue()
    start_flag = multiprocessing.Queue()

    # Python's GIL is annoying/slow, use multiprocessing to display the live view.
    # That process also reads the keyboard (s for start recording and q for quit);
    # UDP triggers are read here, on every camera frame, so they aren't delayed
    # until the next live-view frame.
    multiprocessing.Process(
        target=view, args=(displayq, exit_flag, start_flag)
    ).start()

    n = 0
    thread_started_flag = False
    while True:
        img = cam.get_array()

        udp = read_udp(sock)  # start/quit signal from MATLAB or any other program
        if b"q" in udp:
            displayq.put(None)  # tell the live view to close
            break
        if not exit_flag.empty():  # q pressed in the live view
            break

        if thread_started_flag or b"s" in udp or not start_flag.empty():
            if not thread_started_flag:  # start saving to mp4
                logging.info("Recording started!")
                thread_started_flag = True  # start the thread only once

                height, width = img.shape
                # the filename is up to second precision
                fn_base = datetime.today().strftime("%Y-%m-%d-%H-%M-%S.%f")
                fn = f"{fn_base}.mp4"

                encoder = Encoder(fn, width, height, rate=25, codec=codec)  # rate = playback FPS

                # turn-on the thread which saves the output
                threading.Thread(target=save, daemon=True).start()

                # print(f"start: {time.time()}")
                # get a new image since the current one is out-of-date (due to time spent on spawning thread)
                img = cam.get_array()

            time_list.append(time.perf_counter())
            q.put(img)

        n = (n + 1) % 10  # display the live view at 500/10=50FPS to save CPU time
        if n == 0:
            displayq.put(img)

    logging.info("All task requests sent")
    q.join()  # block until all tasks are done
    logging.info("All work completed")

    if thread_started_flag:  # recording operation used, need to close the process
        try:
            with open(f"{fn_base}.csv", "w") as f:
                # using csv.writer method from CSV package
                write = csv.writer(f, delimiter="\n")
                write.writerow(time_list)
        except Exception as e:
            logging.error(f"Error when saving the timestamp file {fn_base}.csv!")
            logging.error(e)

        encoder.close()  # flush the stream and close the file

    cam.stop()  # Stop recording
    cam.close()  # You should explicitly clean up
    sock.close()  # close the UDP socket
