#include <algorithm>
#include <cerrno>
#include <csignal>
#include <cstdlib>
#include <cstring>
#include <iostream>
#include <poll.h>
#include <sstream>
#include <stdexcept>
#include <string>
#include <string_view>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>
#include <vector>

namespace {

bool startsWith(std::string_view text, std::string_view prefix) {
    return text.size() >= prefix.size() && text.substr(0, prefix.size()) == prefix;
}

bool isUciMove(std::string_view move) {
    if (move.size() != 4 && move.size() != 5) {
        return false;
    }
    return move[0] >= 'a' && move[0] <= 'h' &&
           move[1] >= '1' && move[1] <= '8' &&
           move[2] >= 'a' && move[2] <= 'h' &&
           move[3] >= '1' && move[3] <= '8' &&
           (move.size() == 4 ||
            move[4] == 'q' || move[4] == 'r' ||
            move[4] == 'b' || move[4] == 'n');
}

std::string mirrorMove(const std::string& move) {
    if (!isUciMove(move)) {
        return {};
    }

    std::string mirrored = move;
    mirrored[1] = static_cast<char>('9' - (mirrored[1] - '0'));
    mirrored[3] = static_cast<char>('9' - (mirrored[3] - '0'));
    return mirrored;
}

std::vector<std::string> parseMoves(const std::string& position,
                                    bool& isStandardStart) {
    std::vector<std::string> moves;
    isStandardStart = false;

    std::vector<std::string> tokens;
    for (std::size_t start = 0; start < position.size();) {
        const auto end = position.find(' ', start);
        tokens.push_back(position.substr(
            start, end == std::string::npos ? std::string::npos : end - start));
        if (end == std::string::npos) {
            break;
        }
        start = end + 1;
    }

    if (tokens.size() < 2 || tokens[0] != "position" ||
        tokens[1] != "startpos") {
        return moves;
    }
    isStandardStart = true;

    for (std::size_t i = 2; i < tokens.size(); ++i) {
        if (tokens[i] == "moves") {
            for (++i; i < tokens.size(); ++i) {
                moves.push_back(tokens[i]);
            }
            break;
        }
    }
    return moves;
}

std::string legalMoveFromPerftLine(const std::string& line) {
    const auto colon = line.find(':');
    if (colon == std::string::npos) {
        return {};
    }
    const std::string move = line.substr(0, colon);
    return isUciMove(move) ? move : std::string{};
}

class Stockfish {
public:
    explicit Stockfish(const std::string& path) {
        int toEngine[2];
        int fromEngine[2];
        if (pipe(toEngine) != 0) {
            throw std::runtime_error(std::string("pipe failed: ") +
                                     std::strerror(errno));
        }
        if (pipe(fromEngine) != 0) {
            const int error = errno;
            close(toEngine[0]);
            close(toEngine[1]);
            throw std::runtime_error(std::string("pipe failed: ") +
                                     std::strerror(error));
        }

        pid_ = fork();
        if (pid_ < 0) {
            const int error = errno;
            close(toEngine[0]);
            close(toEngine[1]);
            close(fromEngine[0]);
            close(fromEngine[1]);
            throw std::runtime_error(std::string("fork failed: ") +
                                     std::strerror(error));
        }

        if (pid_ == 0) {
            close(toEngine[1]);
            close(fromEngine[0]);
            if (dup2(toEngine[0], STDIN_FILENO) < 0 ||
                dup2(fromEngine[1], STDOUT_FILENO) < 0) {
                _exit(126);
            }
            close(toEngine[0]);
            close(fromEngine[1]);
            char* const arguments[] = {
                const_cast<char*>(path.c_str()),
                nullptr,
            };
            execvp(arguments[0], arguments);
            dprintf(STDERR_FILENO, "copycat-bot: cannot execute Stockfish '%s': %s\n",
                    path.c_str(), std::strerror(errno));
            _exit(127);
        }

        close(toEngine[0]);
        close(fromEngine[1]);
        inputFd_ = toEngine[1];
        outputFd_ = fromEngine[0];
    }

    Stockfish(const Stockfish&) = delete;
    Stockfish& operator=(const Stockfish&) = delete;

    ~Stockfish() {
        if (inputFd_ >= 0) {
            close(inputFd_);
        }
        if (outputFd_ >= 0) {
            close(outputFd_);
        }
        if (pid_ > 0) {
            int status = 0;
            while (waitpid(pid_, &status, 0) < 0 && errno == EINTR) {
            }
        }
    }

