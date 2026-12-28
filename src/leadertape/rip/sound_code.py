"""The way in to the code that works on the sound, for what's loaded without it: a plan, the server, the command line.

numpy, scipy and the modules built on them take about 0.4 s to load, and seconds the first time after the Mac starts,
so they're loaded when there's sound to work on: to ID tracks, make files, draw a waveform or play a stretch. What
needs one of these modules imports it from here, inside the function that uses it:

    from .sound_code import track_edges

The first to ask loads them all, and anyone who asks meanwhile, in another thread, waits for it to finish (Python lets
one thread at a time import a module). Not each by itself: parts of scipy import each other, so two threads that came in
by different parts could find one half made. The types are in sound_types.py, for anything to import at its top.
"""

from ..capture import rig  # noqa: F401
from ..sound import audio, levels, speed, track_edges, wow  # noqa: F401
from ..sound.cleanup import clean, clicks, crackle, hiss, limiter  # noqa: F401
from . import fitting, making, mixes, pipeline, preview, recording_cache, waveform  # noqa: F401
