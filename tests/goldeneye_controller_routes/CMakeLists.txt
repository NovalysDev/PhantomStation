cmake_minimum_required(VERSION 3.20)
project(phantom_goldeneye_routes C)
set(CMAKE_C_STANDARD 11)
add_executable(goldeneye_routes routes.c)
target_compile_definitions(goldeneye_routes PRIVATE PHANTOM_GOLDENEYE_ROUTES_SOURCE="${PHANTOM_ROUTES_SOURCE}")
target_include_directories(goldeneye_routes PRIVATE "${PHANTOM_ROOT}/n64-engine/generique/SDL2/include/SDL2"
    "${PHANTOM_ROOT}/test-local/goldeneye-pc-pal/port/include")
target_link_libraries(goldeneye_routes PRIVATE "${PHANTOM_ROOT}/n64-engine/generique/SDL2/lib/libSDL2.dll.a")
add_custom_command(TARGET goldeneye_routes POST_BUILD COMMAND ${CMAKE_COMMAND} -E copy_if_different
    "${PHANTOM_ROOT}/n64-engine/generique/SDL2/bin/SDL2.dll" "$<TARGET_FILE_DIR:goldeneye_routes>/SDL2.dll")
