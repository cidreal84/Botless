"""Run your Botless windows with the C++ engine:  python3 cpp.py watch.py

Taught moves and the opening book work as before; only the thinking is C++.
"""
import atexit
import os
import random
import runpy
import shutil
import subprocess
import sys
import threading

import chess
import chess.engine

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.join(HERE, "botless.cpp")
BINARY = os.path.join(HERE, "botless_cpp.exe" if os.name == "nt" else "botless_cpp")

_process = None
_lock = threading.Lock()


def build():
    if os.path.exists(BINARY) and os.path.getmtime(BINARY) >= os.path.getmtime(SOURCE):
        return
    compiler = shutil.which("c++") or shutil.which("g++") or shutil.which("clang++")
    if not compiler:
        sys.exit("No C++ compiler. On a Mac run: xcode-select --install")
    print("Building the C++ engine...")
    subprocess.run([compiler, "-O3", "-std=c++17", "-pthread", SOURCE, "-o", BINARY], check=True)


class CppEngine:
    """Same interface as engine.Engine, so watch.py, play.py, and engine.py uci() can use it."""

    def __init__(self, threads=None):
        self.stop = threading.Event()
        self.stop_conn = None
        self.deadline = None
        self.threads = 1
        self.force_wild = False
        self.use_wild = random.random() < (1.0 / 8.0)

    def _signal_workers_stop(self):
        pass

    def close_pool(self):
        close()

    def new_game(self):
        self.use_wild = random.random() < (1.0 / 8.0)

    def best_move(self, board, movetime=None, max_depth=64, info=False, use_book=True):
        global _process
        board = board.copy()
        legal = list(board.legal_moves)
        if not legal:
            return None
        if use_book:
            import engine
            try:
                taught = engine.load_lessons().get(board.epd())
                if taught:
                    taught_move = chess.Move.from_uci(taught)
                    if taught_move in legal:
                        if info:
                            print(f"info depth 0 score cp 0 nodes 1 time 0 pv {taught_move.uci()}", flush=True)
                        return taught_move
            except (OSError, ValueError):
                pass
            try:
                import book
                booked = book.choose_book_move(
                    board,
                    use_wild=self.force_wild or self.use_wild,
                    force_wild=self.force_wild,
                )
                if booked and booked in legal:
                    if info:
                        print(f"info depth 0 score cp 0 nodes 1 time 0 pv {booked.uci()}", flush=True)
                    return booked
            except Exception as e:
                print(f"info string Book problem: {e}", flush=True)
        if self.stop.is_set():
            return legal[0]
        with _lock:
            if _process is None:
                build()
                _process = chess.engine.SimpleEngine.popen_uci(BINARY)
            if movetime is not None:
                limit = chess.engine.Limit(time=movetime)
            else:
                limit = chess.engine.Limit(depth=max_depth)
            # game=self makes the engine clear its memory when a new game starts
            return _process.play(board, limit, game=self).move


def close():
    global _process
    with _lock:
        if _process:
            try:
                _process.close()
            except Exception:
                pass
            _process = None


def install():
    os.environ["BOTLESS_USE_CPP"] = "1"
    build()
    import engine
    engine.Engine = CppEngine
    atexit.register(close)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("Usage: python3 cpp.py watch.py   (or play.py)")
    script = os.path.join(HERE, sys.argv.pop(1))
    sys.path.insert(0, HERE)
    install()
    runpy.run_path(script, run_name="__main__")
