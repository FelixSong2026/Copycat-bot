import os
import select
import subprocess
import sys
import time


class UciProcess:
    def __init__(self, process):
        self.process = process
        self.buffer = b""
        self.unexpected = []

    def send(self, commands):
        self.process.stdin.write(commands.encode())
        self.process.stdin.flush()

    def wait_for(self, expected):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            newline = self.buffer.find(b"\n")
            if newline >= 0:
                line = self.buffer[:newline].decode().rstrip("\r")
                self.buffer = self.buffer[newline + 1 :]
                if line == expected:
                    return
                self.unexpected.append(line)
                continue

            remaining = deadline - time.monotonic()
            ready, _, _ = select.select(
                [self.process.stdout.fileno()], [], [], remaining
            )
            if not ready:
                break
            chunk = os.read(self.process.stdout.fileno(), 4096)
            if not chunk:
                raise AssertionError(
                    "bot exited before producing the expected UCI output"
                )
            self.buffer += chunk
        raise AssertionError(
            f"did not receive {expected!r}; got {self.unexpected!r}"
        )


def main():
    bot, engine = sys.argv[1:3]
    process = subprocess.Popen(
        [bot, "--stockfish", engine],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )
    uci = UciProcess(process)
    try:
        uci.send("uci\n")
        uci.wait_for("id name Copycat-bot (Stockfish 19)")
        uci.wait_for("uciok")

        uci.send("ucinewgame\nposition startpos\ngo depth 1\n")
        uci.wait_for("bestmove e2e4")

        uci.send("position startpos moves e2e4\ngo depth 1\n")
        uci.wait_for("bestmove e7e5")

        uci.send(
            "position startpos moves e2e4 e7e5\ngo depth 1\n"
        )
        uci.wait_for("bestmove b1c3")

        uci.send(
            "position startpos moves e2e4 e7e5 d2d4 c7c5\ngo depth 1\n"
        )
        uci.wait_for("bestmove b1c3")

        uci.send(
            "ucinewgame\nposition startpos moves e2e4\ngo depth 1\n"
        )
        uci.wait_for("bestmove e7e5")

        uci.send("quit\n")
        if process.wait(timeout=5) != 0:
            raise AssertionError("bot exited with a non-zero status")
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()


if __name__ == "__main__":
    main()
