# Copycat-bot

A UCI chess bot that mirrors the opponent's moves across the horizontal center
of the board until a mirrored move is illegal, then uses Stockfish 19 for the
rest of the game.

## Requirements

- Linux x86-64
- CMake 3.16+
- A C++17 compiler
- Python 3 (Lichess connection and tests)
- `curl`, `tar`, and `sha256sum` to install Stockfish

## Build and install

```sh
./scripts/install-stockfish-19.sh
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build
```

The installer downloads the official Stockfish 19 Linux x86-64 release from
[the Stockfish `sf_19` release](https://github.com/official-stockfish/Stockfish/releases/tag/sf_19),
verifies its SHA-256 checksum, and keeps the executable under `.tools/`
(excluded from version control).

## Run

Configure your chess GUI to launch `build/copycat-bot` as a UCI engine. The
bot finds the installed engine at `.tools/stockfish-19/stockfish` even if the
GUI launches it from a different working directory. To use a different
Stockfish executable, pass `--stockfish PATH` or set `STOCKFISH_PATH`.

White opens with `e2e4`. On later turns, and on every Black turn, the bot
reflects the opponent's last UCI move by flipping both ranks (`1` to `8`,
`2` to `7`, and so on) while preserving the files and promotion piece. Before
playing it, the bot asks Stockfish to enumerate legal moves in the current
position. If the reflected move is absent, mirror mode is disabled for that
game and the current and remaining searches are handled by Stockfish.

The bot expects standard-start chess positions (`position startpos`). A
custom-FEN position disables mirror mode because the prior game history
cannot be reliably inferred. `ucinewgame` resets mirror mode.

## Lichess bot account

The Lichess bridge uses only Python's standard library and the UCI executable
built above. Create a Lichess API token with the `bot:play` scope. Never paste
the token into source code, a command argument, or chat. In Bash, read it
without echoing it and keep it only in the current shell:

```sh
read -rsp "Lichess token: " LICHESS_TOKEN
printf '\n'
export LICHESS_TOKEN
```

Upgrading is a separate, irreversible Lichess operation. The account must
never have played any game and will only be able to play as a bot afterward.
If that is true, run this in the same terminal; it requires typing `UPGRADE`
before making the request:

```sh
python3 scripts/lichess_bot.py --upgrade-account
```

After confirming the account is marked `BOT`, start the bridge and leave it
running:

```sh
python3 scripts/lichess_bot.py
```

By default it auto-accepts **casual standard-chess challenges only** and
ignores rated, non-standard, and UltraBullet challenges. To leave all
challenges pending, run `python3 scripts/lichess_bot.py --auto-accept none`.
The bot uses a fixed 500 ms Stockfish search budget per move and ensures
mirrored moves also wait at least 500 ms before being submitted. The token is
read from `LICHESS_TOKEN` and is not written to disk.

## Tests

```sh
cmake -S . -B build
cmake --build build
ctest --test-dir build --output-on-failure
```
