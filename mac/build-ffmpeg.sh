#!/bin/bash
# ffmpeg and ffprobe for the app (docs/mac-app.md, “The bundle”), built from source at pinned versions:
#
# - sharing one copy of ffmpeg's libraries (libavcodec and the rest), in lib/ beside bin/: they load macOS's own
#   libraries and these, each found by where it is from the file that loads it, so the two folders can go anywhere
#   together (mac/check-ffmpeg.sh sees that). LAME, soxr and dav1d are inside ffmpeg's own (static);
# - LGPL: never --enable-gpl, never --enable-nonfree (the app couldn't be given out at all with that);
# - with LAME (MP3s), soxr (the resampler Leadertape asks for when it's there: audio.resampler) and dav1d (AVIF
#   covers), and all of ffmpeg's own decoders of sound, its readers of files (demuxers) and its filters: people drop
#   all kinds of files, and a filter Leadertape comes to use must not be missing only here;
# - without what Leadertape never asks for (issue #154): decoders of video but for the pictures a cover comes in
#   (PICTURES), encoders and writers of files (muxers) but for ENCODERS and MUXERS, devices, the network, and decoding
#   by the graphics hardware. A video still gives its sound. mac/check-ffmpeg.sh sees that what the engine asks for is
#   here;
# - no ffplay, no docs; Apple silicon, the macOS in MACOS (mac/build.sh gives it; 14.0 by itself) and later.
#
#   mac/build-ffmpeg.sh           # prints the folder holding bin/ffmpeg, bin/ffprobe and lib/
#   mac/build-ffmpeg.sh sources   # prints the source archives it builds from, one a line
#
# Built once, then kept in mac/.cache (git-ignored), under a name made from the versions and this script, so a
# change to either builds afresh. Each source is checked against the checksum written here (the same as Homebrew's
# formula for that version). The build tools (cmake, meson, ninja, pkg-config) come from PyPI into mac/.cache/tools,
# each the very file named in TOOLS, checked by its hash (as mac/requirements.lock pins Leadertape's own): they build
# the ffmpeg that ships in the app. None of them needs anything else. A file whose hash isn't the one written here
# stops the build, saying which. Made with the Python in BUILD_PYTHON (mac/build.sh gives it its own), or else python3
# if it's 3.10 or newer: nothing to install first but the Command Line Tools.
#
# `sources` fetches each source archive into .cache/src if it isn't there, checks it the same way, and prints its path:
# mac/release.sh puts them beside each release, as the LGPL asks of whoever hands out what's built from them (issue
# #15). Nothing is built.

set -euo pipefail
cd "$(dirname "$0")"

FFMPEG=9.1        FFMPEG_SHA=1a4d394ae63d190a526cd052eb4415c156b5c5e2df37efab41a7de0b8fde2433
LAME=4.1          LAME_SHA=9e429838b6f7d222c1c8b13aba22adf51a3dbb5e85ef835a1a9dc3d17967bb11
SOXR=0.1.3        SOXR_SHA=b111c15fdc8c029989330ff559184198c161100a59312f5dc19ddeb9b5a15889
DAV1D=1.5.5       DAV1D_SHA=afc5378daba30eafd11d7b4f0ec863270d7b175f38393a2e1e0ff76f3a45c8b9
# Each tool's wheel for Apple silicon: to move one on, `pip install --dry-run --only-binary=:all: --report` names the
# file and its sha256.
TOOLS="cmake==4.5.1 --hash=sha256:0186dbbe478778bf84be5285ae3ed7efdf16cd7956aa10b150b52d3d3846c853    # cmake-4.5.1-py3-none-macosx_10_10_universal2.whl
meson==1.12.1 --hash=sha256:930bc7542cbd9f57009e182fd014eba48cf1a0180a7b9006d2d32d8f168d8b02    # meson-1.12.1-py3-none-any.whl
ninja==1.13.2 --hash=sha256:fd82e26c0706ad4ab88e5fdd26f3fab0a987a90f810160f6c322e752c6af298b    # ninja-1.13.2-py3-none-macosx_10_9_universal2.whl
pkgconf==3.0.7.post0 --hash=sha256:47cbf6889d84297b9a4e1741ae016daa4e198f3ec8bab7ce74554cc50b77cce4    # pkgconf-3.0.7.post0-py3-none-macosx_11_0_arm64.whl"
# The pictures a cover can come in, by ffmpeg's names for their decoders: every kind of picture file it knows, HEIC
# (hevc), AVIF (libdav1d) and WebP (made of vp8) among them. wrapped_avframe is how ffmpeg's own test pictures come.
PICTURES="alias_pix apng bmp brender_pix cri dds dpx exr fits gem gif hdr hevc jpeg2000 jpegls libdav1d mjpeg pam pbm
  pcx pfm pgm pgmyuv pgx phm photocd pictor png ppm psd ptx qdraw qoi rw2 sgi sunrast targa tiff vbn vp8 wbmp webp
  webp_anim wrapped_avframe xbm xface xpm xwd"
