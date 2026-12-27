"""Watch Botless play Stockfish in a window. Run: python watch.py"""
import os
import random
import shutil
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, ttk

import chess
import chess.engine

import gui
from engine import NAME, game_over

DEFAULT_STOCKFISH = os.environ.get("STOCKFISH_PATH") or shutil.which("stockfish") or ""
ENGINE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "engine.py")
USE_CPP = os.environ.get("BOTLESS_USE_CPP") == "1"
PYPY = None if USE_CPP else shutil.which("pypy3")
BOT_PYTHON = sys.executable if USE_CPP else (PYPY or sys.executable)
BOT_LABEL = f"{NAME} (C++)" if USE_CPP else (f"{NAME} (PyPy)" if PYPY else NAME)

TIME_CONTROLS = {
    "Fixed sec": None,
    "Bullet 1+0": (60.0, 0.0),
    "Blitz 3+2": (180.0, 2.0),
    "Blitz 5+0": (300.0, 0.0),
    "Rapid 10+0": (600.0, 0.0),
    "Rapid 15+10": (900.0, 10.0),
}

SIDE_MODES = ("Alternate", "Random", "White", "Black")


def format_clock(seconds):
    s = max(0.0, seconds)
    mins = int(s // 60)
    rem = s - mins * 60
    if s < 20:
        return f"{mins}:{rem:04.1f}"
    return f"{mins}:{int(rem):02d}"


def _close_engine_async(engine):
    if engine is None:
        return

    def _stop():
        try:
            engine.close()
        except Exception:
            pass

    threading.Thread(target=_stop, daemon=True).start()


class Watch:
    def __init__(self, root, stockfish, start_elo=1400, auto_start=False):
        self.root = root
        self.bot_python = BOT_PYTHON
        self.using_pypy = bool(PYPY)
        self.bot_label = BOT_LABEL
        root.title(f"{self.bot_label} vs Stockfish")
        gui.style(root)
        self.fish_path = stockfish
        self.fish = None
        self.fish_lock = threading.Lock()
        self.bot = None
        self.bot_lock = threading.Lock()
        self.force_wild = False
        self.move_job = None
        self.score = [0, 0, 0]  # bot wins, draws, bot losses
        self.game_no = 0
        self.turn_id = 0
        self.running = False
        self.thinking = False
        self.flagged_winner = None
        self.auto_next_job = None

        # Clock state (seconds)
        self._clock_lock = threading.Lock()
        self.clocks = {chess.WHITE: None, chess.BLACK: None}
        self.inc = 0.0
        self.turn_started = None
        self.clock_job = None

        main = ttk.Frame(root, padding=16)
        main.pack()

        board_col = ttk.Frame(main)
        board_col.grid(row=0, column=0)

        # Top clock (Black)
        self.top_clock_bar = tk.Frame(board_col, bg=gui.PANEL, padx=10, pady=5)
        self.top_clock_bar.pack(fill="x", pady=(0, 6))
        self.top_player_lbl = tk.Label(self.top_clock_bar, bg=gui.PANEL, fg=gui.TEXT,
                                       font=("Helvetica", 11, "bold"), anchor="w")
        self.top_player_lbl.pack(side="left")
        self.top_clock_lbl = tk.Label(self.top_clock_bar, bg=gui.PANEL, fg=gui.ACCENT,
                                      font=("Courier", 14, "bold"), anchor="e")
        self.top_clock_lbl.pack(side="right")

        self.view = gui.Board(board_col, 64)
        self.view.pack()

        # Bottom clock (White)
        self.bot_clock_bar = tk.Frame(board_col, bg=gui.PANEL, padx=10, pady=5)
        self.bot_clock_bar.pack(fill="x", pady=(6, 0))
        self.bot_player_lbl = tk.Label(self.bot_clock_bar, bg=gui.PANEL, fg=gui.TEXT,
                                       font=("Helvetica", 11, "bold"), anchor="w")
        self.bot_player_lbl.pack(side="left")
        self.bot_clock_lbl = tk.Label(self.bot_clock_bar, bg=gui.PANEL, fg=gui.ACCENT,
                                      font=("Courier", 14, "bold"), anchor="e")
        self.bot_clock_lbl.pack(side="right")

        # Sidebar + Score/Winner Banner
        side_col = ttk.Frame(main)
        side_col.grid(row=0, column=1, sticky="ns", padx=(16, 0))
        self.side = gui.Sidebar(side_col)
        self.side.pack(fill="both", expand=True)

        self.winner_banner = tk.Label(
            side_col, bg=gui.PANEL, fg=gui.TEXT,
            font=("Helvetica", 11, "bold"), anchor="center",
            justify="center", wraplength=245, pady=8, padx=8,
            text=f"Score: {self.bot_label} +0  =0  -0",
        )
        self.winner_banner.pack(fill="x", pady=(8, 0))

        # Controls Row 1
        ctrl = ttk.Frame(root, padding=(16, 0, 16, 6))
        ctrl.pack(fill="x")
        self.start_btn = ttk.Button(ctrl, text="Start", width=7, command=self.toggle)
        self.start_btn.pack(side="left")
        ttk.Button(ctrl, text="New game", command=self.new_game).pack(side="left", padx=6)
        ttk.Button(ctrl, text="Flip", width=5, command=self.flip).pack(side="left", padx=(0, 8))

        self.elo = tk.IntVar(value=int(start_elo))
        self.bot_time = tk.DoubleVar(value=1.0)
        self.pause = tk.DoubleVar(value=0.4)
        self.bot_time_spin = None
        for label, var, low, high, step in (("Stockfish Elo", self.elo, 1320, 3190, 50),
                                            ("Fixed sec", self.bot_time, 0.2, 30, 0.2),
                                            ("Pause", self.pause, 0, 5, 0.2)):
            ttk.Label(ctrl, text=label).pack(side="left", padx=(8, 3))
            sp = ttk.Spinbox(ctrl, from_=low, to=high, increment=step, width=5,
                             textvariable=var)
            sp.pack(side="left")
            if var is self.bot_time:
                self.bot_time_spin = sp
        ttk.Button(ctrl, text="Save PGN", command=self.save_pgn).pack(side="right")

        # Controls Row 2 (Sides & Time Controls)
        ctrl2 = ttk.Frame(root, padding=(16, 0, 16, 14))
        ctrl2.pack(fill="x")
        ttk.Label(ctrl2, text="Bot side").pack(side="left", padx=(0, 4))
        self.side_mode = tk.StringVar(value="Alternate")
        side_cb = ttk.Combobox(ctrl2, textvariable=self.side_mode, values=SIDE_MODES,
                               state="readonly", width=10)
        side_cb.pack(side="left", padx=(0, 14))

        ttk.Label(ctrl2, text="Time control").pack(side="left", padx=(0, 4))
        self.tc_var = tk.StringVar(value="Rapid 10+0")
        tc_cb = ttk.Combobox(ctrl2, textvariable=self.tc_var,
                             values=list(TIME_CONTROLS.keys()),
                             state="readonly", width=12)
        tc_cb.pack(side="left", padx=(0, 10))
        tc_cb.bind("<<ComboboxSelected>>", lambda _e: self.new_game())

        self.auto_next = tk.BooleanVar(value=False)
        ttk.Checkbutton(ctrl2, text="Auto next game", variable=self.auto_next).pack(side="left", padx=6)
        ttk.Button(ctrl2, text="Botless opening", command=self.new_wild_game).pack(side="right")

        self.new_game()
        if auto_start:
            self.root.after(150, self.toggle)

    # ---- helpers ----
    def _pick_bot_color(self):
        mode = self.side_mode.get()
        if mode == "White":
            return chess.WHITE
        if mode == "Black":
            return chess.BLACK
        if mode == "Random":
            return random.choice((chess.WHITE, chess.BLACK))
        # Alternate: White on odd games, Black on even games
        return (self.game_no % 2) == 1

    def _get_turn_started(self):
        with self._clock_lock:
            return self.turn_started

    def _set_turn_started(self, value):
        with self._clock_lock:
            self.turn_started = value

    def _drop_bot(self):
        old = self.bot
        self.bot = None
        self.bot_lock = threading.Lock()
        _close_engine_async(old)

    def _drop_fish(self):
        old = self.fish
        self.fish = None
        self.fish_lock = threading.Lock()
        _close_engine_async(old)

    def _current_remaining(self, color):
        rem = self.clocks[color]
        if rem is None:
            return None
        started = self._get_turn_started()
        if self.running and started is not None and self.board.turn == color:
            return max(0.0, rem - (time.monotonic() - started))
        return rem

    def _tick_clock(self):
        self.clock_job = None
        if not self.running or self.flagged_winner is not None or game_over(self.board):
            self._update_clocks()
            return
        if self.clocks[self.board.turn] is not None:
            rem = self._current_remaining(self.board.turn)
            if rem <= 0.0:
                self.clocks[self.board.turn] = 0.0
                self.flagged_winner = not self.board.turn
                self._set_turn_started(None)
                self.finish()
                return
        self._update_clocks()
        self.clock_job = self.root.after(100, self._tick_clock)

    def _update_clocks(self):
        fish = f"Stockfish {self.game_elo}"
        white_name, black_name = (self.bot_label, fish) if self.bot_color else (fish, self.bot_label)
        top_color = chess.WHITE if self.view.flipped else chess.BLACK
        bot_color = not top_color
        top_name = white_name if top_color == chess.WHITE else black_name
        bot_name = white_name if bot_color == chess.WHITE else black_name
        top_icon = "\u2654" if top_color == chess.WHITE else "\u265A"
        bot_icon = "\u2654" if bot_color == chess.WHITE else "\u265A"

        self.top_player_lbl.config(text=f"{top_icon} {top_name}")
        self.bot_player_lbl.config(text=f"{bot_icon} {bot_name}")

        for lbl, bar, color in (
            (self.top_clock_lbl, self.top_clock_bar, top_color),
            (self.bot_clock_lbl, self.bot_clock_bar, bot_color),
        ):
            rem = self._current_remaining(color)
            if rem is None:
                lbl.config(text="\u221e", fg=gui.MUTED)
            else:
                active = self.running and self.board.turn == color and self.flagged_winner is None
                fg = gui.CHECK if rem < 15 else (gui.ACCENT if active else gui.TEXT)
                lbl.config(text=format_clock(rem), fg=fg)
            bar.config(bg="#35464e" if (self.board.turn == color and not game_over(self.board) and self.flagged_winner is None) else gui.PANEL)

    def _move_time_budget(self, color):
        rem = self._current_remaining(color)
        if rem is None:
            return gui.number(self.bot_time, 1.0, 0.1, 30)
        # Think faster as clock drops (real time pressure)
        budget = rem / 25.0 + self.inc * 0.7
        cap = max(0.08, rem * 0.25)
        return max(0.08, min(budget, cap, 6.0))

    def flip(self):
        self.view.flipped = not self.view.flipped
        self.draw()

    # ---- game flow ----
    def new_wild_game(self):
        """Start a game forcing Botless to play one of its own wild openings."""
        self.new_game(force_wild=True)
        self.toggle()

    def new_game(self, force_wild=False):
        self.running = False
        self.force_wild = force_wild
        if self.clock_job:
            self.root.after_cancel(self.clock_job)
            self.clock_job = None
        if self.move_job:
            self.root.after_cancel(self.move_job)
            self.move_job = None
        if self.auto_next_job:
            self.root.after_cancel(self.auto_next_job)
            self.auto_next_job = None
        self.start_btn.config(text="Start")
        self.game_no += 1
        self.turn_id += 1
        was_thinking = self.thinking
        self.thinking = False
        self.flagged_winner = None
        self._set_turn_started(None)
        if was_thinking:
            self._drop_bot()
            self._drop_fish()
        elif self.bot is not None and self.bot_lock.acquire(blocking=False):
            try:
                self.bot.ping()
            except Exception:
                old = self.bot
                self.bot = None
                _close_engine_async(old)
            finally:
                self.bot_lock.release()

        # Start from the normal full starting position (back rank intact)
        self.board = chess.Board()
        self.game_elo = gui.number(self.elo, 1400, 1320, 3190)
        self.bot_color = self._pick_bot_color()
        # Keep the board oriented from Botless's perspective by default
        self.view.flipped = (self.bot_color == chess.BLACK)

        tc = TIME_CONTROLS.get(self.tc_var.get())
        if tc is None:
            self.clocks = {chess.WHITE: None, chess.BLACK: None}
            self.inc = 0.0
            if self.bot_time_spin is not None:
                self.bot_time_spin.config(state="normal")
        else:
            base, inc = tc
            self.clocks = {chess.WHITE: base, chess.BLACK: base}
            self.inc = inc
            if self.bot_time_spin is not None:
                self.bot_time_spin.config(state="disabled")

        self.draw()

    def toggle(self):
        if game_over(self.board) or self.flagged_winner is not None:
            return
        self.turn_id += 1
        self.running = not self.running
        self.start_btn.config(text="Pause" if self.running else "Start")
        if self.running:
            self._set_turn_started(time.monotonic())
            self._tick_clock()
            self.maybe_move()
        else:
            # charge the time already used; _current_remaining() ignores it once paused
            color = self.board.turn
            started = self._get_turn_started()
            if self.thinking and started is not None and self.clocks[color] is not None:
                used = time.monotonic() - started
                self.clocks[color] = max(0.0, self.clocks[color] - used)
            self._set_turn_started(None)
            if self.clock_job:
                self.root.after_cancel(self.clock_job)
                self.clock_job = None
            if self.move_job:
                self.root.after_cancel(self.move_job)
                self.move_job = None
            # close the in-flight engine subprocess so resuming never blocks on a discarded search
            if self.thinking:
                self.thinking = False
                if color == self.bot_color:
                    self._drop_bot()
                else:
                    self._drop_fish()
            self.draw()

    def maybe_move(self):
        if not self.running or self.thinking:
            return
        if game_over(self.board) or self.flagged_winner is not None:
            self.finish()
            return
        self.thinking = True
        game = self.game_no
        turn_id = self.turn_id
        mover_color = self.board.turn
        bot_turn = mover_color == self.bot_color
        secs = self._move_time_budget(mover_color)
        elo = self.game_elo
        board = self.board.copy()
        result = {}
        bot_lock = self.bot_lock
        fish_lock = self.fish_lock
        self.draw()

        def work():
            try:
                if bot_turn:
                    with bot_lock:
                        if turn_id != self.turn_id:
                            return
                        if self.bot is None:
                            self.bot = chess.engine.SimpleEngine.popen_uci([self.bot_python, ENGINE_PATH])
                        eng = self.bot
                        eng.configure({"ForceWild": self.force_wild})
                        if turn_id == self.turn_id:
                            self._set_turn_started(time.monotonic())
                        # game= tells the engine when a new game starts, so it re-rolls wild mode
                        result["move"] = eng.play(board, chess.engine.Limit(time=secs), game=game).move
                else:
                    with fish_lock:
                        if turn_id != self.turn_id:
                            return
                        if self.fish is None:
                            self.fish = chess.engine.SimpleEngine.popen_uci(self.fish_path)
                        eng = self.fish
                        eng.configure({"UCI_LimitStrength": True, "UCI_Elo": elo})
                        if turn_id == self.turn_id:
                            self._set_turn_started(time.monotonic())
                        result["move"] = eng.play(board, chess.engine.Limit(time=secs)).move
            except Exception as e:
                result["error"] = e

        threading.Thread(target=work, daemon=True).start()
        self.root.after(50, lambda: self.poll(result, game, turn_id, mover_color))

    def poll(self, result, game, turn_id, mover_color):
        if game != self.game_no or turn_id != self.turn_id or not self.running or self.flagged_winner is not None:
            return
        if not result:
            self.root.after(50, lambda: self.poll(result, game, turn_id, mover_color))
            return
        self.thinking = False
        if "error" in result:
            self.running = False
            self._set_turn_started(None)
            self.start_btn.config(text="Start")
            if isinstance(result["error"], chess.engine.EngineTerminatedError):
                if mover_color == self.bot_color:
                    self._drop_bot()
                else:
                    self._drop_fish()
            self.side.status.config(text=f"Error: {result['error']}")
            return
        if result.get("move") is None:
            self.running = False
            self._set_turn_started(None)
            self.start_btn.config(text="Start")
            self.side.status.config(text="Error: engine returned no move.")
            return

        # Deduct elapsed time and add increment
        started = self._get_turn_started()
        if self.clocks[mover_color] is not None and started is not None:
            elapsed = time.monotonic() - started
            rem = self.clocks[mover_color] - elapsed
            if rem <= 0.0:
                self.clocks[mover_color] = 0.0
                self.flagged_winner = not mover_color
                self._set_turn_started(None)
                self.finish()
                return
            self.clocks[mover_color] = rem + self.inc

        self.board.push(result["move"])
        self._set_turn_started(time.monotonic() if self.running else None)
        self.draw()
        if game_over(self.board):
            self.finish()
        else:
            delay = int(gui.number(self.pause, 0.4, 0, 5) * 1000)
            self.move_job = self.root.after(delay, self._scheduled_move, game)

    def _scheduled_move(self, game):
        self.move_job = None
        if game == self.game_no and self.running:
            self.maybe_move()

    def finish(self):
        self.running = False
        self.thinking = False
        self._set_turn_started(None)
        if self.clock_job:
            self.root.after_cancel(self.clock_job)
            self.clock_job = None
        self.start_btn.config(text="Start")

        fish = f"Stockfish {self.game_elo}"
        white_name, black_name = (self.bot_label, fish) if self.bot_color else (fish, self.bot_label)

        if self.flagged_winner is not None:
            winner = self.flagged_winner
            reason = "time out"
            res_str = "1-0" if winner == chess.WHITE else "0-1"
            outcome = None
        else:
            outcome = game_over(self.board)
            winner = outcome.winner
            reason = outcome.termination.name.replace("_", " ").lower()
            res_str = outcome.result()

        if winner is None:
            self.score[1] += 1
            headline = f"DRAW ({reason})"
            banner_bg = gui.PANEL
            banner_fg = gui.TEXT
        elif winner == self.bot_color:
            self.score[0] += 1
            headline = f"WINNER: {self.bot_label} ({reason})"
            banner_bg = "#2d5a45"
            banner_fg = "#ffffff"
        else:
            self.score[2] += 1
            headline = f"WINNER: {fish} ({reason})"
            banner_bg = "#6e3232"
            banner_fg = "#ffffff"

        # Auto-learning disabled during fair strength testing
        # if self.flagged_winner is None:
        #     try:
        #         import book
        #         book.learn_from_board(self.board, outcome, bot_color=None)
        #     except Exception:
        #         pass

        w, d, l = self.score
        self.winner_banner.config(
            text=f"{headline}\n{res_str}  |  {self.bot_label} +{w} ={d} -{l}",
            bg=banner_bg,
            fg=banner_fg,
        )
        self.draw()
        winner_label = "Draw" if winner is None else (white_name if winner == chess.WHITE else black_name)
        self.side.status.config(
            text=f"Game over: {winner_label} ({reason})\nPress New game for another."
        )

        if self.auto_next.get():
            game = self.game_no
            if self.auto_next_job:
                self.root.after_cancel(self.auto_next_job)
            self.auto_next_job = self.root.after(
                1800,
                lambda: self._maybe_auto_restart(game),
            )

    def _maybe_auto_restart(self, game):
        self.auto_next_job = None
        if game == self.game_no and self.auto_next.get():
            self._auto_restart()

    def _auto_restart(self):
        self.new_game()
        self.toggle()

    # ---- drawing ----
    def draw(self):
        self.view.draw(self.board)
        self.side.show_moves(self.board)
        self._update_clocks()
        fish = f"Stockfish {self.game_elo}"
        white, black = (self.bot_label, fish) if self.bot_color else (fish, self.bot_label)
        self.side.title.config(text=f"Game {self.game_no}\n\u2654 {white}\n\u265A {black}")
        if not game_over(self.board) and self.flagged_winner is None:
            who = white if self.board.turn else black
            self.side.status.config(text=f"{who} to move" if not self.thinking
                                    else f"{who} is thinking...")
            w, d, l = self.score
            self.winner_banner.config(
                text=f"Score: {self.bot_label} +{w}  ={d}  -{l}",
                bg=gui.PANEL,
                fg=gui.TEXT,
            )

    def save_pgn(self):
        import chess.pgn
        game = chess.pgn.Game.from_board(self.board)
        fish = f"Stockfish {self.game_elo}"
        game.headers["White"] = self.bot_label if self.bot_color else fish
        game.headers["Black"] = fish if self.bot_color else self.bot_label
        if self.flagged_winner is not None:
            game.headers["Result"] = "1-0" if self.flagged_winner == chess.WHITE else "0-1"
            game.headers["Termination"] = "Time forfeit"
        else:
            outcome = game_over(self.board)
            game.headers["Result"] = outcome.result() if outcome else "*"
        path = filedialog.asksaveasfilename(defaultextension=".pgn", initialfile="watch.pgn")
        if path:
            with open(path, "w", encoding="utf-8") as f:
                print(game, file=f)

    def close(self):
        self.running = False
        self.turn_id += 1
        self._set_turn_started(None)
        if self.clock_job:
            self.root.after_cancel(self.clock_job)
            self.clock_job = None
        if self.move_job:
            self.root.after_cancel(self.move_job)
            self.move_job = None
        if self.auto_next_job:
            self.root.after_cancel(self.auto_next_job)
            self.auto_next_job = None
        self._drop_bot()
        self._drop_fish()
        self.root.destroy()


if __name__ == "__main__":
    fish = DEFAULT_STOCKFISH if (DEFAULT_STOCKFISH and os.path.exists(DEFAULT_STOCKFISH)) else (shutil.which("stockfish") or "/usr/games/stockfish")
    if not os.path.exists(fish):
        if sys.stdin and sys.stdin.isatty():
            fish = input("Path to your Stockfish program: ").strip().strip('"')
        else:
            tmp = tk.Tk()
            tmp.withdraw()
            fish = filedialog.askopenfilename(title="Select your Stockfish executable")
            tmp.destroy()
            if not fish:
                sys.exit(1)
    window = tk.Tk()
    app = Watch(window, fish)
    window.protocol("WM_DELETE_WINDOW", app.close)
    window.mainloop()
