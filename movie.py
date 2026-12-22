import argparse
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import cv2
import numpy as np


# 8x8 Bayer ordered dithering matrix normalized to 0..255
_BAYER_8X8 = (
    np.array(
        [
            [0, 32, 8, 40, 2, 34, 10, 42],
            [48, 16, 56, 24, 50, 18, 58, 26],
            [12, 44, 4, 36, 14, 46, 6, 38],
            [60, 28, 52, 20, 62, 30, 54, 22],
            [3, 35, 11, 43, 1, 33, 9, 41],
            [51, 19, 59, 27, 49, 17, 57, 25],
            [15, 47, 7, 39, 13, 45, 5, 37],
            [63, 31, 55, 23, 61, 29, 53, 21],
        ],
        dtype=np.float32,
    )
    + 0.5
) * (255.0 / 64.0)

# Unicode Braille dot bitmasks for a 4-row x 2-col cell
_BRAILLE_WEIGHTS = np.array(
    [
        [0x01, 0x08],
        [0x02, 0x10],
        [0x04, 0x20],
        [0x40, 0x80],
    ],
    dtype=np.uint16,
)


def _start_audio(video_path):
    """Start background audio playback for the video. Returns a Popen handle or None."""
    abs_path = os.path.abspath(video_path)

    mpv = shutil.which("mpv")
    if mpv:
        return subprocess.Popen(
            [mpv, "--no-terminal", "--no-video", "--audio-display=no", "--", abs_path],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )

    ffplay = shutil.which("ffplay")
    if ffplay:
        return subprocess.Popen(
            [ffplay, "-nodisp", "-autoexit", "-loglevel", "quiet", abs_path],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    if os.name == "nt":
        # Use built-in Windows PresentationCore MediaPlayer so no extra packages are needed.
        ps_script = (
            "Add-Type -AssemblyName PresentationCore; "
            "$mp = New-Object System.Windows.Media.MediaPlayer; "
            "$mp.Open([Uri]::new($env:MOVIE_AUDIO_PATH)); "
            "$mp.Play(); "
            "Write-Output 'READY'; "
            "[Console]::Out.Flush(); "
            "while ($true) { Start-Sleep -Milliseconds 200 }"
        )
        proc = subprocess.Popen(
            ["powershell", "-NoProfile", "-Command", ps_script],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            env=dict(os.environ, MOVIE_AUDIO_PATH=abs_path),
        )
        # Wait briefly for MediaPlayer to initialize so audio & video start together
        if proc.stdout:
            proc.stdout.readline()
        return proc

    return None


def _stop_audio(proc):
    """Stop the background audio process if running."""
    if proc is None:
        return
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=1.5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def _to_binary_mask(gray, mode):
    """Convert a grayscale frame to a boolean mask using edges, dither, or threshold."""
    if mode == "edges":
        return cv2.Canny(gray, 80, 150) > 0
    if mode == "dither":
        h, w = gray.shape
        tiled = np.tile(_BAYER_8X8, ((h + 7) // 8, (w + 7) // 8))[:h, :w]
        return gray.astype(np.float32) > tiled
    return gray > 127


def _render_dots(mask):
    """Render a boolean mask using '.' and ' ' characters."""
    return "\n".join(
        "".join("." if pixel else " " for pixel in row)
        for row in mask
    )


def _render_braille(mask):
    """Render a boolean mask using 2x4 Unicode Braille characters."""
    h, w = mask.shape
    char_rows = h // 4
    char_cols = w // 2
    cropped = mask[: char_rows * 4, : char_cols * 2].astype(np.uint16)
    blocks = cropped.reshape(char_rows, 4, char_cols, 2).transpose(0, 2, 1, 3)
    codes = 0x2800 + (blocks * _BRAILLE_WEIGHTS).sum(axis=(2, 3))
    return "\n".join("".join(chr(c) for c in row) for row in codes)


def _compute_render_size(frame_w, frame_h, term_cols, term_rows, max_width=None, stretch=False):
    """Compute (char_cols, char_rows) that fit inside the terminal without wrapping or clipping."""
    avail_cols = max(1, term_cols - 1)
    avail_rows = max(1, term_rows - 1)
    if max_width is not None:
        avail_cols = min(avail_cols, max(1, max_width))

    if stretch:
        return avail_cols, avail_rows

    # Terminal characters are roughly twice as tall as they are wide
    char_cols = avail_cols
    char_rows = max(1, int((frame_h / frame_w) * char_cols * 0.5))
    if char_rows > avail_rows:
        char_rows = avail_rows
        char_cols = max(1, min(avail_cols, int((frame_w / frame_h) * char_rows * 2)))
    return char_cols, char_rows


def play_dot_movie(video_path, width=None, mode="edges", charset="braille", audio=True, stretch=False):
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        cap.release()
        raise ValueError(f"Could not open video: {video_path}")

    if os.name == "nt":
        os.system("")  # Enable virtual terminal processing on Windows.
    ansi = sys.stdout.isatty() and os.environ.get("TERM") != "dumb"
    if charset == "braille":
        try:
            "\u28ff".encode(sys.stdout.encoding or "ascii")
        except UnicodeEncodeError:
            charset = "dots"

    fps = cap.get(cv2.CAP_PROP_FPS) or 24
    if fps <= 0:
        fps = 24
    delay = 1.0 / fps

    audio_proc = None
    last_term_size = None

    try:
        if ansi:
            print("\033[?25l", end="", flush=True)
        frame_index = 0

        while cap.isOpened():
            ret, frame = cap.read()
            if not ret:
                if frame_index == 0:
                    raise ValueError(f"No readable video frames: {video_path}")
                break

            if frame_index == 0:
                if audio:
                    try:
                        audio_proc = _start_audio(video_path)
                    except OSError as exc:
                        print(f"Audio unavailable: {exc}", file=sys.stderr)
                playback_start = time.perf_counter()

            term_cols, term_rows = shutil.get_terminal_size((120, 40))
            if ansi and (term_cols, term_rows) != last_term_size:
                last_term_size = (term_cols, term_rows)
                print("\033[2J", end="", flush=True)

            h, w, _ = frame.shape
            char_cols, char_rows = _compute_render_size(
                w, h, term_cols, term_rows, max_width=width, stretch=stretch
            )

            if charset == "braille":
                pixel_w, pixel_h = char_cols * 2, char_rows * 4
            else:
                pixel_w, pixel_h = char_cols, char_rows

            interp = cv2.INTER_AREA if (pixel_w < w or pixel_h < h) else cv2.INTER_LINEAR
            gray = cv2.cvtColor(cv2.resize(frame, (pixel_w, pixel_h), interpolation=interp), cv2.COLOR_BGR2GRAY)
            mask = _to_binary_mask(gray, mode)
            output = _render_braille(mask) if charset == "braille" else _render_dots(mask)

            # Move cursor to top-left and print frame
            print(("\033[H" + output) if ansi else output, end="" if ansi else "\n", flush=True)

            # Keep video synced to wall-clock time so audio stays in sync
            frame_index += 1
            target_time = playback_start + frame_index * delay
            sleep_for = target_time - time.perf_counter()
            if sleep_for > 0:
                time.sleep(sleep_for)
    except KeyboardInterrupt:
        pass
    finally:
        cap.release()
        _stop_audio(audio_proc)
        # Show cursor again
        if ansi:
            print("\033[?25h")



VIDEO_EXTENSIONS = {".mp4", ".mkv", ".avi", ".mov", ".webm", ".m4v", ".mpeg",
                    ".mpg", ".3gp", ".flv", ".wmv", ".ts", ".m2ts", ".ogv"}


def select_video(folder):
    """Browse with ordinary line input, including on a phone keyboard."""
    folder = folder.absolute()
    while True:
        try:
            entries = sorted(
                (p for p in folder.iterdir() if p.name != "__pycache__" and not p.name.startswith(".")
                 and (p.is_dir() or (p.is_file() and p.suffix.lower() in VIDEO_EXTENSIONS))),
                key=lambda p: (p.is_dir(), p.name.casefold()),
            )
        except OSError as exc:
            print(f"Cannot list folder: {exc}")
            entries = []

        print(f"\nChoose a video in {folder}")
        for index, path in enumerate(entries, 1):
            print(f"{index:3}  {path.name}{'/' if path.is_dir() else ''}")
        if not entries:
            print("No videos or folders found.")
        choice = input("Number or path (.. up, q quit): ").strip()
        if choice.lower() == "q":
            return None
        if choice.isdecimal():
            if len(choice) > 9 or not 1 <= int(choice) <= len(entries):
                print("Choose a listed number.")
                continue
            selected = entries[int(choice) - 1]
        else:
            if len(choice) >= 2 and choice[0] == choice[-1] and choice[0] in ("'", '"'):
                choice = choice[1:-1]
            selected = folder / os.path.expanduser(choice)
        if selected.is_file():
            return selected
        if selected.is_dir():
            folder = Path(os.path.abspath(selected))
        else:
            print("File or folder not found.")


def main():
    parser = argparse.ArgumentParser(description="Play video as dots or Braille in your terminal.")
    parser.add_argument("video", nargs="?", help="Video to play or folder to browse (default: current folder)")
    parser.add_argument("--width", type=int, default=None, help="Optional max terminal width in characters (default: fit terminal)")
    parser.add_argument("--stretch", action="store_true", help="Stretch video to fill every terminal cell")
    parser.add_argument(
        "--mode",
        choices=["edges", "dither", "threshold"],
        default="edges",
        help="Rendering mode: edges (Canny), dither (Bayer), or threshold (default: edges)",
    )
    parser.add_argument(
        "--charset",
        choices=["braille", "dots"],
        default="braille",
        help="Character set: braille (2x4 high-res) or dots ('.' and ' ') (default: braille)",
    )
    parser.add_argument("--no-audio", action="store_true", help="Disable audio playback")
    args = parser.parse_args()

    try:
        video = Path(os.path.expanduser(args.video)) if args.video else Path.cwd()
        if video.is_dir():
            video = select_video(video)
            if video is None:
                return
        if not video.is_file():
            parser.error(f"Video file not found: {video}")
        play_dot_movie(
            str(video.absolute()), width=args.width, mode=args.mode,
            charset=args.charset, audio=not args.no_audio, stretch=args.stretch,
        )
    except (EOFError, KeyboardInterrupt):
        print()
    except (OSError, ValueError, cv2.error) as exc:
        parser.exit(1, f"Error: {exc}\n")


if __name__ == "__main__":
    main()

