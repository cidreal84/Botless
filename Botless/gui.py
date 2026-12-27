"""Shared look, animated board widget, and sidebar for play.py and watch.py."""
import time
import tkinter as tk
from tkinter import ttk

import chess

# Modern dark-slate palette
BG = "#141920"
PANEL = "#1e2530"
BORDER = "#2e3947"
SURFACE_ALT = "#252e3b"
TEXT = "#f0f4f8"
MUTED = "#8d9bad"
ACCENT = "#e8ad4f"
ACCENT_HOVER = "#f2be6b"

# Board colors
LIGHT = "#ece8d9"
DARK = "#5d8579"
LAST_LIGHT = "#d8d178"
LAST_DARK = "#8fa05c"
PICK = "#e8ad4f"
CHECK = "#d9534f"
DOT_LIGHT = "#b9b4a0"
DOT_DARK = "#45645b"

GLYPH = {p: chr(0x265F - i) for i, p in enumerate(chess.PIECE_TYPES)}
FONT = ("Helvetica", 12)
ANIM_MS = 160
ANIM_FRAME_MS = 16


def style(root):
    root.configure(bg=BG)
    root.resizable(False, False)
    s = ttk.Style(root)
    s.theme_use("clam")  # the only built-in theme that takes custom colors everywhere
    s.configure(".", background=BG, foreground=TEXT, font=FONT)
    s.configure("TFrame", background=BG)
    s.configure("TLabel", background=BG, foreground=TEXT, font=("Helvetica", 11))
    s.configure(
        "TButton",
        background=PANEL,
        foreground=TEXT,
        bordercolor=BORDER,
        lightcolor=PANEL,
        darkcolor=PANEL,
        borderwidth=1,
        focusthickness=0,
        padding=(12, 7),
        font=("Helvetica", 11, "bold"),
    )
    s.map(
        "TButton",
        background=[("pressed", DARK), ("active", SURFACE_ALT)],
        bordercolor=[("active", ACCENT)],
        foreground=[("disabled", MUTED)],
    )
    s.configure(
        "TSpinbox",
        fieldbackground=PANEL,
        background=PANEL,
        foreground=TEXT,
        bordercolor=BORDER,
        arrowcolor=TEXT,
        padding=(6, 4),
    )
    s.map(
        "TSpinbox",
        fieldbackground=[("disabled", BG), ("readonly", PANEL)],
        foreground=[("disabled", MUTED)],
        bordercolor=[("focus", ACCENT)],
    )
    s.configure(
        "TCombobox",
        fieldbackground=PANEL,
        background=PANEL,
        foreground=TEXT,
        bordercolor=BORDER,
        arrowcolor=TEXT,
        padding=(6, 4),
    )
    s.map(
        "TCombobox",
        fieldbackground=[("readonly", PANEL), ("disabled", BG)],
        foreground=[("readonly", TEXT), ("disabled", MUTED)],
        bordercolor=[("focus", ACCENT)],
    )
    s.configure(
        "TCheckbutton",
        background=BG,
        foreground=TEXT,
        indicatorbackground=PANEL,
        indicatorcolor=ACCENT,
        font=("Helvetica", 11),
    )
    s.map(
        "TCheckbutton",
        background=[("active", BG)],
        indicatorbackground=[("selected", ACCENT), ("active", SURFACE_ALT)],
        indicatorcolor=[("selected", BG)],
    )


def number(var, default, low, high):
    """Read a spinbox safely, even if someone typed junk into it."""
    try:
        return min(high, max(low, var.get()))
    except (tk.TclError, ValueError):
        var.set(default)
        return default


