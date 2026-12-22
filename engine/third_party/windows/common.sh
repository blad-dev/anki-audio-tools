# shellcheck shell=bash
# The Windows builds of what the engine links, with MSVC and the static C runtime: from the same pinned sources
# (sources.lock), into the same places (engine/third_party/build/x86_64-windows/) as the Linux and macOS scripts.
#
# What {ffmpeg,praat,litert,sherpa}.sh share (sourced, not run). They run in MSYS2 with MSVC's environment
# (vcvars64.bat) and need cmake, ninja, nasm, make, pkgconf and git there.
#
# LiteRT and sherpa-onnx become DLLs that ship beside the engine: on Linux and macOS the symbols they both have are hidden
# inside one object each, which no Windows linker can do.
set -euo pipefail

export TARGET="x86_64-windows"
# shellcheck source=../common.sh
source "$(dirname "${BASH_SOURCE[0]}")/../common.sh"
WINDOWS="$HERE/windows"
PATH="$(dirname "$(command -v cl)"):$PATH"  # MSYS2 has a `link` of its own
mkdir -p "$WORK"

native() { cygpath -m "$1"; }
STATIC=(-G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_C_COMPILER=cl -DCMAKE_CXX_COMPILER=cl -DBUILD_SHARED_LIBS=OFF
  -DCMAKE_MSVC_RUNTIME_LIBRARY=MultiThreaded -DCMAKE_POLICY_DEFAULT_CMP0091=NEW -DCMAKE_POLICY_VERSION_MINIMUM=3.5)

quiet() { # log command...: its output only if it fails
  local log="$1"; shift
  "$@" >"$log" 2>&1 || { tail -n 60 "$log" >&2; exit 1; }
}

cmake_install() { # name source prefix options...
  local name="$1" source="$2" prefix="$3"; shift 3
  quiet "$WORK/$name-configure.log" cmake -S "$(native "$source")" -B "$(native "$WORK/cmake/$name")" "${STATIC[@]}" \
    -DCMAKE_INSTALL_PREFIX="$(native "$prefix")" -DCMAKE_PREFIX_PATH="$(native "$prefix")" "$@"
  quiet "$WORK/$name-build.log" cmake --build "$(native "$WORK/cmake/$name")" -j "$(jobs)" --target install
}

dll() { # name exports.txt out archives...: a DLL with those functions, and its import library
  local name="$1" exports="$2" out="$3"; shift 3
  { echo "LIBRARY $name"; echo EXPORTS; tr -d '\r' <"$exports"; } >"$out/$name.def"
  printf '"%s"\n' "$@" >"$out/$name.rsp"
  quiet "$out/$name-link.log" link -NOLOGO -DLL -OPT:REF -OPT:ICF -DEF:"$(native "$out/$name.def")" \
    -OUT:"$(native "$out/lib/$name.dll")" -IMPLIB:"$(native "$out/lib/$name.lib")" @"$(native "$out/$name.rsp")" \
    advapi32.lib shell32.lib ole32.lib user32.lib shlwapi.lib setupapi.lib dbghelp.lib bcrypt.lib
}
