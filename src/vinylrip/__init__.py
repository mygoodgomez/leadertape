"""Split a vinyl recording into tagged files: MP3s, or lossless AIFF, WAV, FLAC or ALAC."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("vinylrip")
except PackageNotFoundError:          # run from a checkout that isn't installed
    __version__ = "0"


class VinylripError(Exception):
    """An error with a message meant for the user."""
