"""Opening book, counter database, and game-learning module for Botless.

Commands:
    python book.py validate          Check all lines in openings_data.json are legal
    python book.py learn [file.pgn]  Learn opening W/D/L stats from a PGN file (default: games.pgn)
    python book.py stats             Show learned opening statistics and best counters
    python book.py lookup e4 e5      Show book moves & counter plans after given SAN/UCI moves
    python book.py list              List all curated openings in openings_data.json
"""
import hashlib
import json
import os
import random
import sys
from collections import defaultdict

import chess
import chess.pgn

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_FILE = os.path.join(HERE, "openings_data.json")
WILD_FILE = os.path.join(HERE, "wild_openings.json")
STATS_FILE = os.path.join(HERE, "opening_stats.json")
WILD_CHANCE = 1.0 / 8.0

_BOOK_CACHE = None
_BOOK_MTIME = None
_PARSED_OPENINGS_CACHE = None
_DATA_MTIME = None
_STATS_CACHE = None
_STATS_MTIME = None


def _load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def _data_mtime():
    def _m(p):
        try:
            return os.path.getmtime(p)
        except OSError:
            return None
    return (_m(DATA_FILE), _m(WILD_FILE))


def _save_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, sort_keys=True, separators=(",", ":"))
    os.replace(tmp, path)


def load_openings_data():
    """Return openings_data.json merged with wild_openings.json (if present)."""
    base = _load_json(DATA_FILE, {"openings": []})
    wild = _load_json(WILD_FILE, {"openings": []})
    merged = dict(base)
    merged["openings"] = list(base.get("openings", [])) + list(wild.get("openings", []))
    return merged


def load_stats(force=False):
    """Load learned opening statistics: {epd: {uci: {'w': int, 'd': int, 'l': int}}}."""
    global _STATS_CACHE, _STATS_MTIME
    try:
        mtime = os.path.getmtime(STATS_FILE)
    except OSError:
        mtime = None
    if force or _STATS_CACHE is None or mtime != _STATS_MTIME:
        _STATS_CACHE = _load_json(STATS_FILE, {"positions": {}, "games_learned": 0})
        _STATS_MTIME = mtime
    return _STATS_CACHE


def build_book(force=False):
    """Index openings_data.json into {epd: {uci: [opening_meta, ...]}}."""
    global _BOOK_CACHE, _BOOK_MTIME
    mtime = _data_mtime()
    if _BOOK_CACHE is not None and not force and mtime == _BOOK_MTIME:
        return _BOOK_CACHE
    book = defaultdict(lambda: defaultdict(list))
    data = load_openings_data()
    for op in data.get("openings", []):
        board = chess.Board()
        meta = {
            "eco": op.get("eco", ""),
            "name": op.get("name", "Unknown"),
            "side": op.get("side", "both"),
            "style": op.get("style", "solid"),
            "counter_to": op.get("counter_to", ""),
            "plan": op.get("plan", ""),
        }
        # "bad_plies" (0 = first move) are kept in the line so the replies still work,
        # but the bot never plays them itself
        bad = set(op.get("bad_plies", []))
        for i, san in enumerate(op.get("moves", [])):
            try:
                move = board.parse_san(san)
            except ValueError:
                break
            if i in bad:
                board.push(move)
                continue
            epd = board.epd()
            uci = move.uci()
            if not any(m["name"] == meta["name"] for m in book[epd][uci]):
                book[epd][uci].append(meta)
            board.push(move)
    _BOOK_CACHE = {epd: dict(moves) for epd, moves in book.items()}
    _BOOK_MTIME = mtime
    return _BOOK_CACHE


def _move_score(stat, prior_weight=2.0):
    """Bayesian-smoothed win rate (draws count as 0.5) so 1-0 doesn't dominate forever."""
    w = stat.get("w", 0)
    d = stat.get("d", 0)
    l = stat.get("l", 0)
    n = w + d + l
    # Prior centered at 0.5 (neutral) with strength `prior_weight`
    return (w + 0.5 * d + 0.5 * prior_weight) / (n + prior_weight), n


