"""The engine vs Stockfish.

python match.py --stockfish /path/to/stockfish --elo 1400 --games 20
"""
import argparse
import math
import os
import shutil
import sys

import chess
import chess.engine
import chess.pgn

from engine import NAME, game_over

OPENINGS = ["e2e4 e7e5 g1f3 b8c6", "e2e4 c7c5 g1f3 d7d6", "e2e4 e7e6 d2d4 d7d5",
            "e2e4 c7c6 d2d4 d7d5", "d2d4 d7d5 c2c4 e7e6", "d2d4 g8f6 c2c4 g7g6",
            "c2c4 e7e5 b1c3 g8f6", "g1f3 d7d5 g2g3 g8f6", "b2b4 e7e5 c1b2 f8b4",
            "d2d4 d7d5 c1f4 g8f6"]


def show(board, game_no, bot_color, elo, delay):
    import time
    os.system("cls" if os.name == "nt" else "clear")
    print(f"Game {game_no + 1}: {NAME} ({'White' if bot_color else 'Black'}) vs Stockfish {elo}")
    print()
    print(board)
    print()
    print("Last move:", board.peek().uci())
    time.sleep(delay)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stockfish", default=shutil.which("stockfish"))
    ap.add_argument("--elo", type=int, default=1400, help="Stockfish strength; 0 = full")
    ap.add_argument("--games", type=int, default=20)
    ap.add_argument("--time", type=float, default=1.0, help="seconds per move")
    default_pgn = os.path.join(os.path.dirname(os.path.abspath(__file__)), "games.pgn")
    ap.add_argument("--pgn", default=default_pgn)
    ap.add_argument("--show", action="store_true", help="print the board after every move")
    ap.add_argument("--delay", type=float, default=0.8, help="seconds to pause between moves with --show")
    ap.add_argument("--learn", action="store_true", help="update opening stats from these games")
    args = ap.parse_args()
    if args.games < 1:
        sys.exit("--games must be at least 1")
    if not args.stockfish:
        sys.exit("Stockfish not found. Pass --stockfish /full/path/to/stockfish")

    here = os.path.dirname(os.path.abspath(__file__))
    bot = chess.engine.SimpleEngine.popen_uci([sys.executable, os.path.join(here, "engine.py")])
    fish = chess.engine.SimpleEngine.popen_uci(args.stockfish)
    if args.elo:
        if "UCI_Elo" in fish.options:
            option = fish.options["UCI_Elo"]
            elo = max(option.min, min(option.max, args.elo))
            fish.configure({"UCI_LimitStrength": True, "UCI_Elo": elo})
        else:
            print("Warning: engine does not support UCI_Elo; playing at full strength.", flush=True)
            elo = "full"
    else:
        elo = "full"

    wins = draws = losses = 0
    try:
        for i in range(args.games):
            board = chess.Board()
            for m in OPENINGS[(i // 2) % len(OPENINGS)].split():
                board.push_uci(m)
            bot_color = i % 2 == 0
            game_id = object()
            while not game_over(board):
                player = bot if board.turn == bot_color else fish
                move = player.play(board, chess.engine.Limit(time=args.time), game=game_id).move
                if move is None:
                    print(f"Game {i + 1}/{args.games}: engine returned no move; aborting game.", flush=True)
                    break
                board.push(move)
                if args.show:
                    show(board, i, bot_color, elo, args.delay)
            outcome = game_over(board)
            if outcome is None:
                continue
            if outcome.winner is None:
                draws += 1
            elif outcome.winner == bot_color:
                wins += 1
            else:
                losses += 1
            pgn = chess.pgn.Game.from_board(board)
            pgn.headers["White"] = NAME if bot_color else f"Stockfish {elo}"
            pgn.headers["Black"] = f"Stockfish {elo}" if bot_color else NAME
            pgn.headers["Result"] = outcome.result()
            with open(args.pgn, "a") as f:
                print(pgn, file=f, end="\n\n")
            if args.learn:
                try:
                    import book
                    book.learn_from_board(board, outcome, bot_color=None)
                except Exception as e:
                    print(f"Learning failed: {e}")
            print(f"Game {i + 1}/{args.games}: {outcome.result()}  "
                  f"bot +{wins} ={draws} -{losses}", flush=True)
    except KeyboardInterrupt:
        print("\nStopped early.")
    finally:
        bot.close()
        fish.close()

    played = wins + draws + losses
    if not played:
        return
    score = (wins + draws / 2) / played
    print(f"\nScore: {score:.0%} vs Stockfish {elo}")
    if args.elo and 0 < score < 1:
        print(f"Rough Elo estimate: {elo - 400 * math.log10(1 / score - 1):.0f}")


if __name__ == "__main__":
    main()
