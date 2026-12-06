#!/usr/bin/env python3
"""Connect the Copycat UCI engine to the Lichess Bot API."""

import argparse
import json
import os
from pathlib import Path
import re
import select
import subprocess
import sys
import threading
import time
from urllib import error, parse, request


API_URL = "https://lichess.org"
USER_AGENT = "Copycat-bot/1.0 (https://github.com/FelixSong2026/Copycat-bot)"
PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ENGINE = PROJECT_ROOT / "build" / "copycat-bot"
DEFAULT_STOCKFISH = PROJECT_ROOT / ".tools" / "stockfish-19" / "stockfish"
MOVE_TIME_MS = 500
UCI_MOVE = re.compile(r"^[a-h][1-8][a-h][1-8][qrbn]?$")


class LichessApiError(RuntimeError):
    def __init__(self, status, message):
        super().__init__(f"Lichess API returned HTTP {status}: {message}")
        self.status = status


class LichessClient:
    def __init__(self, token):
        self._token = token
        self._request_lock = threading.Lock()

    def _open(self, method, path, data=None, timeout=30):
        req = request.Request(
            API_URL + path,
            data=data,
            method=method,
            headers={
                "Authorization": f"Bearer {self._token}",
                "User-Agent": USER_AGENT,
            },
        )
        try:
            return request.urlopen(req, timeout=timeout)
        except error.HTTPError as exc:
            message = exc.read(2048).decode("utf-8", "replace")
            message = message.replace(self._token, "[redacted]")
            raise LichessApiError(exc.code, message or exc.reason) from None

    def get_json(self, path):
        with self._request_lock:
            with self._open("GET", path) as response:
                return json.load(response)

    def post(self, path):
        with self._request_lock:
            with self._open("POST", path, data=b"") as response:
                response.read()

    def stream(self, path):
        return self._open("GET", path, timeout=3600)


def should_accept_casual_standard_challenge(challenge):
    variant = challenge.get("variant") or {}
    return (
        challenge.get("direction") == "in"
        and challenge.get("rated") is False
        and variant.get("key") == "standard"
        and challenge.get("speed") != "ultraBullet"
    )


def is_our_turn(color, moves, initial_fen):
    if color not in ("white", "black"):
        raise ValueError(f"Unknown player color: {color}")
    fields = initial_fen.split()
    initial_turn = fields[1] if len(fields) >= 2 else "w"
    if initial_turn not in ("w", "b"):
        raise ValueError("The initial FEN has an invalid side to move")
    white_to_move = (initial_turn == "w") == (len(moves) % 2 == 0)
    return (color == "white") == white_to_move


def uci_position_command(initial_fen, moves):
    if initial_fen == "startpos":
        command = "position startpos"
    else:
        fields = initial_fen.split()
        if len(fields) != 6 or any("\n" in field for field in fields):
            raise ValueError("Lichess supplied an invalid initial FEN")
        command = "position fen " + " ".join(fields)
    if any(not UCI_MOVE.fullmatch(move) for move in moves):
        raise ValueError("Lichess supplied a move that is not valid UCI notation")
    if moves:
        command += " moves " + " ".join(moves)
    return command


def go_command():
    return f"go movetime {MOVE_TIME_MS}"


class UciEngine:
    def __init__(self, engine_path, stockfish_path=None):
        command = [str(engine_path)]
        if stockfish_path:
            command.extend(["--stockfish", str(stockfish_path)])
        self.process = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            bufsize=0,
        )
        self.buffer = b""
        self.send("uci")
        self.read_until(lambda line: line == "uciok", timeout=15)
        self.send("ucinewgame")

    def send(self, command):
        if self.process.poll() is not None:
            raise RuntimeError("The UCI engine exited unexpectedly")
        try:
            self.process.stdin.write((command + "\n").encode())
            self.process.stdin.flush()
        except (BrokenPipeError, OSError) as exc:
            raise RuntimeError(f"Writing to the UCI engine failed: {exc}") from exc

    def _read_line(self, deadline):
        while True:
            newline = self.buffer.find(b"\n")
            if newline >= 0:
                line = self.buffer[:newline].decode("utf-8", "replace").rstrip("\r")
                self.buffer = self.buffer[newline + 1 :]
                return line

            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Timed out waiting for the UCI engine")
            ready, _, _ = select.select(
                [self.process.stdout.fileno()], [], [], remaining
            )
            if not ready:
                raise TimeoutError("Timed out waiting for the UCI engine")
            chunk = os.read(self.process.stdout.fileno(), 4096)
            if not chunk:
                raise RuntimeError("The UCI engine closed its output")
            self.buffer += chunk

    def read_until(self, predicate, timeout):
        deadline = time.monotonic() + timeout
        while True:
            line = self._read_line(deadline)
            if predicate(line):
                return line

    def best_move(self, initial_fen, moves):
        move_started = time.monotonic()
        self.send(uci_position_command(initial_fen, moves))
        self.send(go_command())
        try:
            line = self.read_until(
                lambda item: item.startswith("bestmove "), timeout=30
            )
        except TimeoutError:
            self.send("stop")
            line = self.read_until(
                lambda item: item.startswith("bestmove "), timeout=10
            )

        parts = line.split()
        if len(parts) < 2 or not UCI_MOVE.fullmatch(parts[1]):
            raise RuntimeError(f"The UCI engine returned an invalid move: {line}")
        remaining = MOVE_TIME_MS / 1000 - (time.monotonic() - move_started)
        if remaining > 0:
            time.sleep(remaining)
        return parts[1]

    def close(self):
        if self.process.poll() is None:
            try:
                self.send("quit")
            except RuntimeError:
                pass
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        if self.process.stdin:
            self.process.stdin.close()
        if self.process.stdout:
            self.process.stdout.close()