def get_candidates(board):
    """Return list of candidate dicts for the current position (curated + learned)."""
    epd = board.epd()
    book = build_book()
    try:
        stats = load_stats().get("positions", {}).get(epd, {})
    except (OSError, ValueError):  # damaged stats file: keep using the curated book
        stats = {}
    curated = book.get(epd, {})
    side_to_move = "white" if board.turn == chess.WHITE else "black"

    all_ucis = set(curated.keys()) | set(stats.keys())
    candidates = []
    for uci in all_ucis:
        try:
            move = chess.Move.from_uci(uci)
        except ValueError:
            continue
        if move not in board.legal_moves:
            continue
        metas = curated.get(uci, [])
        stat = stats.get(uci, {"w": 0, "d": 0, "l": 0})
        winrate, n = _move_score(stat)
        preferred = any(m["side"] in (side_to_move, "both") for m in metas)
        # Base weight favors curated preferred moves, adjusted strongly by learned win rate
        weight = (1.5 if preferred else (1.0 if metas else 0.7)) * (winrate ** 2 + 0.05)
        if n > 0 and winrate < 0.30 and n >= 3:
            weight *= 0.25  # demote lines that keep losing
        candidates.append({
            "move": move,
            "uci": uci,
            "san": board.san(move),
            "wins": stat.get("w", 0),
            "draws": stat.get("d", 0),
            "losses": stat.get("l", 0),
            "games": n,
            "winrate": winrate,
            "weight": max(weight, 0.01),
            "preferred": preferred,
            "openings": metas,
        })
    candidates.sort(key=lambda c: (c["weight"], c["winrate"], c["games"]), reverse=True)
    return candidates


def _is_wild(cand):
    return any(m.get("style") == "wild" for m in cand.get("openings", []))


def choose_book_move(board, max_ply=16, explore=True, use_wild=False, force_wild=False):
    """Pick a curated or well-proven move, else None so the engine thinks.

    - force_wild=True: prefer Botless's own wild openings whenever available.
    - use_wild=True:   include wild openings in the candidate pool (for ~1/8 games).
    - use_wild=False:  stick to standard curated/proven moves.
    """
    if board.ply() >= max_ply:
        return None
    candidates = get_candidates(board)
    wild_moves = [c for c in candidates if _is_wild(c)]
    if force_wild and wild_moves:
        return wild_moves[0]["move"] if not explore else random.choice(wild_moves)["move"]

    trusted = []
    for c in candidates:
        if _is_wild(c) and not use_wild:
            continue
        proven = c["games"] >= 50 and c["winrate"] >= 0.55
        failing = ((c["openings"] and c["games"] >= 10 and c["winrate"] < 0.35)
                   or (not c["openings"] and c["games"] >= 3 and c["winrate"] < 0.35))
        if (c["openings"] or proven) and not failing:
            trusted.append(c)
    if not trusted:
        return None
    if use_wild:
        wild_trusted = [c for c in trusted if _is_wild(c)]
        if wild_trusted and board.ply() <= 12:
            # Once rolled confident/wild for this game, prefer the signature line
            return wild_trusted[0]["move"] if not explore else random.choice(wild_trusted)["move"]
    if not explore:
        return trusted[0]["move"]
    top = trusted[:3]
    return random.choices([c["move"] for c in top],
                          weights=[c["weight"] for c in top], k=1)[0]


def _get_parsed_openings():
    global _PARSED_OPENINGS_CACHE, _DATA_MTIME
    mtime = _data_mtime()
    if _PARSED_OPENINGS_CACHE is not None and mtime == _DATA_MTIME:
        return _PARSED_OPENINGS_CACHE
    parsed = []
    for op in load_openings_data().get("openings", []):
        tmp = chess.Board()
        op_uci = []
        for san in op.get("moves", []):
            try:
                m = tmp.parse_san(san)
            except ValueError:
                break
            op_uci.append(m.uci())
            tmp.push(m)
        if op_uci:
            parsed.append((op, op_uci))
    _PARSED_OPENINGS_CACHE = parsed
    _DATA_MTIME = mtime
    return parsed


