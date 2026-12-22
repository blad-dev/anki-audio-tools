# LAME 3.100's encoder library for MSVC: its own build for it is an nmake file that knows nothing of x64.
cmake_minimum_required(VERSION 3.18)
project(snappy_lame C)

set(LAME_DIR "" CACHE PATH "The unpacked lame-3.100")
configure_file("${LAME_DIR}/configMS.h" "${CMAKE_CURRENT_BINARY_DIR}/config.h" COPYONLY)
file(GLOB SOURCES "${LAME_DIR}/libmp3lame/*.c")
add_library(mp3lame STATIC ${SOURCES} "${LAME_DIR}/libmp3lame/vector/xmm_quantize_sub.c")
target_include_directories(mp3lame PRIVATE "${CMAKE_CURRENT_BINARY_DIR}" "${LAME_DIR}/include" "${LAME_DIR}/libmp3lame"
  "${LAME_DIR}/mpglib")
# TAKEHIRO_IEEE754_HACK as configure sets it on x86: the same rounding, so the same MP3s as on Linux
target_compile_definitions(mp3lame PRIVATE HAVE_CONFIG_H TAKEHIRO_IEEE754_HACK _CRT_SECURE_NO_WARNINGS)
install(TARGETS mp3lame ARCHIVE DESTINATION lib)
install(FILES "${LAME_DIR}/include/lame.h" DESTINATION include/lame)
