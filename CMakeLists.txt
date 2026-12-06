cmake_minimum_required(VERSION 3.16)
project(copycat_bot LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

add_executable(copycat-bot src/main.cpp)
target_compile_options(copycat-bot PRIVATE -Wall -Wextra -Wpedantic)
target_compile_definitions(
    copycat-bot PRIVATE
    COPYCAT_DEFAULT_STOCKFISH="${CMAKE_CURRENT_SOURCE_DIR}/.tools/stockfish-19/stockfish"
)

include(CTest)
if(BUILD_TESTING)
    find_package(Python3 COMPONENTS Interpreter REQUIRED)
    add_executable(fake-stockfish tests/fake_stockfish.cpp)
    add_test(
        NAME mirror_protocol
        COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/test_mirror.py"
                "$<TARGET_FILE:copycat-bot>" "$<TARGET_FILE:fake-stockfish>"
    )
    add_test(
        NAME lichess_bot_policy
        COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/test_lichess_bot.py"
    )
    add_test(
        NAME lichess_game_integration
        COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/test_lichess_game.py"
                "$<TARGET_FILE:copycat-bot>" "$<TARGET_FILE:fake-stockfish>"
    )
endif()
