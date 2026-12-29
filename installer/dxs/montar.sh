#!/bin/sh
# Builds "DXS Jarvis.exe" from Linux. Needs g++-mingw-w64-x86-64. `./montar.sh teste` makes the build used by tests.
set -e
cd "$(dirname "$0")"
out="../../DXS Jarvis.exe"; flags=""
[ "$1" = "teste" ] && out="/tmp/dxs-instalador-teste.exe" && flags="-DTESTE"
build=$(mktemp -d)
x86_64-w64-mingw32-windres --codepage=65001 instalador.rc -O coff -o "$build/rc.o"
x86_64-w64-mingw32-gcc -O2 -DMINIZ_NO_STDIO -DMINIZ_NO_TIME -c miniz.c -o "$build/miniz.o"
x86_64-w64-mingw32-g++ -std=c++17 -O2 -Wall -Wextra -Wno-missing-field-initializers -Wno-cast-function-type -DUNICODE -D_UNICODE -DMINIZ_NO_STDIO -DMINIZ_NO_TIME $flags -municode -mwindows -static -s \
  -Wl,--no-insert-timestamp instalador.cpp "$build/miniz.o" "$build/rc.o" -o "$out" \
  -lgdiplus -lgdi32 -lwininet -lshell32 -lole32 -luuid -lshlwapi
rm -r "$build"
ls -l "$out"
