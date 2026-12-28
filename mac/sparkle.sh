#!/bin/bash
# Sparkle 2, the library Leadertape updates itself with (docs/releasing.md, “Updates”): its release, pinned and checked
# by its hash, unpacked into mac/.cache/sparkle. Fetched over plain HTTPS by curl, never by git or swift-package, so
# nothing asks for the keychain (fetched by Swift Package Manager, it had swift-package ask for a saved GitHub login).
#
#   mac/sparkle.sh                    # fetches it if it isn't there yet, and prints that folder: Sparkle.xcframework
#                                     # (the Swift package's binary target), bin/sign_update, bin/generate_keys
#   mac/sparkle.sh test-key           # the throwaway key (below), made if there's none yet: prints its file
#   mac/sparkle.sh public-key FILE    # the public half of the private key in FILE, as SUPublicEDKey wants it
#
# Updates are signed with an EdDSA (Ed25519) key. The real one, the release key, was made once with Sparkle's generate_keys: its
# private half kept in the login keychain (and a copy in the password manager), its public half committed in
# mac/sparkle-public-key.txt (docs/releasing.md, “What the Mac needs, once”). This script never touches the keychain.
#
# The throwaway key, for builds before the real key exists and for the tests (mac/check.sh, tests/test_release.py), is
# mac/.cache/sparkle-test-key: a random Ed25519 private key (its 32-byte seed, in base64, as Sparkle's tools read a key
# from a file), made here without the keychain. Never for a release: mac/release.sh refuses a release without the real
# public key.
#
# The release's archive has Sparkle.framework, not the .xcframework a Swift package's binary target needs: the folder
# around it is written here, as Sparkle's own package for SwiftPM has it.

set -euo pipefail
MAC=$(cd "$(dirname "$0")" && pwd)
SPARKLE=2.11.0
SPARKLE_SHA=34940e60a4f8a0b1c3bcbb8a6ecc15a0708b55d0b667e9a3bfc732df354bb89e     # Sparkle-2.11.0.tar.xz, 13 Dec 2026
DIR=$MAC/.cache/sparkle
TEST_KEY=$MAC/.cache/sparkle-test-key

public_key() {   # public_key FILE: Ed25519's public key from the seed in FILE (RFC 8032, 5.1.5), in base64
  /usr/bin/python3 -I - "$1" <<'PY'
import base64, hashlib, sys
seed = base64.b64decode(open(sys.argv[1]).read().strip())
if len(seed) == 64:                 # a key that carries its public half after its seed
    seed = seed[:32]
if len(seed) != 32:
    sys.exit(f"{sys.argv[1]} isn't an Ed25519 private key (a 32-byte seed, in base64)")
p = 2**255 - 19
d = -121665 * pow(121666, p - 2, p) % p
def add(P, Q):
    A, B = (P[1] - P[0]) * (Q[1] - Q[0]) % p, (P[1] + P[0]) * (Q[1] + Q[0]) % p
    C, D = 2 * P[3] * Q[3] * d % p, 2 * P[2] * Q[2] % p
    E, F, G, H = B - A, D - C, D + C, B + A
    return (E * F % p, G * H % p, F * G % p, E * H % p)
def mul(s, P):
    Q = (0, 1, 1, 0)
    while s:
        if s & 1:
            Q = add(Q, P)
        P, s = add(P, P), s >> 1
    return Q
y = 4 * pow(5, p - 2, p) % p
x2 = (y * y - 1) * pow(d * y * y + 1, p - 2, p) % p
x = pow(x2, (p + 3) // 8, p)
if (x * x - x2) % p:
    x = x * pow(2, (p - 1) // 4, p) % p
if x & 1:
    x = p - x
h = hashlib.sha512(seed).digest()
a = (int.from_bytes(h[:32], "little") & ((1 << 254) - 8)) | (1 << 254)
X, Y, Z, _ = mul(a, (x, y, 1, x * y % p))
zi = pow(Z, p - 2, p)
print(base64.b64encode(((Y * zi % p) | ((X * zi % p) & 1) << 255).to_bytes(32, "little")).decode())
PY
}

# alone WHAT: runs this script again for `fetch` or `make-key`, with nobody else at either in the same mac/.cache: the
# tests ask for both from several processes at once. One that waited finds it done.
alone() {
  mkdir -p "$MAC/.cache"
  lockf -k "$MAC/.cache/sparkle.lock" "$MAC/sparkle.sh" "$1"
}
fetched() { [ "$(cat "$DIR/.release" 2>/dev/null)" = "$SPARKLE $SPARKLE_SHA" ]; }

case "${1:-}" in
  test-key)
    [ -s "$TEST_KEY" ] || alone make-key
    echo "$TEST_KEY"
    exit
    ;;
  make-key)            # (by `alone`)
    [ -s "$TEST_KEY" ] ||
      (umask 077 && head -c 32 /dev/urandom | base64 > "$TEST_KEY.part" && mv "$TEST_KEY.part" "$TEST_KEY")
    exit
    ;;
  public-key)
    [ $# -eq 2 ] && [ -f "$2" ] || { echo "usage: mac/sparkle.sh public-key FILE" >&2; exit 2; }
    public_key "$2"
    exit
    ;;
  "")
    fetched || alone fetch
    echo "$DIR"
    exit
    ;;
  fetch) ;;            # (by `alone`: the rest)
  *) echo "usage: mac/sparkle.sh [test-key | public-key FILE]" >&2; exit 2 ;;
esac

if ! fetched; then
  archive=$MAC/.cache/src/Sparkle-$SPARKLE.tar.xz
  mkdir -p "$MAC/.cache/src"
  if [ ! -f "$archive" ]; then
    curl -fsSL -o "$archive.part" "https://github.com/sparkle-project/Sparkle/releases/download/$SPARKLE/Sparkle-$SPARKLE.tar.xz"
    mv "$archive.part" "$archive"
  fi
  got=$(shasum -a 256 "$archive" | cut -d' ' -f1)
  if [ "$got" != "$SPARKLE_SHA" ]; then
    echo "Sparkle-$SPARKLE.tar.xz: checksum $got, not $SPARKLE_SHA" >&2
    rm -f "$archive"
    exit 1
  fi
  rm -rf "$DIR" "$DIR.part"
  mkdir -p "$DIR.part/Sparkle.xcframework/macos-arm64_x86_64"
  tar -xJf "$archive" -C "$DIR.part" bin/sign_update bin/generate_keys Sparkle.framework LICENSE
  mv "$DIR.part/Sparkle.framework" "$DIR.part/Sparkle.xcframework/macos-arm64_x86_64/"
  cat > "$DIR.part/Sparkle.xcframework/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
	<key>AvailableLibraries</key>
	<array>
		<dict>
			<key>BinaryPath</key>
			<string>Sparkle.framework/Versions/B/Sparkle</string>
			<key>LibraryIdentifier</key>
			<string>macos-arm64_x86_64</string>
			<key>LibraryPath</key>
			<string>Sparkle.framework</string>
			<key>SupportedArchitectures</key>
			<array>
				<string>arm64</string>
				<string>x86_64</string>
			</array>
			<key>SupportedPlatform</key>
			<string>macos</string>
		</dict>
	</array>
	<key>CFBundlePackageType</key>
	<string>XFWK</string>
	<key>XCFrameworkFormatVersion</key>
	<string>1.0</string>
</dict>
</plist>
PLIST
  echo "$SPARKLE $SPARKLE_SHA" > "$DIR.part/.release"
  mv "$DIR.part" "$DIR"
fi
