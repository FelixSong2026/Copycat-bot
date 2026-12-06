#include <iostream>
#include <sstream>
#include <string>
#include <vector>

int main() {
    std::string line;
    std::vector<std::string> moves;
    while (std::getline(std::cin, line)) {
        if (line == "uci") {
            std::cout << "id name Fake Stockfish 19\n"
                         "id author Copycat tests\n"
                         "uciok\n"
                      << std::flush;
        } else if (line == "isready") {
            std::cout << "readyok\n" << std::flush;
        } else if (line == "ucinewgame") {
            moves.clear();
        } else if (line.rfind("position startpos", 0) == 0) {
            moves.clear();
            std::istringstream position(line);
            std::string token;
            bool readMoves = false;
            while (position >> token) {
                if (token == "moves") {
                    readMoves = true;
                } else if (readMoves) {
                    moves.push_back(token);
                }
            }
        } else if (line == "go perft 1") {
            if (moves == std::vector<std::string>{"e2e4"}) {
                std::cout << "e7e5: 1\nd7d5: 1\n";
            } else if (moves == std::vector<std::string>{"e2e4", "e7e5"}) {
                std::cout << "a2a3: 1\n";
            } else if (moves == std::vector<std::string>{
                                   "e2e4", "e7e5", "d2d4", "c7c5"}) {
                std::cout << "c2c4: 1\n";
            } else {
                std::cout << "a2a3: 1\n";
            }
            std::cout << "Nodes searched: 1\n" << std::flush;
        } else if (line.rfind("go", 0) == 0) {
            std::cout << "bestmove b1c3\n" << std::flush;
        } else if (line == "quit") {
            return 0;
        }
    }
    return 0;
}