    int outputFd() const { return outputFd_; }

    void send(const std::string& command) {
        std::string line = command + '\n';
        std::size_t written = 0;
        while (written < line.size()) {
            const ssize_t count =
                write(inputFd_, line.data() + written, line.size() - written);
            if (count < 0) {
                if (errno == EINTR) {
                    continue;
                }
                throw std::runtime_error(std::string("writing to Stockfish failed: ") +
                                         std::strerror(errno));
            }
            written += static_cast<std::size_t>(count);
        }
    }

    std::string readHandshakeLine() {
        for (;;) {
            const auto newline = outputBuffer_.find('\n');
            if (newline != std::string::npos) {
                std::string line = outputBuffer_.substr(0, newline);
                outputBuffer_.erase(0, newline + 1);
                if (!line.empty() && line.back() == '\r') {
                    line.pop_back();
                }
                return line;
            }

            char buffer[4096];
            const ssize_t count = read(outputFd_, buffer, sizeof(buffer));
            if (count == 0) {
                throw std::runtime_error("Stockfish exited during UCI startup");
            }
            if (count < 0) {
                if (errno == EINTR) {
                    continue;
                }
                throw std::runtime_error(std::string("reading Stockfish failed: ") +
                                         std::strerror(errno));
            }
            outputBuffer_.append(buffer, static_cast<std::size_t>(count));
        }
    }

private:
    pid_t pid_ = -1;
    int inputFd_ = -1;
    int outputFd_ = -1;
    std::string outputBuffer_;
};

struct PendingPerft {
    std::string candidate;
    std::string fallbackGo;
    std::vector<std::string> legalMoves;
};

void printUciHandshake(const std::vector<std::string>& lines) {
    for (const auto& line : lines) {
        if (startsWith(line, "id name ")) {
            std::cout << "id name Copycat-bot (Stockfish 19)\n";
        } else {
            std::cout << line << '\n';
        }
    }
    std::cout.flush();
}

void run(const std::string& stockfishPath) {
    Stockfish engine(stockfishPath);
    engine.send("uci");

    std::vector<std::string> handshake;
    for (;;) {
        std::string line = engine.readHandshakeLine();
        handshake.push_back(line);
        if (line == "uciok") {
            break;
        }
    }

    bool running = true;
    bool mirrorEnabled = true;
    bool standardStart = false;
    std::vector<std::string> moves;
    enum class EngineTask { None, Perft, Search };
    EngineTask task = EngineTask::None;
    PendingPerft perft;
    std::string engineBuffer;
    std::string inputBuffer;

    auto handleInput = [&](const std::string& line) {
        if (line == "uci") {
            printUciHandshake(handshake);
            return;
        }
        if (line == "ucinewgame") {
            mirrorEnabled = true;
            standardStart = false;
            moves.clear();
            engine.send(line);
            return;
        }
        if (startsWith(line, "position ")) {
            bool isStartPosition = false;
            moves = parseMoves(line, isStartPosition);
            standardStart = isStartPosition;
            if (!standardStart) {
                mirrorEnabled = false;
            }
            engine.send(line);
            return;
        }
        if (line == "quit") {
            engine.send(line);
            running = false;
            return;
        }
        if (startsWith(line, "go")) {
            bool supportsMirrorForGo = true;
            std::istringstream command(line);
            std::string token;
            while (command >> token) {
                if (token == "ponder" || token == "infinite" ||
                    token == "searchmoves" || token == "perft") {
                    supportsMirrorForGo = false;
                }
            }

            if (mirrorEnabled && standardStart && moves.empty() &&
                supportsMirrorForGo) {
                std::cout << "bestmove e2e4\n" << std::flush;
                return;
            }

            if (mirrorEnabled && standardStart && !moves.empty()) {
                const std::string candidate = mirrorMove(moves.back());
                if (supportsMirrorForGo && !candidate.empty()) {
                    perft = PendingPerft{candidate, line, {}};
                    task = EngineTask::Perft;
                    engine.send("go perft 1");
                    return;
                }
                if (candidate.empty()) {
                    mirrorEnabled = false;
                }
            }
            task = EngineTask::Search;
            engine.send(line);
            return;
        }
        engine.send(line);
    };

    auto handleEngineLine = [&](const std::string& line) {
        if (task == EngineTask::Perft) {
            if (startsWith(line, "Nodes searched:")) {
                const bool legal =
                    std::find(perft.legalMoves.begin(), perft.legalMoves.end(),
                              perft.candidate) != perft.legalMoves.end();
                if (legal) {
                    std::cout << "bestmove " << perft.candidate << '\n'
                              << std::flush;
                    task = EngineTask::None;
                } else {
                    mirrorEnabled = false;
                    task = EngineTask::Search;
                    engine.send(perft.fallbackGo);
                }
                return;
            }

            const std::string move = legalMoveFromPerftLine(line);
            if (!move.empty()) {
                perft.legalMoves.push_back(move);
            } else if (startsWith(line, "Unknown command")) {
                throw std::runtime_error("Stockfish does not support 'go perft 1'");
            }
            return;
        }

        std::cout << line << '\n' << std::flush;
        if (task == EngineTask::Search && startsWith(line, "bestmove ")) {
            task = EngineTask::None;
        }
    };

    while (running) {
        pollfd descriptors[2] = {
            {STDIN_FILENO, POLLIN, 0},
            {engine.outputFd(), POLLIN, 0},
        };
        const int ready = poll(descriptors, 2, -1);
        if (ready < 0) {
            if (errno == EINTR) {
                continue;
            }
            throw std::runtime_error(std::string("poll failed: ") +
                                     std::strerror(errno));
        }

        if (descriptors[0].revents & (POLLIN | POLLHUP)) {
            char buffer[4096];
            const ssize_t count = read(STDIN_FILENO, buffer, sizeof(buffer));
            if (count == 0) {
                engine.send("quit");
                running = false;
            } else if (count < 0) {
                if (errno != EINTR) {
                    throw std::runtime_error(std::string("reading UCI input failed: ") +
                                             std::strerror(errno));
                }
            } else {
                inputBuffer.append(buffer, static_cast<std::size_t>(count));
                for (;;) {
                    const auto newline = inputBuffer.find('\n');
                    if (newline == std::string::npos) {
                        break;
                    }
                    std::string line = inputBuffer.substr(0, newline);
                    inputBuffer.erase(0, newline + 1);
                    if (!line.empty() && line.back() == '\r') {
                        line.pop_back();
                    }
                    handleInput(line);
                    if (!running) {
                        break;
                    }
                }
            }
        }

        if (running && (descriptors[1].revents & (POLLIN | POLLHUP))) {
            char buffer[4096];
            const ssize_t count = read(engine.outputFd(), buffer, sizeof(buffer));
            if (count == 0) {
                throw std::runtime_error("Stockfish exited unexpectedly");
            }
            if (count < 0) {
                if (errno != EINTR) {
                    throw std::runtime_error(std::string("reading Stockfish failed: ") +
                                             std::strerror(errno));
                }
            } else {
                engineBuffer.append(buffer, static_cast<std::size_t>(count));
                for (;;) {
                    const auto newline = engineBuffer.find('\n');
                    if (newline == std::string::npos) {
                        break;
                    }
                    std::string line = engineBuffer.substr(0, newline);
                    engineBuffer.erase(0, newline + 1);
                    if (!line.empty() && line.back() == '\r') {
                        line.pop_back();
                    }
                    handleEngineLine(line);
                }
            }
        }
    }
}

std::string stockfishPathFromArgs(int argc, char** argv) {
    std::string path;
    if (const char* environmentPath = std::getenv("STOCKFISH_PATH")) {
        path = environmentPath;
    }

    for (int i = 1; i < argc; ++i) {
        const std::string argument = argv[i];
        if (argument == "--help" || argument == "-h") {
            std::cout << "Usage: copycat-bot [--stockfish PATH]\n"
                         "The engine path can also be set with STOCKFISH_PATH.\n";
            std::exit(0);
        }
        if (argument == "--stockfish" && i + 1 < argc) {
            path = argv[++i];
        } else {
            throw std::runtime_error("unknown or incomplete argument: " + argument);
        }
    }

    if (!path.empty()) {
        return path;
    }
    return access(COPYCAT_DEFAULT_STOCKFISH, X_OK) == 0
               ? COPYCAT_DEFAULT_STOCKFISH
               : "stockfish";
}

}  // namespace

int main(int argc, char** argv) {
    std::signal(SIGPIPE, SIG_IGN);
    try {
        run(stockfishPathFromArgs(argc, argv));
        return 0;
    } catch (const std::exception& error) {
        std::cerr << "copycat-bot: " << error.what() << '\n';
        return 1;
    }
}
