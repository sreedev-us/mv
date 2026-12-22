# Terminal movie player

Play local videos as Unicode Braille or ASCII dots. Run `python movie.py` to
browse the current folder. Type a number and press Enter, paste a path,
type `..` to go up, or type `q` to quit. Press Ctrl+C to stop playback.

## Android with Termux

```sh
pkg update
pkg install git python x11-repo
pkg install opencv-python python-numpy mpv
termux-setup-storage
git clone https://github.com/sreedev-us/mv.git
cd mv
python movie.py ~/storage/shared
```

Grant the storage prompt to browse shared files. The X11 repository provides
OpenCV's Python bindings. Playback runs in the terminal without a display server.
Use the Termux packages above instead of installing desktop wheels with pip.

## Windows, Linux and macOS

With Git and Python 3 installed, run the following in a terminal.
Use `python3` if that is the name of your interpreter.

```sh
git clone https://github.com/sreedev-us/mv.git
cd mv
python -m pip install -r requirements.txt
python movie.py
```

Use a virtual environment if your system manages Python packages.
Audio uses mpv, then ffplay, then Windows PowerShell MediaPlayer if available.
Without a supported player, playback is silent.

## Examples

```sh
python movie.py "My Videos"
python movie.py "My Videos/clip.mp4" --mode dither
python movie.py --charset dots --width 60 --no-audio
python movie.py --help
```

Use an ANSI-capable terminal for in-place animation. Plain output prints frames
in sequence. If your font shows boxes, use `--charset dots`. Smaller widths
can improve performance on phones. Codec support depends on OpenCV.
No movies are bundled.

Run the tests with `python -m unittest -v`.