class Board(tk.Canvas):
    def __init__(self, parent, size, on_square=None):
        super().__init__(
            parent,
            width=size * 8,
            height=size * 8,
            bg=BG,
            highlightthickness=2,
            highlightbackground=BORDER,
            bd=0,
        )
        self.size = size
        self.flipped = False
        self._anim_job = None
        self._last_root = None
        self._last_stack = ()
        self._last_flipped = False
        if on_square:
            self.bind("<Button-1>", lambda e: on_square(self.square_at(e.x, e.y)))

    def square_at(self, x, y):
        f = min(7, max(0, x // self.size))
        r = 7 - min(7, max(0, y // self.size))
        return chess.square(7 - f, 7 - r) if self.flipped else chess.square(f, r)

    def _sq_center(self, sq):
        f, r = chess.square_file(sq), chess.square_rank(sq)
        col, row = (7 - f, r) if self.flipped else (f, 7 - r)
        s = self.size
        return col * s + s / 2, row * s + s / 2

    def _cancel_anim(self):
        if self._anim_job is not None:
            try:
                self.after_cancel(self._anim_job)
            except tk.TclError:
                pass
            self._anim_job = None

    def _draw_piece_at(self, cx, cy, piece, tag=None):
        s = self.size
        glyph = GLYPH[piece.piece_type]
        font = ("Arial", -int(s * 0.8))
        kwargs = {"tags": (tag,)} if tag else {}
        # Soft drop shadow
        self.create_text(cx + 1, cy + 2, text=glyph, font=font, fill="#0e1318", **kwargs)
        # Subtle outline for crisp contrast on both light and dark squares
        outline = "#1b2229" if piece.color else "#d7dcd5"
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            self.create_text(cx + dx, cy + dy, text=glyph, font=font, fill=outline, **kwargs)
        fill = "#ffffff" if piece.color else "#1c232a"
        self.create_text(cx, cy, text=glyph, font=font, fill=fill, **kwargs)

    def _draw_static(self, board, selected=None, hidden_sqs=()):
        self.delete("all")
        s = self.size
        last = board.peek() if board.move_stack else None
        targets = {m.to_square for m in board.legal_moves if m.from_square == selected}
        checked = board.king(board.turn) if board.is_check() else None

        for sq in chess.SQUARES:
            f, r = chess.square_file(sq), chess.square_rank(sq)
            col, row = (7 - f, r) if self.flipped else (f, 7 - r)
            x, y = col * s, row * s
            light = (f + r) % 2
            fill = LIGHT if light else DARK
            if last and sq in (last.from_square, last.to_square):
                fill = LAST_LIGHT if light else LAST_DARK
            if sq == selected:
                fill = PICK
            if sq == checked:
                fill = CHECK
            self.create_rectangle(x, y, x + s, y + s, fill=fill, width=0)

            ink = DARK if light else LIGHT
            if col == 0:
                self.create_text(
                    x + 4, y + 3, text=str(r + 1), anchor="nw",
                    fill=ink, font=("Helvetica", 9, "bold"),
                )
            if row == 7:
                self.create_text(
                    x + s - 4, y + s - 2, text="abcdefgh"[f], anchor="se",
                    fill=ink, font=("Helvetica", 9, "bold"),
                )

            piece = board.piece_at(sq)
            cx, cy = x + s / 2, y + s / 2
            if piece and sq not in hidden_sqs:
                self._draw_piece_at(cx, cy, piece)

            if sq in targets:
                if piece:
                    rad = s * 0.44
                    ring = "#1f2630" if light else "#eef2f5"
                    self.create_oval(
                        cx - rad, cy - rad, cx + rad, cy + rad,
                        outline=ring, width=max(3, int(s * 0.06)), fill="",
                    )
                else:
                    rad = s * 0.14
                    dot = DOT_LIGHT if light else DOT_DARK
                    self.create_oval(
                        cx - rad, cy - rad, cx + rad, cy + rad,
                        outline="", width=0, fill=dot,
                    )

    def draw(self, board, selected=None):
        self._cancel_anim()
        root_fen = board.root().fen()
        stack = tuple(board.move_stack)
        animate = (
            selected is None
            and self.flipped == self._last_flipped
            and root_fen == self._last_root
            and len(stack) == len(self._last_stack) + 1
            and stack[:-1] == self._last_stack
        )
        self._last_root = root_fen
        self._last_stack = stack
        self._last_flipped = self.flipped

        if not animate:
            self._draw_static(board, selected=selected)
            return

        last = stack[-1]
        moved_piece = board.piece_at(last.to_square)
        if moved_piece is None:
            self._draw_static(board, selected=selected)
            return

        # Build list of pieces to slide: (piece, from_sq, to_sq)
        glides = [(moved_piece, last.from_square, last.to_square)]
        hidden = {last.to_square}

        # Animate rook alongside king on castling
        if (
            moved_piece.piece_type == chess.KING
            and abs(last.to_square - last.from_square) == 2
        ):
            rank = chess.square_rank(last.to_square)
            if last.to_square > last.from_square:
                r_from, r_to = chess.square(7, rank), chess.square(5, rank)
            else:
                r_from, r_to = chess.square(0, rank), chess.square(3, rank)
            rook = board.piece_at(r_to)
            if rook:
                glides.append((rook, r_from, r_to))
                hidden.add(r_to)

        self._draw_static(board, selected=None, hidden_sqs=hidden)
        board_snap = board.copy(stack=True)
        start = time.monotonic()

        def step():
            t = min(1.0, (time.monotonic() - start) * 1000.0 / ANIM_MS)
            ease = 1.0 - (1.0 - t) ** 3  # smooth ease-out cubic
            self.delete("anim_piece")
            for piece, f_sq, t_sq in glides:
                x0, y0 = self._sq_center(f_sq)
                x1, y1 = self._sq_center(t_sq)
                cx = x0 + (x1 - x0) * ease
                cy = y0 + (y1 - y0) * ease
                self._draw_piece_at(cx, cy, piece, tag="anim_piece")
            if t < 1.0:
                self._anim_job = self.after(ANIM_FRAME_MS, step)
            else:
                self._anim_job = None
                self._draw_static(board_snap, selected=None)

        step()


class Sidebar(tk.Frame):
    """Title, status line, detected openings card, and zebra-striped move list."""

    def __init__(self, parent):
        super().__init__(parent, bg=BG)
        self.title = tk.Label(
            self, bg=BG, fg=TEXT, font=("Georgia", 18, "bold"),
            anchor="w", justify="left",
        )
        self.title.pack(fill="x", pady=(0, 4))

        self.status_box = tk.Frame(
            self, bg=PANEL, highlightthickness=1, highlightbackground=BORDER,
            padx=10, pady=6,
        )
        self.status_box.pack(fill="x", pady=(2, 8))
        self.status = tk.Label(
            self.status_box, bg=PANEL, fg=ACCENT, font=("Helvetica", 11, "bold"),
            anchor="w", justify="left", wraplength=235, height=2,
        )
        self.status.pack(fill="x")

        self.opening_box = tk.Frame(
            self, bg=PANEL, highlightthickness=1, highlightbackground=BORDER,
            padx=10, pady=8,
        )
        self.opening_box.pack(fill="x", pady=(0, 8))
        tk.Label(
            self.opening_box, bg=PANEL, fg=MUTED,
            font=("Helvetica", 8, "bold"), anchor="w", text="OPENINGS",
        ).pack(fill="x", pady=(0, 4))
        self.white_opening = tk.Label(
            self.opening_box, bg=PANEL, fg=TEXT,
            font=("Helvetica", 10), anchor="w", justify="left",
            wraplength=230, text="White: —",
        )
        self.white_opening.pack(fill="x")
        self.black_opening = tk.Label(
            self.opening_box, bg=PANEL, fg=MUTED,
            font=("Helvetica", 10), anchor="w", justify="left",
            wraplength=230, text="Black: —",
        )
        self.black_opening.pack(fill="x", pady=(3, 0))

        self.moves_frame = tk.Frame(
            self, bg=PANEL, highlightthickness=1, highlightbackground=BORDER,
        )
        self.moves_frame.pack(fill="both", expand=True)
        self.moves = tk.Text(
            self.moves_frame, width=25, height=13, bg=PANEL, fg=TEXT,
            relief="flat", highlightthickness=0, padx=10, pady=8,
            font=("Courier", 12), state="disabled",
            selectbackground=SURFACE_ALT, cursor="arrow",
        )
        self.moves.tag_configure("alt", background=SURFACE_ALT)
        self.moves.tag_configure("num", foreground=MUTED)
        self.moves.tag_configure("empty", foreground=MUTED)
        self.moves.pack(fill="both", expand=True)
        self._last_moves_key = None

    def _format_opening(self, entry):
        if not entry:
            return "—"
        eco = f"[{entry['eco']}] " if entry.get("eco") else ""
        return f"{eco}{entry['name']}"

    def show_moves(self, board):
        moves_key = (board.root().fen(), tuple(board.move_stack))
        if moves_key == self._last_moves_key:
            return
        self._last_moves_key = moves_key
        try:
            import book
            info = book.identify_openings(board)
            self.white_opening.config(text=f"White: {self._format_opening(info['white'])}")
            self.black_opening.config(text=f"Black: {self._format_opening(info['black'])}")
        except Exception:
            self.white_opening.config(text="White: —")
            self.black_opening.config(text="Black: —")

        text = board.root().variation_san(board.move_stack) if board.move_stack else ""
        tokens, rows = text.split(), []
        for t in tokens:
            if t.endswith("."):
                rows.append([t, "", ""])
            elif rows:
                if not rows[-1][1]:
                    rows[-1][1] = t
                else:
                    rows[-1][2] = t

        self.moves.config(state="normal")
        self.moves.delete("1.0", "end")
        if not rows:
            self.moves.insert("end", "No moves yet", ("empty",))
        else:
            for idx, (num, white_m, black_m) in enumerate(rows):
                row_tags = ("alt",) if idx % 2 == 1 else ()
                self.moves.insert("end", f"{num:<5}", ("num",) + row_tags)
                self.moves.insert("end", f"{white_m:<9}{black_m:<9}\n", row_tags)
        self.moves.see("end")
        self.moves.config(state="disabled")