# What Leadertape writes: the formats it makes (output.FORMATS), its working files, covers, and a recording's samples'
# checksum (md5, of 32-bit PCM too). And, for its tests, which GitHub runs with this ffmpeg: raw 32-bit PCM, and the TIFFs,
# GIFs and BMPs they try as covers.
ENCODERS="alac flac libmp3lame mjpeg pcm_f32le pcm_s16be pcm_s16le pcm_s24be pcm_s24le png  bmp gif pcm_s32le tiff"
MUXERS="aiff flac image2 ipod md5 mp3 null pcm_f32le wav  gif pcm_s16le pcm_s32le"
JOBS=${JOBS:-$(sysctl -n hw.ncpu)}

MACOS=${MACOS:-14.0}
export MACOSX_DEPLOYMENT_TARGET=$MACOS
export PKG_CONFIG_LIBDIR=/nonexistent PKG_CONFIG_PATH=   # nothing from Homebrew finds its way in

fetch() {        # fetch NAME URL SHA256: into .cache/src, checked
  local file=.cache/src/$1
  mkdir -p .cache/src
  if [ ! -f "$file" ]; then
    curl -fsSL -o "$file.part" "$2"
    mv "$file.part" "$file"
  fi
  local got
  got=$(shasum -a 256 "$file" | cut -d' ' -f1)
  if [ "$got" != "$3" ]; then
    echo "$1: checksum $got, not $3" >&2
    rm -f "$file"
    exit 1
  fi
  echo "$PWD/$file"
}
# Each source archive: fetched, checked, and its path printed.
lame_source() { fetch lame-$LAME.tar.gz https://downloads.sourceforge.net/project/lame/lame/$LAME/lame-$LAME.tar.gz $LAME_SHA; }
soxr_source() { fetch soxr-$SOXR-Source.tar.xz https://downloads.sourceforge.net/project/soxr/soxr-$SOXR-Source.tar.xz $SOXR_SHA; }
dav1d_source() { fetch dav1d-$DAV1D.tar.bz2 https://code.videolan.org/videolan/dav1d/-/archive/$DAV1D/dav1d-$DAV1D.tar.bz2 $DAV1D_SHA; }
ffmpeg_source() { fetch ffmpeg-$FFMPEG.tar.xz https://ffmpeg.org/releases/ffmpeg-$FFMPEG.tar.xz $FFMPEG_SHA; }
if [ "${1:-}" = sources ]; then
  ffmpeg_source; lame_source; soxr_source; dav1d_source
  exit
fi

key=$( (cat "$0"; echo "$MACOS") | shasum -a 256 | cut -c1-10)
OUT=$PWD/.cache/ffmpeg-$FFMPEG-$key
if [ -x "$OUT/bin/ffmpeg" ] && [ -x "$OUT/bin/ffprobe" ] && [ -d "$OUT/licences" ]; then   # (licences: made last, once the rest is checked)
  echo "$OUT"
  exit
fi

log() { printf '== %s\n' "$*" >&2; }
started=$(date +%s)

log "build tools: $(sed 's/ .*//' <<< "$TOOLS" | tr '\n' ' ')"
# Installed again unless .cache/tools holds just these, checked, and still works (a folder moved breaks its venv).
if [ "$(cat .cache/tools/pinned 2>/dev/null)" != "$TOOLS" ] || ! .cache/tools/bin/python3 -c '' 2>/dev/null; then
  PY=${BUILD_PYTHON:-$(command -v python3 || true)}
  if [ -z "$PY" ] || ! "$PY" -c 'import sys; sys.exit(sys.version_info < (3, 10))'; then
    echo "The build tools need Python 3.10 or newer: set BUILD_PYTHON, or run mac/build.sh, which gives its own." >&2
    exit 1
  fi
  rm -rf .cache/tools
  "$PY" -m venv .cache/tools
  printf '%s\n' "$TOOLS" > .cache/tools/requirements.txt
  # --no-deps: none of them needs anything, and anything else would come unchecked.
  if ! .cache/tools/bin/pip install -q --disable-pip-version-check --only-binary=:all: --no-deps --require-hashes \
         -r .cache/tools/requirements.txt >&2; then
    rm -rf .cache/tools
    echo "ffmpeg's build tools couldn't be installed as pinned in mac/build-ffmpeg.sh (TOOLS). If pip says a file" \
         "doesn't match its hash (above, with the file's name), what PyPI has isn't what was pinned: nothing's built." >&2
    exit 1
  fi
  printf '%s' "$TOOLS" > .cache/tools/pinned
fi
export PATH=$PWD/.cache/tools/bin:/usr/bin:/bin:/usr/sbin:/sbin

work=$PWD/.cache/ffmpeg-work
rm -rf "$work" "$OUT"
mkdir -p "$work"
DEPS=$work/deps
CFLAGS="-O2 -mmacosx-version-min=$MACOS"

log "LAME $LAME"
tar -xzf "$(lame_source)" -C "$work"
(cd "$work/lame-$LAME" &&
  # (Its decoder needs libmpg123: ffmpeg decodes MP3s itself.) LAME still calls undeclared legacy ID3 functions, which don't compile as C23 (as Homebrew's formula says).
  ac_cv_prog_cc_c23=no CFLAGS="$CFLAGS -Wno-implicit-function-declaration" \
    ./configure -q --prefix="$DEPS" --disable-shared --enable-static --disable-frontend --disable-decoder --disable-dependency-tracking \
                --disable-debug >&2 &&
  make -s -j"$JOBS" >&2 && make -s install >&2)

log "soxr $SOXR"
tar -xJf "$(soxr_source)" -C "$work"
(cd "$work/soxr-$SOXR-Source" &&
  cmake -S . -B build -Wno-dev -DCMAKE_POLICY_VERSION_MINIMUM=3.5 -DCMAKE_BUILD_TYPE=Release \
        -DCMAKE_INSTALL_PREFIX="$DEPS" -DCMAKE_OSX_DEPLOYMENT_TARGET=$MACOS -DBUILD_SHARED_LIBS=OFF \
        -DBUILD_TESTS=OFF -DBUILD_EXAMPLES=OFF -DWITH_LSR_BINDINGS=OFF -DWITH_OPENMP=OFF >&2 &&
  cmake --build build -j "$JOBS" >&2 && cmake --install build >&2)

log "dav1d $DAV1D"
tar -xjf "$(dav1d_source)" -C "$work"
(cd "$work/dav1d-$DAV1D" &&
  meson setup build --prefix="$DEPS" --libdir=lib --buildtype=release --default-library=static \
        -Denable_tools=false -Denable_tests=false -Dc_args="-mmacosx-version-min=$MACOS" >&2 &&
  meson compile -C build >&2 && meson install -C build >&2)

log "ffmpeg $FFMPEG"
tar -xJf "$(ffmpeg_source)" -C "$work"
# Its decoders of video, by their type in its source, but for PICTURES: named so, any other decoder stays, those of
# sound all of them, those a later ffmpeg brings too.
video=$(python3 -I - "$work/ffmpeg-$FFMPEG/libavcodec" $PICTURES <<'PY'
import pathlib, re, sys
video = {name for f in pathlib.Path(sys.argv[1]).rglob("*.c")
         for name, body in re.findall(r"^const FFCodec ff_(\w+)_decoder = \{(.*?)^\};", f.read_text("utf-8", "replace"),
                                      re.M | re.S)
         if re.search(r"\.p\.type\s*=\s*AVMEDIA_TYPE_VIDEO\b", body)}
print(",".join(sorted(video - set(sys.argv[2:]))))
PY
)
commas() { tr -s ' \n' ',' <<<"$*" | sed 's/,$//'; }
# Each library's name, which is how the programs and the other libraries load it, is where it is from bin/ and from
# lib/ alike.
(cd "$work/ffmpeg-$FFMPEG" &&
  PKG_CONFIG_LIBDIR=$DEPS/lib/pkgconfig ./configure --prefix="$OUT" \
    --pkg-config=pkg-config --pkg-config-flags=--static \
    --disable-autodetect --enable-audiotoolbox --enable-videotoolbox --enable-zlib --enable-bzlib --enable-iconv \
    --enable-libmp3lame --enable-libsoxr --enable-libdav1d \
    --disable-decoder="$video" --disable-encoders --enable-encoder="$(commas $ENCODERS)" \
    --disable-muxers --enable-muxer="$(commas $MUXERS)" --disable-devices --enable-indev=lavfi \
    --disable-network --disable-hwaccels \
    --disable-ffplay --disable-doc --disable-debug --enable-shared --disable-static \
    --install-name-dir=@loader_path/../lib \
    --extra-cflags="-I$DEPS/include $CFLAGS" --extra-ldflags="-L$DEPS/lib -mmacosx-version-min=$MACOS" \
    --extra-libs=-liconv >&2 &&
  # One that needs another that's been left out is left out too, and configure doesn't say so.
  for c in $(printf '%s_decoder ' $PICTURES; printf '%s_encoder ' $ENCODERS; printf '%s_muxer ' $MUXERS); do
    grep -q "^#define CONFIG_$(tr '[:lower:]' '[:upper:]' <<<"$c") 1$" config_components.h ||
      { echo "ffmpeg would be built without its $c, which mac/build-ffmpeg.sh asks for" >&2; exit 1; }
  done &&
  # `ffmpeg -buildconf` repeats the configure line: without the folders it was built in, which name this Mac's user.
  sed -i '' -e "s|$DEPS|DEPS|g" -e "s|$OUT|PREFIX|g" config.h &&
  make -s -j"$JOBS" >&2 && make -s install >&2)

# Each library once, as the file its name says (libavcodec.63.dylib): make installs it under its whole version, with
# links to that by the shorter names, which a copy could turn into more of the same library.
mkdir "$work/lib"
for f in "$OUT"/lib/*.dylib; do
  [ -L "$f" ] || cp "$f" "$work/lib/$(basename "$(otool -D "$f" | tail -1)")"
done
rm -rf "$OUT/include" "$OUT/lib" "$OUT/share"
mv "$work/lib" "$OUT/lib"
# They load macOS's own libraries and these, start, and are under the LGPL; and nothing in them names the folder they
# were built in, which names this Mac's user.
"$PWD/check-ffmpeg.sh" "$OUT" >&2
if grep -rlF "$PWD/.cache" "$OUT" >&2; then
  echo "these name the folder they were built in" >&2
  exit 1
fi
mkdir -p "$OUT/licences"
cp "$work/ffmpeg-$FFMPEG/LICENSE.md" "$OUT/licences/ffmpeg-LICENSE.md"
cp "$work/ffmpeg-$FFMPEG/COPYING.LGPLv2.1" "$OUT/licences/ffmpeg-COPYING.LGPLv2.1"
cp "$work/lame-$LAME/COPYING" "$OUT/licences/lame-COPYING"
cp "$work/soxr-$SOXR-Source/LICENCE" "$OUT/licences/soxr-LICENCE"
cp "$work/dav1d-$DAV1D/COPYING" "$OUT/licences/dav1d-COPYING"
rm -rf "$work"
log "ffmpeg built in $(( $(date +%s) - started )) s"
echo "$OUT"
