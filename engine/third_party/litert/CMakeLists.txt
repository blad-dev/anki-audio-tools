# LiteRT 2.1.5's interpreter (TensorFlow Lite) and its C API as one static library, for DPDFNet (crates/neural).
# The original's `dpdfnet` program ran the same version from the ai-edge-litert wheel (SPEC D6).
cmake_minimum_required(VERSION 3.16)
project(snappy-litert C CXX)

set(LITERT_DIR "" CACHE PATH "LiteRT's sources")
set(CMAKE_CXX_STANDARD 20)
set(CMAKE_POSITION_INDEPENDENT_CODE ON)
set(BUILD_SHARED_LIBS OFF)
set(TFLITE_ENABLE_GPU OFF CACHE BOOL "")
set(TFLITE_ENABLE_NNAPI OFF CACHE BOOL "")
set(TFLITE_ENABLE_EXTERNAL_DELEGATE OFF CACHE BOOL "")
set(XNNPACK_BUILD_TESTS OFF CACHE BOOL "")
set(XNNPACK_BUILD_BENCHMARKS OFF CACHE BOOL "")

add_subdirectory("${LITERT_DIR}/tflite" tflite EXCLUDE_FROM_ALL)

add_library(litert_c STATIC
  "${LITERT_DIR}/tflite/core/c/c_api.cc"
  "${LITERT_DIR}/tflite/core/c/c_api_experimental.cc"
  "${LITERT_DIR}/tflite/core/c/common.cc"
  "${LITERT_DIR}/tflite/core/c/operator.cc")
target_link_libraries(litert_c tensorflow-lite)