def identify_openings(board):
    """Return the deepest matching curated opening for White and Black."""
    played_uci = [m.uci() for m in board.move_stack]
    if not played_uci:
        return {"white": None, "black": None, "current": None}

    best_any = None
    best_white = None
    best_black = None

    def _score(entry):
        is_wild = 1 if (entry.get("style") == "wild" and entry["matched"] >= 3) else 0
        return (entry["matched"], 1 if entry["exact"] else 0, is_wild)

    def _better(cand, current):
        return current is None or _score(cand) > _score(current)

    for op, op_uci in _get_parsed_openings():
        matched = 0
        for a, b in zip(played_uci, op_uci):
            if a == b:
                matched += 1
            else:
                break
        if matched == 0:
            continue
        exact_prefix = (matched == len(op_uci)) or (matched == len(played_uci))
        entry = {
            "eco": op.get("eco", ""),
            "name": op.get("name", "Unknown"),
            "side": op.get("side", "both"),
            "style": op.get("style", "solid"),
            "counter_to": op.get("counter_to", ""),
            "matched": matched,
            "total": len(op_uci),
            "exact": exact_prefix,
        }
        if _better(entry, best_any):
            best_any = entry
        if entry["side"] == "white" and _better(entry, best_white):
            best_white = entry
        elif entry["side"] == "black" and _better(entry, best_black):
            best_black = entry

    if best_any is None or best_any["matched"] < len(played_uci):
        epd = board.epd()
        for metas in build_book().get(epd, {}).values():
            for meta in metas:
                entry = {
                    "eco": meta.get("eco", ""),
                    "name": meta.get("name", "Unknown"),
                    "side": meta.get("side", "both"),
                    "style": meta.get("style", "solid"),
                    "counter_to": meta.get("counter_to", ""),
                    "matched": len(played_uci),
                    "total": len(played_uci),
                    "exact": True,
                }
                if _better(entry, best_any):
                    best_any = entry
                if entry["side"] == "white" and _better(entry, best_white):
                    best_white = entry
                elif entry["side"] == "black" and _better(entry, best_black):
                    best_black = entry

    return {
        "white": best_white or (best_any if best_any and best_any["side"] != "black" else None),
        "black": best_black or (best_any if best_any and best_any["side"] != "white" else None),
        "current": best_any,
    }


def _record_position(positions, epd, uci, result_for_mover):
    """Record a single position result: 'w', 'd', or 'l'."""
    pos = positions.setdefault(epd, {})
    entry = pos.setdefault(uci, {"w": 0, "d": 0, "l": 0})
    entry[result_for_mover] = entry.get(result_for_mover, 0) + 1


def _game_hash(result, moves):
    text = f"{result}|{' '.join(m.uci() for m in moves)}"
    return hashlib.sha1(text.encode()).hexdigest()[:16]


def learn_from_board(board, outcome, bot_color=None, max_ply=16):
    """Update opening_stats.json from a finished chess.Board game."""
    if outcome is None:
        return 0
    stats = load_stats(force=True)
    seen = set(stats.get("seen_hashes", []))
    sig = _game_hash(outcome.result(), board.move_stack)
    if sig in seen:
        return 0
    positions = stats.setdefault("positions", {})
    replay = board.root()
    recorded = 0
    for ply, move in enumerate(board.move_stack):
        if ply >= max_ply:
            break
        mover = replay.turn
        if bot_color is None or mover == bot_color:
            if outcome.winner is None:
                res = "d"
            elif outcome.winner == mover:
                res = "w"
            else:
                res = "l"
            _record_position(positions, replay.epd(), move.uci(), res)
            recorded += 1
        replay.push(move)
    # mark the game as seen so duplicate calls or "learn games.pgn" do not double-count it
    seen.add(sig)
    stats["seen_hashes"] = sorted(seen)
    stats["games_learned"] = stats.get("games_learned", 0) + 1
    _save_json(STATS_FILE, stats)
    return recorded


def learn_from_pgn(pgn_path, max_ply=16):
    """Parse a PGN file and learn W/D/L stats for every opening position."""
    if not os.path.exists(pgn_path):
        raise FileNotFoundError(f"PGN file not found: {pgn_path}")
    stats = load_stats(force=True)
    positions = stats.setdefault("positions", {})
    seen = set(stats.get("seen_hashes", []))
    games = 0
    moves_recorded = 0
    with open(pgn_path, encoding="utf-8", errors="replace") as f:
        while True:
            game = chess.pgn.read_game(f)
            if game is None:
                break
            result = game.headers.get("Result", "*")
            if result == "1-0":
                winner = chess.WHITE
            elif result == "0-1":
                winner = chess.BLACK
            elif result == "1/2-1/2":
                winner = None
            else:
                continue
            all_moves = list(game.mainline_moves())
            sig = _game_hash(result, all_moves)
            if sig in seen:
                continue
            seen.add(sig)
            board = game.board()
            for ply, move in enumerate(all_moves):
                if ply >= max_ply:
                    break
                mover = board.turn
                res = "d" if winner is None else ("w" if winner == mover else "l")
                _record_position(positions, board.epd(), move.uci(), res)
                moves_recorded += 1
                board.push(move)
            games += 1
    stats["seen_hashes"] = sorted(seen)
    stats["games_learned"] = stats.get("games_learned", 0) + games
    _save_json(STATS_FILE, stats)
    return games, moves_recorded


