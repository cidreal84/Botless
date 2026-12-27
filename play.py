"""Play against the engine in a window. Run: python play.py"""
import os
import shutil
import sys
import threading
import tkinter as tk
from tkinter import ttk

import chess
import chess.engine

import gui
from engine import NAME, game_over, load_lessons, save_lesson

ENGINE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "engine.py")
PYPY = shutil.which("pypy3")
BOT_PYTHON = PYPY or sys.executable
BOT_LABEL = f"{NAME} (PyPy)" if PYPY else NAME


def _close_engine_async(engine):
    if engine is None:
        return

    def _stop():
        try:
            engine.close()
        except Exception:
            pass

    threading.Thread(target=_stop, daemon=True).start()


class App:
    def __init__(self, root):
        self.root = root
        self.bot_python = BOT_PYTHON
        self.bot_label = BOT_LABEL
        root.title(self.bot_label)
        gui.style(root)
        main = ttk.Frame(root, padding=16)
        main.pack()
        self.view = gui.Board(main, 72, self.click)
        self.view.grid(row=0, column=0, rowspan=2)
        self.side = gui.Sidebar(main)
        self.side.grid(row=0, column=1, sticky="ns", padx=(16, 0))
        bar = ttk.Frame(main)
        bar.grid(row=1, column=1, sticky="ew", padx=(16, 0), pady=(12, 0))
        for i, (label, command) in enumerate((
                ("Play White", lambda: self.new(chess.WHITE)),
                ("Play Black", lambda: self.new(chess.BLACK)),
                ("Undo", self.undo), ("Flip board", self.flip),
                ("Teach bot", self.teach),
                ("Play Stockfish", self.open_stockfish),
                ("Botless opening", self.new_wild))):
            ttk.Button(bar, text=label, command=command).grid(
                row=i // 2, column=i % 2, sticky="ew", padx=2, pady=2)
        ttk.Label(bar, text="Bot seconds per move").grid(row=4, column=0, pady=(8, 0))
        self.seconds = tk.DoubleVar(value=3.0)
        ttk.Spinbox(bar, from_=0.5, to=60, increment=0.5, width=5,
                    textvariable=self.seconds).grid(row=4, column=1, pady=(8, 0))
        ttk.Label(bar, text="Stockfish Elo").grid(row=5, column=0, pady=(4, 0))
        self.stockfish_elo = tk.IntVar(value=1400)
        ttk.Spinbox(bar, from_=1320, to=3190, increment=50, width=5,
                    textvariable=self.stockfish_elo).grid(row=5, column=1, pady=(4, 0))
        self.game_id = 0
        self.engine = None
        self.engine_lock = threading.Lock()
        self.thinking = False
        self.force_wild = False
        self.watch_win = None
        self.watch_app = None
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.new(chess.WHITE)

    def _drop_engine(self):
        old = self.engine
        self.engine = None
        self.engine_lock = threading.Lock()
        _close_engine_async(old)

    def new_wild(self):
        """Start a game where Botless plays one of its own wild openings."""
        self.new(self.human, force_wild=True)

    def new(self, color, force_wild=False):
        self.game_id += 1
        self.force_wild = force_wild
        if self.thinking:
            self._drop_engine()
        elif self.engine is not None and self.engine_lock.acquire(blocking=False):
            try:
                self.engine.ping()
            except Exception:
                old = self.engine
                self.engine = None
                _close_engine_async(old)
            finally:
                self.engine_lock.release()
        self.board = chess.Board()
        self.human = color
        self.view.flipped = color == chess.BLACK
        self.selected = None
        self.thinking = False
        self.teaching = False
        self.side.title.config(text=f"You vs {self.bot_label}")
        self.draw()
        self.maybe_think()

    def flip(self):
        self.view.flipped = not self.view.flipped
        self.draw()

    def open_stockfish(self):
        """Open (or focus) the live KillerBot vs Stockfish watch window."""
        if self.watch_win is not None and self.watch_win.winfo_exists():
            self.watch_win.lift()
            self.watch_win.focus_force()
            return
        from tkinter import filedialog
        import watch
        fish = watch.DEFAULT_STOCKFISH
        if not os.path.exists(fish):
            fish = shutil.which("stockfish") or "/usr/games/stockfish"
        if not os.path.exists(fish):
            fish = filedialog.askopenfilename(title="Select your Stockfish executable")
            if not fish:
                return
        elo = gui.number(self.stockfish_elo, 1400, 1320, 3190)
        win = tk.Toplevel(self.root)
        app = watch.Watch(win, fish, start_elo=elo, auto_start=True)
        self.watch_win = win
        self.watch_app = app

        def on_watch_close():
            app.close()
            self.watch_win = None
            self.watch_app = None

        win.protocol("WM_DELETE_WINDOW", on_watch_close)

    def close(self):
        self.game_id += 1
        self._drop_engine()
        if self.watch_app is not None:
            try:
                self.watch_app.close()
            except Exception:
                pass
            self.watch_app = None
            self.watch_win = None
        self.root.destroy()

    def teach(self):
        """Take back the bot's last move so you can show it a better one."""
        if self.thinking or self.teaching:
            return
        if not self.board.move_stack or self.board.turn != self.human:
            self.draw("Press Teach bot right after the bot has moved.")
            return
        self.board.pop()
        self.teaching = True
        self.selected = None
        self.draw()

    def undo(self):
        if self.thinking:
            return
        self.teaching = False
        if not self.board.move_stack:
            return
        self.board.pop()
        while self.board.move_stack and self.board.turn != self.human:
            self.board.pop()
        self.selected = None
        self.draw()
        self.maybe_think()

    def draw(self, message=None):
        self.view.draw(self.board, self.selected)
        self.side.show_moves(self.board)
        outcome = game_over(self.board)
        if outcome:
            if outcome.winner is None:
                text = "Draw"
            else:
                text = "You win" if outcome.winner == self.human else f"{self.bot_label} wins"
            text += f" by {outcome.termination.name.replace('_', ' ').lower()}"
        elif self.teaching:
            text = f"Teaching: play the move {self.bot_label} should have made."
        elif self.thinking:
            text = f"{self.bot_label} is thinking..."
        else:
            text = "Your move" + (" (check)" if self.board.is_check() else "")
        self.side.status.config(text=message or text)

    def click(self, sq):
        if self.thinking or game_over(self.board):
            return
        if self.board.turn != self.human and not self.teaching:
            return
        moves = [m for m in self.board.legal_moves
                 if m.from_square == self.selected and m.to_square == sq]
        if not moves:
            piece = self.board.piece_at(sq)
            self.selected = sq if piece and piece.color == self.board.turn else None
            self.draw()
            return
        move = moves[0]
        if move.promotion:
            piece_type = self.ask_promotion()
            if not piece_type:
                return
            move = chess.Move(move.from_square, sq, piece_type)
        if move not in self.board.legal_moves:
            return
        message = None
        if self.teaching:
            try:
                save_lesson(self.board, move)
                message = f"Learned. {len(load_lessons())} lessons saved. Your move."
            except (OSError, ValueError) as e:
                self.draw(f"Could not save lesson: {e}")
                return
            self.teaching = False
        self.board.push(move)
        self.selected = None
        self.draw(message)
        self.maybe_think()

    def ask_promotion(self):
        win = tk.Toplevel(self.root, bg=gui.BG)
        win.title("Promote to")
        win.transient(self.root)
        choice = tk.IntVar(value=0)  # closing the window cancels the move
        for p in (chess.QUEEN, chess.ROOK, chess.BISHOP, chess.KNIGHT):
            ttk.Button(win, text=f"{gui.GLYPH[p]} {chess.piece_name(p)}",
                       command=lambda p=p: (choice.set(p), win.destroy())).pack(
                side="left", padx=4, pady=8)
        win.update_idletasks()
        win.grab_set()
        self.root.wait_window(win)
        return choice.get()

    def maybe_think(self):
        if self.board.turn == self.human or game_over(self.board):
            return
        seconds = gui.number(self.seconds, 3.0, 0.5, 60)
        self.thinking = True
        self.draw()
        game, result = self.game_id, {}
        board = self.board.copy()

        lock = self.engine_lock

        def work():
            try:
                with lock:
                    if game != self.game_id:
                        return
                    if self.engine is None:
                        self.engine = chess.engine.SimpleEngine.popen_uci(
                            [self.bot_python, ENGINE_PATH]
                        )
                    eng = self.engine
                    eng.configure({"ForceWild": self.force_wild})
                    result["move"] = eng.play(
                        board, chess.engine.Limit(time=seconds)
                    ).move
            except Exception as e:
                result["error"] = e

        def poll():
            if game != self.game_id:
                return
            if not result:
                self.root.after(50, poll)
                return
            self.thinking = False
            if "error" in result:
                if isinstance(result["error"], chess.engine.EngineTerminatedError):
                    self._drop_engine()
                self.draw(f"Engine error: {result['error']}")
                return
            if result.get("move") is None:
                self.draw("Engine returned no move.")
                return
            self.board.push(result["move"])
            self.draw()

        threading.Thread(target=work, daemon=True).start()
        self.root.after(50, poll)


if __name__ == "__main__":
    window = tk.Tk()
    App(window)
    window.mainloop()
