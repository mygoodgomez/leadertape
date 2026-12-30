#!/bin/bash
# Optional on minimal Debian 13 amd64 images with ffmpeg, GStreamer and ALSA already installed.
# Keep apt's signed package index, downloaded .debs and extracted files outside the system directories.
set -euo pipefail
. /etc/os-release
if [ "$ID" != debian ] || [ "$VERSION_ID" != 13 ] || [ "$(dpkg --print-architecture)" != amd64 ]; then
  echo "This helper is for Debian 13 amd64. See docs/checks.md for other hosts." >&2
  exit 1
fi
dir=${LEADERTAPE_CHECKS_DIR:-${XDG_STATE_HOME:-$HOME/.local/state}/leadertape-checks}
mkdir -p "$dir"
work=$(mktemp -d "$dir/apt.XXXXXX")
trap 'rm -rf "$work"' EXIT
cd "$work"
mkdir -p empty lists/partial archives/partial
echo 'deb [signed-by=/usr/share/keyrings/debian-archive-keyring.gpg] https://deb.debian.org/debian trixie main' > sources.list
export APT_CONFIG=$PWD/apt.conf
cat > "$APT_CONFIG" <<CONF
Dir::Etc::parts "$PWD/empty";
Dir::Etc::sourcelist "$PWD/sources.list";
Dir::Etc::sourceparts "$PWD/empty";
Dir::State::lists "$PWD/lists";
Dir::Cache "$PWD";
Dir::Cache::archives "$PWD/archives";
Acquire::Languages "none";
CONF
apt-get update
apt-get download libportaudio2 portaudio19-dev libxml2-utils libcairo-script-interpreter2 libcloudproviders0 libgles2 libgraphene-1.0-0 \
    libgtk-4-1 libgtk-4-common libharfbuzz-icu0 libhidapi-hidraw0 libhyphen0 liblzo2-2 libmanette-0.2-0
for file in *.deb; do dpkg-deb -x "$file" ../debian; done
echo "Libraries unpacked. Run ./checks.sh --setup to verify them."