def validate_openings():
    """Verify every SAN move in openings_data.json is legal."""
    data = load_openings_data()
    errors = []
    total_moves = 0
    for op in data.get("openings", []):
        board = chess.Board()
        for i, san in enumerate(op.get("moves", []), 1):
            try:
                move = board.parse_san(san)
                board.push(move)
                total_moves += 1
            except ValueError as e:
                errors.append(f"{op.get('name')} move {i} ({san}): {e}")
                break
    return len(data.get("openings", [])), total_moves, errors


def _cli_lookup(tokens):
    board = chess.Board()
    for tok in tokens:
        try:
            move = board.parse_san(tok)
        except ValueError:
            try:
                move = chess.Move.from_uci(tok)
                if move not in board.legal_moves:
                    raise ValueError(f"Illegal move: {tok}")
            except ValueError:
                print(f"Could not parse move '{tok}' in position {board.fen()}")
                return
        board.push(move)

    side = "White" if board.turn == chess.WHITE else "Black"
    print(f"Position after {' '.join(tokens) or '(start)'} — {side} to move")
    cands = get_candidates(board)
    if not cands:
        print("No book or learned moves for this position (engine will calculate).")
        return
    for c in cands:
        names = ", ".join(m["name"] for m in c["openings"]) or "learned only"
        print(f"  {c['san']:6s}  score={c['winrate']*100:5.1f}%  "
              f"(+{c['wins']} ={c['draws']} -{c['losses']})  weight={c['weight']:.2f}  [{names}]")
        for m in c["openings"][:2]:
            if m["counter_to"] or m["plan"]:
                print(f"           counter to: {m['counter_to']} | {m['plan']}")


def _cli_stats():
    stats = load_stats(force=True)
    data = load_openings_data()
    print(f"Curated openings: {len(data.get('openings', []))}")
    print(f"Games learned:    {stats.get('games_learned', 0)}")
    positions = stats.get("positions", {})
    print(f"Tracked EPDs:     {len(positions)}")
    print()

    book = build_book()
    rows = []
    for epd, moves in positions.items():
        for uci, st in moves.items():
            w, d, l = st.get("w", 0), st.get("d", 0), st.get("l", 0)
            n = w + d + l
            if n == 0:
                continue
            wr = (w + 0.5 * d) / n
            names = [m["name"] for m in book.get(epd, {}).get(uci, [])]
            label = names[0] if names else "(custom line)"
            rows.append((n, wr, w, d, l, uci, label))
    if not rows:
        print("No learned game data yet. Run: python book.py learn games.pgn")
        return
    rows.sort(key=lambda r: (r[0], r[1]), reverse=True)
    print("Top learned opening positions:")
    for n, wr, w, d, l, uci, label in rows[:15]:
        print(f"  {uci:6s}  {wr*100:5.1f}%  (+{w} ={d} -{l})  n={n:<3d}  {label}")


def _cli_list():
    data = load_openings_data()
    for op in data.get("openings", []):
        print(f"[{op.get('eco','')}] {op.get('name')} ({op.get('side')}, {op.get('style')})")
        print(f"    Moves:      {' '.join(op.get('moves', []))}")
        print(f"    Counter to: {op.get('counter_to')}")
        print(f"    Plan:       {op.get('plan')}")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "stats"
    if cmd == "validate":
        count, moves, errs = validate_openings()
        print(f"Validated {count} openings ({moves} half-moves).")
        if errs:
            for e in errs:
                print("ERROR:", e)
            sys.exit(1)
        print("All opening lines are legal.")
    elif cmd == "learn":
        path = sys.argv[2] if len(sys.argv) > 2 else os.path.join(HERE, "games.pgn")
        g, m = learn_from_pgn(path)
        print(f"Learned from {g} game(s) ({m} opening positions updated) -> {STATS_FILE}")
    elif cmd == "stats":
        _cli_stats()
    elif cmd == "lookup":
        _cli_lookup(sys.argv[2:])
    elif cmd == "list":
        _cli_list()
    else:
        print(__doc__)
