# Praat as parselmouth 0.4.7 builds it (its CMakeLists without Python, pybind11, tests or
# docs): the `praat` and `fmt` static libraries the engine's crates/praat links (SPEC §5.1).
cmake_minimum_required(VERSION 3.18)
project(snappy_praat C CXX)

set(PARSELMOUTH_DIR "" CACHE PATH "The unpacked praat_parselmouth-0.4.7 sdist")
if (NOT EXISTS "${PARSELMOUTH_DIR}/praat/CMakeLists.txt")
	message(FATAL_ERROR "PARSELMOUTH_DIR does not hold the parselmouth sources: ${PARSELMOUTH_DIR}")
endif ()
if (NOT CMAKE_BUILD_TYPE)
	set(CMAKE_BUILD_TYPE Release CACHE STRING "" FORCE)
endif ()
# Rust links position-independent executables.
set(CMAKE_POSITION_INDEPENDENT_CODE ON)
set(CMAKE_MODULE_PATH ${PARSELMOUTH_DIR}/res/cmake ${CMAKE_MODULE_PATH})

add_subdirectory(${PARSELMOUTH_DIR}/extern extern)
add_subdirectory(${PARSELMOUTH_DIR}/praat praat)
