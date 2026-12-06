import io
import json
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import lichess_bot

BOT_PATH = None
STOCKFISH_PATH = None


class FakeLichessClient:
    def __init__(self):
        state = {
            "type": "gameState",
            "moves": "e2e4",
            "status": "started",
            "wtime": 60000,
            "btime": 60000,
            "winc": 0,
            "binc": 0,
        }
        game_full = {
            "type": "gameFull",
            "variant": {"key": "standard"},
            "initialFen": "startpos",
            "white": {"id": "opponent"},
            "black": {"id": "copycat"},
            "state": state,
        }
        game_over = {
            "type": "gameState",
            "moves": "e2e4 e7e5",
            "status": "mate",
            "wtime": 60000,
            "btime": 60000,
            "winc": 0,
            "binc": 0,
        }
        self.events = b"".join(
            (json.dumps(event) + "\n").encode()
            for event in (game_full, game_over)
        )
        self.posts = []

    def stream(self, path):
        if path != "/api/bot/game/stream/game1":
            raise AssertionError(f"unexpected stream path: {path}")
        return io.BytesIO(self.events)

    def post(self, path):
        self.posts.append(path)


class LichessGameIntegrationTests(unittest.TestCase):
    def test_game_stream_uses_uci_engine_and_posts_its_move(self):
        client = FakeLichessClient()
        bot = lichess_bot.LichessBot(
            client,
            {"id": "copycat", "username": "Copycat"},
            Path(BOT_PATH),
            Path(STOCKFISH_PATH),
            "none",
        )
        started = time.monotonic()
        bot._play_game("game1")

        self.assertGreaterEqual(time.monotonic() - started, 0.5)
        self.assertEqual(
            client.posts,
            ["/api/bot/game/game1/move/e7e5"],
        )


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("expected paths to copycat-bot and fake-stockfish")
    BOT_PATH, STOCKFISH_PATH = sys.argv[1:]
    sys.argv[:] = [sys.argv[0]]
    unittest.main()