class LichessBot:
    def __init__(self, client, account, engine_path, stockfish_path, auto_accept):
        self.client = client
        self.account = account
        self.engine_path = engine_path
        self.stockfish_path = stockfish_path
        self.auto_accept = auto_accept
        self.stop_event = threading.Event()
        self.game_lock = threading.Lock()
        self.active_games = set()
        self.game_threads = set()
        self.accepted_challenges = set()

    def run(self):
        username = self.account.get("username", "unknown")
        print(f"Connected to Lichess as {username}; listening for challenges.")
        delay = 1
        try:
            while not self.stop_event.is_set():
                try:
                    with self.client.stream("/api/stream/event") as response:
                        delay = 1
                        for raw_line in response:
                            if self.stop_event.is_set():
                                break
                            if not raw_line.strip():
                                continue
                            try:
                                event = json.loads(raw_line)
                            except json.JSONDecodeError as exc:
                                print(f"Ignoring malformed Lichess event: {exc}", file=sys.stderr)
                                continue
                            self.handle_event(event)
                except LichessApiError as exc:
                    if exc.status in (401, 403):
                        raise
                    if exc.status == 429:
                        delay = 60
                    print(f"Lichess event stream error: {exc}", file=sys.stderr)
                except (OSError, TimeoutError, error.URLError) as exc:
                    print(f"Lichess event stream disconnected: {exc}", file=sys.stderr)
                if not self.stop_event.is_set():
                    self.stop_event.wait(delay)
                    delay = min(delay * 2, 30)
        finally:
            self.stop_event.set()
            with self.game_lock:
                game_threads = tuple(self.game_threads)
            for thread in game_threads:
                thread.join(timeout=8)

    def handle_event(self, event):
        event_type = event.get("type")
        if event_type == "challenge":
            challenge = event.get("challenge") or {}
            challenge_id = challenge.get("id")
            if (
                self.auto_accept == "casual"
                and challenge_id
                and challenge_id not in self.accepted_challenges
                and should_accept_casual_standard_challenge(challenge)
            ):
                encoded_id = parse.quote(challenge_id, safe="")
                try:
                    self.client.post(f"/api/challenge/{encoded_id}/accept")
                except LichessApiError as exc:
                    if exc.status == 404:
                        self.accepted_challenges.add(challenge_id)
                    print(f"Could not accept challenge {challenge_id}: {exc}", file=sys.stderr)
                    if exc.status in (401, 403, 429):
                        raise
                else:
                    self.accepted_challenges.add(challenge_id)
                    print(f"Accepted casual standard-chess challenge {challenge_id}.")
        elif event_type == "gameStart":
            game = event.get("game") or {}
            game_id = game.get("gameId") or game.get("id")
            if game_id:
                self.start_game(game_id)

    def start_game(self, game_id):
        with self.game_lock:
            if game_id in self.active_games:
                return
            self.active_games.add(game_id)
        thread = threading.Thread(
            target=self._game_thread,
            args=(game_id,),
            name=f"lichess-{game_id}",
            daemon=True,
        )
        with self.game_lock:
            self.game_threads.add(thread)
        thread.start()

    def _game_thread(self, game_id):
        try:
            self._play_game(game_id)
        except LichessApiError as exc:
            print(f"Game {game_id} stopped after API error: {exc}", file=sys.stderr)
        except (OSError, RuntimeError, TimeoutError, ValueError, error.URLError) as exc:
            print(f"Game {game_id} stopped: {exc}", file=sys.stderr)
        finally:
            with self.game_lock:
                self.active_games.discard(game_id)
                self.game_threads.discard(threading.current_thread())

    def _play_game(self, game_id):
        encoded_id = parse.quote(game_id, safe="")
        game_path = f"/api/bot/game/stream/{encoded_id}"
        engine = UciEngine(self.engine_path, self.stockfish_path)
        initial_fen = "startpos"
        bot_color = None
        last_played_position = None
        retry_delay = 1
        try:
            while not self.stop_event.is_set():
                try:
                    with self.client.stream(game_path) as response:
                        retry_delay = 1
                        for raw_line in response:
                            if self.stop_event.is_set():
                                return
                            if not raw_line.strip():
                                continue
                            try:
                                event = json.loads(raw_line)
                            except json.JSONDecodeError as exc:
                                print(f"Game {game_id}: ignoring malformed event: {exc}", file=sys.stderr)
                                continue

                            if event.get("type") == "gameFull":
                                variant = (event.get("variant") or {}).get("key")
                                if variant != "standard":
                                    print(f"Game {game_id}: unsupported variant {variant!r}.")
                                    return
                                initial_fen = event.get("initialFen") or "startpos"
                                bot_color = self._find_bot_color(event)
                                state = event.get("state") or {}
                            elif event.get("type") == "gameState":
                                state = event
                            else:
                                continue

                            if bot_color is None:
                                continue
                            status = state.get("status")
                            if status != "started":
                                return
                            moves = state.get("moves", "").split()
                            position_key = tuple(moves)
                            if (
                                is_our_turn(bot_color, moves, initial_fen)
                                and position_key != last_played_position
                            ):
                                move = engine.best_move(initial_fen, moves)
                                path = (
                                    f"/api/bot/game/{encoded_id}/move/"
                                    f"{parse.quote(move, safe='')}"
                                )
                                try:
                                    self.client.post(path)
                                except LichessApiError as exc:
                                    print(f"Game {game_id}: could not submit {move}: {exc}", file=sys.stderr)
                                    if exc.status == 429:
                                        raise
                                    return
                                last_played_position = position_key
                                print(f"Game {game_id}: played {move}.")
                except LichessApiError as exc:
                    if exc.status in (401, 403):
                        raise
                    if exc.status == 404:
                        return
                    retry_delay = 60 if exc.status == 429 else min(retry_delay * 2, 30)
                    print(f"Game {game_id} stream error: {exc}", file=sys.stderr)
                except (OSError, TimeoutError, error.URLError) as exc:
                    retry_delay = min(retry_delay * 2, 30)
                    print(f"Game {game_id} stream disconnected: {exc}", file=sys.stderr)
                if not self.stop_event.is_set():
                    self.stop_event.wait(retry_delay)
        finally:
            engine.close()

    def _find_bot_color(self, game):
        account_id = self.account.get("id", "").casefold()
        for color in ("white", "black"):
            player = game.get(color) or {}
            player_id = player.get("id", "").casefold()
            if player_id and player_id == account_id:
                return color
        raise RuntimeError("Could not identify the bot's color in the Lichess game")


