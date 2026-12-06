import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import lichess_bot


class ChallengePolicyTests(unittest.TestCase):
    def make_challenge(self, **overrides):
        challenge = {
            "direction": "in",
            "rated": False,
            "variant": {"key": "standard"},
            "speed": "blitz",
        }
        challenge.update(overrides)
        return challenge

    def test_accepts_casual_standard_incoming_challenges(self):
        self.assertTrue(
            lichess_bot.should_accept_casual_standard_challenge(
                self.make_challenge()
            )
        )

    def test_rejects_rated_outgoing_nonstandard_and_ultrabullet(self):
        rejected = (
            self.make_challenge(rated=True),
            self.make_challenge(direction="out"),
            self.make_challenge(variant={"key": "chess960"}),
            self.make_challenge(speed="ultraBullet"),
        )
        for challenge in rejected:
            with self.subTest(challenge=challenge):
                self.assertFalse(
                    lichess_bot.should_accept_casual_standard_challenge(challenge)
                )


class UciStateTests(unittest.TestCase):
    def test_position_commands_preserve_start_position_and_fen_history(self):
        self.assertEqual(
            lichess_bot.uci_position_command("startpos", ["e2e4", "e7e5"]),
            "position startpos moves e2e4 e7e5",
        )
        fen = "4k3/8/8/8/8/8/8/4K3 w - - 0 1"
        self.assertEqual(
            lichess_bot.uci_position_command(fen, []),
            f"position fen {fen}",
        )

    def test_detects_side_to_move_from_start_position_or_fen(self):
        self.assertTrue(lichess_bot.is_our_turn("white", [], "startpos"))
        self.assertTrue(
            lichess_bot.is_our_turn("black", ["e2e4"], "startpos")
        )
        black_to_move = "4k3/8/8/8/8/8/8/4K3 b - - 0 1"
        self.assertTrue(lichess_bot.is_our_turn("black", [], black_to_move))

    def test_uses_fixed_half_second_search_regardless_of_clocks(self):
        self.assertEqual(
            lichess_bot.go_command(),
            "go movetime 500",
        )


class AccountUpgradeTests(unittest.TestCase):
    class FakeClient:
        def __init__(self):
            self.profiles = iter(
                [
                    {"username": "MirrorBot"},
                    {"username": "MirrorBot", "title": "BOT"},
                ]
            )
            self.posts = []

        def get_json(self, path):
            if path != "/api/account":
                raise AssertionError(f"unexpected profile request: {path}")
            return next(self.profiles)

        def post(self, path):
            self.posts.append(path)

    def test_requires_an_interactive_terminal(self):
        client = self.FakeClient()
        with patch.object(sys, "stdin") as stdin:
            stdin.isatty.return_value = False
            with self.assertRaisesRegex(RuntimeError, "terminal"):
                lichess_bot.upgrade_account(client)
        self.assertEqual(client.posts, [])

    def test_upgrade_requires_exact_confirmation(self):
        client = self.FakeClient()
        with patch.object(sys, "stdin") as stdin, patch(
            "builtins.input", return_value="not now"
        ):
            stdin.isatty.return_value = True
            lichess_bot.upgrade_account(client)
        self.assertEqual(client.posts, [])

    def test_confirmed_upgrade_posts_to_the_explicit_upgrade_endpoint(self):
        client = self.FakeClient()
        with patch.object(sys, "stdin") as stdin, patch(
            "builtins.input", return_value="UPGRADE"
        ):
            stdin.isatty.return_value = True
            lichess_bot.upgrade_account(client)
        self.assertEqual(client.posts, ["/api/bot/account/upgrade"])


if __name__ == "__main__":
    unittest.main()
