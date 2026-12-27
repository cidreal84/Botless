"""A small UCI chess engine. Requires: pip install chess"""
import json
import math
import multiprocessing
import os
import random
import sys
import threading
import time

import chess

NAME = "Botless"
MATE = 100000
INF = 10**9
DEFAULT_THREADS = max(1, min(6, (os.cpu_count() or 2) // 2))
EXACT, LOWER, UPPER = 0, 1, 2
VALUE = {chess.PAWN: 100, chess.KNIGHT: 320, chess.BISHOP: 330,
         chess.ROOK: 500, chess.QUEEN: 900, chess.KING: 0}


def table(text):
    """Tables are written with rank 8 on top; flip so index 0 is a1."""
    v = [int(x) for x in text.split()]
    return [v[i ^ 56] for i in range(64)]


PST = {
    chess.PAWN: table("""0 0 0 0 0 0 0 0  50 50 50 50 50 50 50 50  10 10 20 30 30 20 10 10
        5 5 10 25 25 10 5 5  0 0 0 20 20 0 0 0  5 -5 -10 0 0 -10 -5 5
        5 10 10 -20 -20 10 10 5  0 0 0 0 0 0 0 0"""),
    chess.KNIGHT: table("""-50 -40 -30 -30 -30 -30 -40 -50  -40 -20 0 0 0 0 -20 -40
        -30 0 10 15 15 10 0 -30  -30 5 15 20 20 15 5 -30  -30 0 15 20 20 15 0 -30
        -30 5 10 15 15 10 5 -30  -40 -20 0 5 5 0 -20 -40  -50 -40 -30 -30 -30 -30 -40 -50"""),
    chess.BISHOP: table("""-20 -10 -10 -10 -10 -10 -10 -20  -10 0 0 0 0 0 0 -10
        -10 0 5 10 10 5 0 -10  -10 5 5 10 10 5 5 -10  -10 0 10 10 10 10 0 -10
        -10 10 10 10 10 10 10 -10  -10 5 0 0 0 0 5 -10  -20 -10 -10 -10 -10 -10 -10 -20"""),
    chess.ROOK: table("""0 0 0 0 0 0 0 0  5 10 10 10 10 10 10 5  -5 0 0 0 0 0 0 -5
        -5 0 0 0 0 0 0 -5  -5 0 0 0 0 0 0 -5  -5 0 0 0 0 0 0 -5
        -5 0 0 0 0 0 0 -5  0 0 0 5 5 0 0 0"""),
    chess.QUEEN: table("""-20 -10 -10 -5 -5 -10 -10 -20  -10 0 0 0 0 0 0 -10
        -10 0 5 5 5 5 0 -10  -5 0 5 5 5 5 0 -5  0 0 5 5 5 5 0 -5
        -10 5 5 5 5 5 0 -10  -10 0 5 0 0 0 0 -10  -20 -10 -10 -5 -5 -10 -10 -20"""),
}
KING_MG = table("""-30 -40 -40 -50 -50 -40 -40 -30  -30 -40 -40 -50 -50 -40 -40 -30
    -30 -40 -40 -50 -50 -40 -40 -30  -30 -40 -40 -50 -50 -40 -40 -30
    -20 -30 -30 -40 -40 -30 -30 -20  -10 -20 -20 -20 -20 -20 -20 -10
    20 20 0 0 0 0 20 20  20 30 10 0 0 10 30 20""")
KING_EG = table("""-50 -40 -30 -20 -20 -30 -40 -50  -30 -20 -10 0 0 -10 -20 -30
    -30 -10 20 30 30 20 -10 -30  -30 -10 30 40 40 30 -10 -30  -30 -10 30 40 40 30 -10 -30
    -30 -10 20 30 30 20 -10 -30  -30 -30 0 0 0 0 -30 -30  -50 -30 -30 -30 -30 -30 -30 -50""")

PHASE = {chess.KNIGHT: 1, chess.BISHOP: 1, chess.ROOK: 2, chess.QUEEN: 4}
PASSED_BONUS = [0, 10, 15, 25, 45, 75, 120, 0]


def passed_mask(color, sq):
    f, r = chess.square_file(sq), chess.square_rank(sq)
    mask = 0
    for nf in range(max(0, f - 1), min(7, f + 1) + 1):
        for nr in (range(r + 1, 8) if color else range(0, r)):
            mask |= chess.BB_SQUARES[chess.square(nf, nr)]
    return mask


PASSED = [[passed_mask(c, s) for s in range(64)] for c in (False, True)]
def shield_mask(color, sq):
    f, r = chess.square_file(sq), chess.square_rank(sq)
    rel_r = r if color else 7 - r
    if rel_r not in (0, 1):
        return 0
    front_r = r + (1 if color else -1)
    mask = 0
    for nf in range(max(0, f - 1), min(7, f + 1) + 1):
        mask |= chess.BB_SQUARES[chess.square(nf, front_r)]
    return mask


KING_SHIELD = [[shield_mask(c, s) for s in range(64)] for c in (False, True)]


LESSONS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lessons.json")


def load_lessons():
    """Moves you have taught: {position: move}."""
    try:
        with open(LESSONS) as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def save_lesson(board, move):
    lessons = load_lessons()  # a damaged file raises here instead of being overwritten
    lessons[board.epd()] = move.uci()
    with open(LESSONS + ".tmp", "w") as f:
        json.dump(lessons, f, indent=1)
    os.replace(LESSONS + ".tmp", LESSONS)


def game_over(board):
    """Outcome if the game has really ended, else None.

    board.outcome(claim_draw=True) also ends the game when a draw merely COULD
    be claimed by some future move, so it is not used here.
    """
    outcome = board.outcome()
    if outcome:
        return outcome
    if board.is_repetition(3):
        return chess.Outcome(chess.Termination.THREEFOLD_REPETITION, None)
    if board.halfmove_clock >= 100:
        return chess.Outcome(chess.Termination.FIFTY_MOVES, None)
    return None


_EVAL_CACHE = {}


def evaluate(board, cache=None):
    """Cached score for the side to move."""
    if cache is None:
        cache = _EVAL_CACHE
    key = (board.pawns, board.knights, board.bishops, board.rooks, board.queens,
           board.kings, board.occupied_co[True], board.turn, board.castling_rights)
    value = cache.get(key)
    if value is None:
        if len(cache) > 300_000:
            cache.clear()
        value = cache[key] = _evaluate(board)
    return value


def _evaluate(board):
    """Score in centipawns from the side to move's point of view."""
    score = 0
    phase = 0
    pawns = [board.pawns & board.occupied_co[False], board.pawns & board.occupied_co[True]]
    for color in (True, False):
        sign = 1 if color else -1
        flip = 0 if color else 56
        own = board.occupied_co[color]
        for piece, bb in ((chess.PAWN, board.pawns), (chess.KNIGHT, board.knights),
                          (chess.BISHOP, board.bishops), (chess.ROOK, board.rooks),
                          (chess.QUEEN, board.queens)):
            for sq in chess.scan_forward(bb & own):
                score += sign * (VALUE[piece] + PST[piece][sq ^ flip])
                phase += PHASE.get(piece, 0)
                if piece == chess.PAWN:
                    if not PASSED[color][sq] & pawns[not color]:
                        score += sign * PASSED_BONUS[chess.square_rank(sq ^ flip)]
                    file_bb = chess.BB_FILES[sq & 7]
                    if chess.popcount(pawns[color] & file_bb) > 1:
                        score -= sign * 10
                elif piece == chess.ROOK:
                    if not pawns[color] & chess.BB_FILES[sq & 7]:
                        score += sign * 20
                if piece in (chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN):
                    score += sign * 2 * chess.popcount(board.attacks_mask(sq) & ~own)
        if chess.popcount(board.bishops & own) >= 2:
            score += sign * 30
    phase = min(phase, 24)
    for color in (True, False):
        ksq = board.king(color)
        sq = ksq ^ (0 if color else 56)
        king = (KING_MG[sq] * phase + KING_EG[sq] * (24 - phase)) // 24
        if phase > 0:
            kf = chess.square_file(ksq)
            kr = chess.square_rank(ksq) if color else 7 - chess.square_rank(ksq)
            castled = kr == 0 and (kf >= 6 or kf <= 2)
            safety = 0
            if castled or board.has_castling_rights(color):
                safety += 25
            if kr in (0, 1):
                safety += 10 * chess.popcount(pawns[color] & KING_SHIELD[color][ksq])
            king += (safety * phase) // 24
        score += king if color else -king
    return score if board.turn else -score


class Timeout(Exception):
    pass


def _mp_worker(cmd_conn, res_conn, stop_conn):
    """Persistent worker process for parallel root-move search."""
    eng = Engine(threads=1)
    eng.stop_conn = stop_conn
    while True:
        try:
            msg = cmd_conn.recv()
        except (EOFError, OSError):
            break
        kind = msg[0]
        if kind == "quit":
            break
        if kind == "new_game":
            eng.new_game()
            continue
        if kind == "search":
            while stop_conn.poll():
                stop_conn.recv()
            _, fen, moves_uci, depth, alpha, beta, deadline = msg
            eng.nodes = 0
            eng.deadline = deadline
            eng.stop.clear()
            board = chess.Board(fen)
            best_score = -INF
            best_uci = None
            timed_out = False
            local_alpha = alpha
            try:
                for uci in moves_uci:
                    m = chess.Move.from_uci(uci)
                    board.push(m)
                    score = -eng.search(board, depth - 1, -beta, -local_alpha, 1)
                    board.pop()
                    if score > best_score:
                        best_score = score
                        best_uci = uci
                    if score > local_alpha:
                        local_alpha = score
                    if local_alpha >= beta:
                        break
            except Timeout:
                timed_out = True
            res_conn.send(("done", best_score, best_uci, eng.nodes, timed_out))


class Engine:
    def __init__(self, threads=None):
        self.tt = {}
        self.history = {}
        self.killers = {}
        self.stop = threading.Event()
        self.stop_conn = None
        self.nodes = 0
        self.deadline = None
        self.threads = DEFAULT_THREADS if threads is None else max(1, int(threads))
        self._pool = None
        self.force_wild = False
        self.use_wild = random.random() < (1.0 / 8.0)

    def _signal_workers_stop(self):
        if not self._pool:
            return
        for _, _, _, p_stop in self._pool:
            try:
                p_stop.send(1)
            except OSError:
                pass

    def _ensure_pool(self):
        if self.threads <= 1:
            return
        if self._pool is not None and len(self._pool) == self.threads:
            return
        self.close_pool()
        ctx = multiprocessing.get_context("spawn")
        pool = []
        for _ in range(self.threads):
            w_cmd, p_cmd = ctx.Pipe(duplex=False)
            p_res, w_res = ctx.Pipe(duplex=False)
            w_stop, p_stop = ctx.Pipe(duplex=False)
            proc = ctx.Process(target=_mp_worker, args=(w_cmd, w_res, w_stop), daemon=True)
            proc.start()
            w_cmd.close()
            w_res.close()
            w_stop.close()
            pool.append((proc, p_cmd, p_res, p_stop))
        self._pool = pool

    def close_pool(self):
        if self._pool is None:
            return
        self._signal_workers_stop()
        for proc, p_cmd, p_res, p_stop in self._pool:
            try:
                p_cmd.send(("quit",))
            except OSError:
                pass
        for proc, p_cmd, p_res, p_stop in self._pool:
            proc.join(timeout=1.0)
            if proc.is_alive():
                proc.terminate()
            p_cmd.close()
            p_res.close()
            p_stop.close()
        self._pool = None

    def new_game(self):
        self.tt.clear()
        self.history.clear()
        self.use_wild = random.random() < (1.0 / 8.0)
        if self._pool:
            for _, p_cmd, _, _ in self._pool:
                try:
                    p_cmd.send(("new_game",))
                except OSError:
                    pass

    def check_time(self):
        self.nodes += 1
        if self.nodes & 511 == 0:
            if (self.stop.is_set()
                    or (self.stop_conn is not None and self.stop_conn.poll())
                    or (self.deadline and time.time() > self.deadline)):
                raise Timeout

    def _search_root_parallel(self, board, depth, alpha, beta, tt_move, deadline):
        """Search root moves across worker processes after searching PV move first."""
        moves = self.order(board, list(board.legal_moves), tt_move, 0)
        if not moves:
            return -MATE if board.is_check() else 0
        self._ensure_pool()

        # Search PV move first sequentially to get a tight alpha bound.
        first = moves[0]
        board.push(first)
        best = -self.search(board, depth - 1, -beta, -alpha, 1)
        board.pop()
        self.root_best = first
        if best >= beta:
            return best
        alpha = max(alpha, best)

        remaining = [m.uci() for m in moves[1:]]
        if not remaining:
            return best
        fen = board.fen()
        n = min(len(self._pool), len(remaining))
        active = []
        for i in range(n):
            chunk = remaining[i::n]
            _, p_cmd, p_res, _ = self._pool[i]
            p_cmd.send(("search", fen, chunk, depth, alpha, beta, deadline))
            active.append(p_res)

        timed_out = False
        worker_failed = False
        for p_res in active:
            if self.stop.is_set() or (deadline and time.time() > deadline):
                self._signal_workers_stop()
            try:
                _, w_score, w_uci, w_nodes, w_timeout = p_res.recv()
            except (EOFError, OSError):
                worker_failed = True
                continue
            self.nodes += w_nodes
            if w_timeout:
                timed_out = True
            if w_uci and w_score > best:
                best = w_score
                self.root_best = chess.Move.from_uci(w_uci)
        if worker_failed:
            self.close_pool()
        if timed_out:
            raise Timeout
        return best

    def order(self, board, moves, tt_move, ply):
        killers = self.killers.get(ply, ())

        def key(m):
            if m == tt_move:
                return 10**8
            if board.is_capture(m):
                victim = board.piece_type_at(m.to_square) or chess.PAWN
                attacker = board.piece_type_at(m.from_square)
                base = 10**7
                if (VALUE[attacker] > VALUE[victim] + 50
                        and board.is_attacked_by(not board.turn, m.to_square)):
                    base = 7 * 10**6  # probably loses material
                return base + VALUE[victim] * 10 - VALUE[attacker]
            if m.promotion:
                return 9 * 10**6 + VALUE[m.promotion]
            if m in killers:
                return 8 * 10**6
            return self.history.get((board.turn, m.from_square, m.to_square), 0)

        return sorted(moves, key=key, reverse=True)

    def quiesce(self, board, alpha, beta, ply):
        self.check_time()
        in_check = board.is_check()
        if in_check:
            moves = list(board.legal_moves)
            if not moves:
                return -MATE + ply
            best = -INF
        else:
            best = evaluate(board)
            if best >= beta:
                return best
            alpha = max(alpha, best)
            moves = list(board.generate_legal_captures())
            seventh = chess.BB_RANK_7 if board.turn else chess.BB_RANK_2
            if board.pawns & board.occupied_co[board.turn] & seventh:
                moves += [m for m in board.generate_legal_moves(board.pawns & seventh)
                          if m.promotion == chess.QUEEN and not board.is_capture(m)]
        if (not in_check and ply >= 40) or (in_check and ply >= 50):
            return 0 if in_check else evaluate(board)
        for m in self.order(board, moves, None, ply):
            if not in_check and not m.promotion:
                victim = board.piece_type_at(m.to_square) or chess.PAWN
                if best + VALUE[victim] + 200 < alpha:
                    continue  # delta pruning
            board.push(m)
            score = -self.quiesce(board, -beta, -alpha, ply + 1)
            board.pop()
            if score > best:
                best = score
                if score > alpha:
                    alpha = score
                    if score >= beta:
                        break
        return best

    def search(self, board, depth, alpha, beta, ply, can_null=True):
        self.check_time()
        if ply and board.halfmove_clock >= 100 and not board.is_checkmate():
            return 0
        if ply and (board.is_insufficient_material()
                    or (board.halfmove_clock >= 4 and board.is_repetition(2))):
            return 0
        in_check = board.is_check()
        if in_check:
            depth += 1
        if depth <= 0 or ply >= 60:
            return self.quiesce(board, alpha, beta, ply)

        key = board._transposition_key()
        entry = self.tt.get(key)
        old_move = entry[3] if entry else None
        tt_move = None
        if entry:
            e_depth, e_score, e_flag, tt_move = entry
            if ply and e_depth >= depth:
                # mate scores are stored relative to this node
                if e_score > MATE - 1000:
                    e_score -= ply
                elif e_score < -MATE + 1000:
                    e_score += ply
                if (e_flag == EXACT or (e_flag == LOWER and e_score >= beta)
                        or (e_flag == UPPER and e_score <= alpha)):
                    return e_score

        pv_node = beta - alpha > 1
        static = None if in_check else evaluate(board)

        # null move pruning (skipped in pawn endings because of zugzwang)
        if (can_null and ply and depth >= 3 and not pv_node and not in_check and beta < MATE - 1000
                and board.occupied_co[board.turn] & ~(board.pawns | board.kings)
                and static >= beta):
            board.push(chess.Move.null())
            score = -self.search(board, depth - 1 - (2 + depth // 4), -beta, -beta + 1,
                                 ply + 1, False)
            board.pop()
            if score >= beta:
                return beta

        moves = list(board.legal_moves)
        if not moves:
            return -MATE + ply if in_check else 0

        start_alpha = alpha
        best, best_move = -INF, None
        for i, m in enumerate(self.order(board, moves, tt_move, ply)):
            quiet = not board.is_capture(m) and not m.promotion
            board.push(m)
            gives_check = board.is_check()
            if i == 0:
                score = -self.search(board, depth - 1, -beta, -alpha, ply + 1)
            else:
                reduce = 1 if (i >= 4 and depth >= 3 and quiet and not in_check
                               and not gives_check) else 0
                score = -self.search(board, depth - 1 - reduce, -alpha - 1, -alpha, ply + 1)
                if score > alpha and (reduce or score < beta):
                    score = -self.search(board, depth - 1, -beta, -alpha, ply + 1)
            board.pop()
            if score > best:
                best, best_move = score, m
                if ply == 0:
                    self.root_best = m
            alpha = max(alpha, score)
            if alpha >= beta:
                if quiet:
                    self.killers[ply] = (m,) + self.killers.get(ply, ())[:1]
                    k = (board.turn, m.from_square, m.to_square)
                    self.history[k] = self.history.get(k, 0) + depth * depth
                break

        flag = UPPER if best <= start_alpha else LOWER if best >= beta else EXACT
        stored = best
        if best > MATE - 1000:
            stored += ply
        elif best < -MATE + 1000:
            stored -= ply
        if len(self.tt) > 1_000_000:
            self.tt.clear()
        self.tt[key] = (depth, stored, flag, best_move or old_move)
        return best

    def best_move(self, board, movetime=None, max_depth=64, info=False, use_book=True):
        """Iterative deepening. movetime is in seconds."""
        board = board.copy()  # an aborted search leaves the board mid-line
        legal = list(board.legal_moves)
        if not legal:
            return None
        if use_book:
            try:
                taught = load_lessons().get(board.epd())
            except (OSError, ValueError):  # damaged lessons.json: play on without it
                taught = None
            if taught:
                try:
                    taught_move = chess.Move.from_uci(taught)
                    if taught_move in legal:
                        return taught_move
                except ValueError:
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
            except Exception:
                pass
        start = time.time()
        deadline = start + movetime if movetime else None
        self.deadline = deadline
        self.nodes = 0
        self.killers.clear()
        root = board.copy()
        best = legal[0]
        score = 0
        for depth in range(1, max_depth + 1):
            self.root_best = None
            # depth 1 always completes, so a short clock never plays a random move
            self.deadline = deadline if depth > 1 else None
            try:
                window = 40 if depth >= 4 else INF
                alpha, beta = score - window, score + window
                while True:
                    if self.threads > 1 and depth >= 4 and len(legal) > 3:
                        result = self._search_root_parallel(board, depth, alpha, beta, best, self.deadline)
                    else:
                        result = self.search(board, depth, alpha, beta, 0)
                    if result <= alpha:
                        alpha = -INF
                        self.root_best = None  # fail-low moves are unreliable
                    elif result >= beta:
                        beta = INF
                    else:
                        break
                score = result
            except Timeout:
                # the previous best is searched first, so a partial result is safe
                if self.root_best and depth > 1:
                    best = self.root_best
                break
            best = self.root_best or best
            if info:
                elapsed = time.time() - start
                if abs(score) > MATE - 1000:
                    n = (MATE - abs(score) + 1) // 2
                    text = f"mate {n if score > 0 else -n}"
                else:
                    text = f"cp {score}"
                print(f"info depth {depth} score {text} nodes {self.nodes} "
                      f"time {int(elapsed * 1000)} pv {best.uci()}", flush=True)
            if abs(score) > MATE - 1000 and depth >= 4:
                break
            if movetime and time.time() - start > movetime * 0.5:
                break
        assert root.is_legal(best)
        return best


def uci():
    if os.environ.get("BOTLESS_USE_CPP") == "1":
        import cpp
        cpp.build()
        engine = cpp.CppEngine()
    else:
        engine = Engine()
    board = chess.Board()
    worker = None

    def halt():
        nonlocal worker
        if worker:
            engine.stop.set()
            engine._signal_workers_stop()
            worker.join()
            worker = None
        engine.stop.clear()

    def think(pos, movetime, depth, infinite):
        move = engine.best_move(pos, movetime, depth, info=True)
        if infinite:
            engine.stop.wait()  # UCI: no bestmove before "stop"
        print("bestmove", move.uci() if move else "0000", flush=True)

    parts = []
    is_infinite = False
    warmed_up = False
    for line in sys.stdin:
        parts = line.split()
        if not parts:
            continue
        cmd = parts[0]
        if cmd == "uci":
            print(f"id name {NAME}\nid author you", flush=True)
            print(f"option name Threads type spin default {DEFAULT_THREADS} min 1 max {os.cpu_count() or 1}", flush=True)
            print("option name ForceWild type check default false", flush=True)
            print("uciok", flush=True)
        elif cmd == "setoption":
            if "name" in parts and "value" in parts:
                ni = parts.index("name") + 1
                vi = parts.index("value")
                if ni < vi:
                    opt = " ".join(parts[ni:vi]).lower()
                    val = " ".join(parts[vi + 1:])
                    if opt == "threads" and val.isdigit():
                        halt()
                        engine.close_pool()
                        engine.threads = max(1, min(os.cpu_count() or 1, int(val)))
                    elif opt == "forcewild":
                        engine.force_wild = val.strip().lower() in ("true", "1", "yes")
        elif cmd == "isready":
            if not warmed_up:
                warmed_up = True
                warmup = 5.0 if sys.implementation.name == "pypy" else 0.15
                engine.best_move(chess.Board(), movetime=warmup, use_book=False)
                engine.new_game()
            print("readyok", flush=True)
        elif cmd == "ucinewgame":
            halt()
            engine.new_game()
        elif cmd == "position":
            if len(parts) < 2:
                continue
            halt()
            moves_at = parts.index("moves") if "moves" in parts else len(parts)
            if parts[1] == "startpos":
                board = chess.Board()
            elif parts[1] == "fen" and moves_at > 2:
                board = chess.Board(" ".join(parts[2:moves_at]))
            else:
                continue
            for m in parts[moves_at + 1:]:
                board.push_uci(m)
        elif cmd == "go":
            halt()
            args = {parts[i]: int(parts[i + 1]) for i in range(1, len(parts) - 1)
                    if parts[i + 1].lstrip("-").isdigit()}
            is_infinite = "infinite" in parts
            movetime, depth = None, args.get("depth", 64)
            if "movetime" in args:
                movetime = max(0.01, args["movetime"] / 1000 - 0.03)
            elif "wtime" in args or "btime" in args:
                left = args.get("wtime" if board.turn else "btime", 1000) / 1000
                inc = args.get("winc" if board.turn else "binc", 0) / 1000
                togo = min(args.get("movestogo", 25), 25) + 1
                movetime = max(0.02, min(left / togo + inc * 0.7, left * 0.5))
            elif "depth" not in args and not is_infinite:
                movetime = 3.0
            worker = threading.Thread(target=think, args=(board.copy(), movetime, depth,
                                                    is_infinite))
            worker.start()
        elif cmd == "stop":
            halt()
        elif cmd == "quit":
            break
    # let a running timed search finish if input just ended
    if worker:
        if is_infinite or engine.deadline is None:
            engine.stop.set()
            engine._signal_workers_stop()
        worker.join()
    engine.close_pool()


if __name__ == "__main__":
    uci()