def upgrade_account(client):
    account = client.get_json("/api/account")
    if account.get("title") == "BOT":
        print(f"{account.get('username', 'This account')} is already a BOT account.")
        return
    print(
        "Lichess account conversion is irreversible. The account must never "
        "have played any game and will only be able to play as a bot."
    )
    if not sys.stdin.isatty():
        raise RuntimeError("Run this command in a terminal to confirm the upgrade.")
    confirmation = input("If this account has never played a game, type UPGRADE: ")
    if confirmation != "UPGRADE":
        print("Upgrade cancelled.")
        return
    client.post("/api/bot/account/upgrade")
    upgraded = client.get_json("/api/account")
    if upgraded.get("title") != "BOT":
        raise RuntimeError("Lichess accepted the request, but the account is not marked BOT.")
    print(f"Upgraded {upgraded.get('username', 'account')} to a BOT account.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--upgrade-account",
        action="store_true",
        help="separately upgrade this never-played account after typed confirmation",
    )
    parser.add_argument(
        "--engine",
        type=Path,
        default=DEFAULT_ENGINE,
        help=f"path to the UCI wrapper (default: {DEFAULT_ENGINE})",
    )
    parser.add_argument(
        "--stockfish",
        type=Path,
        default=DEFAULT_STOCKFISH if DEFAULT_STOCKFISH.exists() else None,
        help="Stockfish executable (defaults to the installed local release)",
    )
    parser.add_argument(
        "--auto-accept",
        choices=("none", "casual"),
        default="casual",
        help="challenge policy (default: casual standard chess only)",
    )
    args = parser.parse_args()

    token = os.environ.get("LICHESS_TOKEN")
    if not token:
        parser.error("set LICHESS_TOKEN in the environment; never put the token in source")

    client = LichessClient(token)
    try:
        if args.upgrade_account:
            upgrade_account(client)
            return 0

        account = client.get_json("/api/account")
        if account.get("title") != "BOT":
            raise RuntimeError(
                "This account is not upgraded. Run "
                "'python3 scripts/lichess_bot.py --upgrade-account' in a terminal "
                "after confirming it has never played a game."
            )
        if not args.engine.is_file() or not os.access(args.engine, os.X_OK):
            raise RuntimeError(f"UCI engine is not executable: {args.engine}")
        bot = LichessBot(
            client,
            account,
            args.engine,
            args.stockfish,
            args.auto_accept,
        )
        try:
            bot.run()
        except KeyboardInterrupt:
            print("\nStopping Lichess bot.")
            bot.stop_event.set()
    except (LichessApiError, OSError, RuntimeError, ValueError) as exc:
        print(f"lichess-bot: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
