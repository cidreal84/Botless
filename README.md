<p align="center">
  <img src="assets/banner.jpg" alt="Botless Chess Engine Banner" width="100%" />
</p>

<h1 align="center">Botless</h1>

<p align="center">
  A dual-engine chess bot written in <strong>Python</strong> and <strong>C++17</strong> with an animated dark-slate Tkinter GUI, a curated + game-learned opening book, signature wild openings, and move teaching.
</p>

<p align="center">
  <code>Python 3.9+</code> &middot; <code>C++17</code> &middot; <code>UCI</code> &middot; <code>Windows | macOS | Linux</code>
</p>

## Highlights

| Feature | Details |
| :--- | :--- |
| **Dual Engines** | Pure Python (`engine.py`, PyPy-ready) and fast C++17 (`botless.cpp`) over standard UCI |
| **Animated GUI** | Dark-slate `gui.py` board with smooth ease-out piece glides (including castling), legal-move dots, capture rings, and zebra-striped move list |
| **Opening Book** | 60+ curated lines (`openings_data.json`), signature wild lines (`wild_openings.json`), and W/D/L stats learned from PGNs (`opening_stats.json`) |
| **Teach Mode** | Take back the bot's last move and show it a better one — saved to `lessons.json` |
| **Stockfish Arena** | Live `watch.py` viewer with clocks, time controls, Elo selector, **Botless opening** button, and PGN export |

## Quick Start

Requires **Python 3.9+** (with Tkinter, included in the official Windows and macOS installers).

```bash
pip install chess
```

### Play Against Botless

- **Python engine** (no compiler needed):
  ```bash
  python3 play.py
  ```
- **C++ engine** (automatically builds `botless_cpp` / `botless_cpp.exe` if a C++ compiler is available):
  ```bash
  python3 cpp.py play.py
  ```

> **Windows users:** Use `python` instead of `python3`. Don't have a C++ compiler (MinGW-w64 / MSYS2)? Grab the prebuilt `botless_cpp.exe` from the **Actions** tab and drop it next to `cpp.py`.

### Watch Botless vs. Stockfish

```bash
python3 cpp.py watch.py
```

If Stockfish isn't on your `PATH`, `watch.py` will prompt you to pick the executable (or set the `STOCKFISH_PATH` environment variable).

### Windows Test Setup

1. Install Python 3.9+ with the **Add to PATH** and **tcl/tk** options enabled.
2. Open PowerShell and run `py -m pip install chess`.
3. Download or clone this repository.
4. Run `py play.py` to use the Python engine, or `py cpp.py play.py` to build and use the C++ engine.
5. If C++ builds are unavailable, download `botless_cpp.exe` from the repository's **Actions** artifacts and place it beside `cpp.py`.

### Run CLI Matches

```bash
python3 match.py --stockfish "PATH/TO/stockfish" --elo 1400 --games 20
```

## Opening Book Tools

```bash
python3 book.py validate         # Verify every opening line is legal
python3 book.py learn games.pgn  # Learn W/D/L stats from a PGN file
python3 book.py stats            # Show learned opening statistics
python3 book.py lookup e4 e5     # Inspect candidate moves & plans
python3 book.py list             # List all curated openings
```

## Screenshots

Drop screenshots of `play.py` or `watch.py` into `assets/` and link them here:

```markdown
![Botless GUI](assets/gameplay.png)
```

## Project Layout

```text
assets/
├── banner.jpg            # Repository banner
botless.cpp               # C++17 UCI chess engine
cpp.py                    # Builds & launches watch.py / play.py with C++ engine
engine.py                 # Python UCI engine (with multiprocessing root search)
gui.py                    # Modern dark-slate Tkinter board & animations
play.py                   # Play against Botless + teach mode
watch.py                  # Watch Botless vs. Stockfish with clocks
match.py                  # Headless CLI matches vs. Stockfish
book.py                   # Opening book, identification & PGN learning
openings_data.json        # Curated standard openings
wild_openings.json        # Botless signature openings
opening_stats.json        # Learned W/D/L opening statistics
lessons.json              # User-taught moves
LICENSE                   # MIT License
```
