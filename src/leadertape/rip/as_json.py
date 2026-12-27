"""Dataclasses as JSON and back, as a plan (plan.py) and a make's finished tracks (finished.py) are saved: a field's type
says what to make of what's read. A field that isn't there has its default."""

import dataclasses
import types
import typing
from pathlib import Path


def dump(v):
    if dataclasses.is_dataclass(v) and not isinstance(v, type):
        return {f.name: dump(getattr(v, f.name)) for f in dataclasses.fields(v)}
    if isinstance(v, Path):
        return str(v)
    if isinstance(v, dict):
        return {str(k): dump(x) for k, x in v.items()}
    if isinstance(v, (set, frozenset)):
        return sorted(dump(x) for x in v)
    if isinstance(v, (list, tuple)):
        return [dump(x) for x in v]
    if hasattr(v, "dtype"):         # numpy's, so it's loaded: an array isn't saved, and a number is as Python's own
        import numpy as np
        return None if isinstance(v, np.ndarray) else v.item()
    return v


def load(tp, v):
    if v is None:
        return None
    origin, args = typing.get_origin(tp), typing.get_args(tp)
    if origin in (typing.Union, types.UnionType):
        real = [a for a in args if a is not type(None)]
        return load(real[0], v) if len(real) == 1 else v
    if origin is list:
        return [load(args[0], x) for x in v]
    if origin in (set, frozenset):
        return set(load(args[0], x) for x in v)
    if origin is tuple:
        return tuple(load(args[min(i, len(args) - 1)], x) for i, x in enumerate(v))
    if origin is dict:
        kt, vt = args
        return {(int(k) if kt is int else float(k) if kt is float else k): load(vt, x) for k, x in v.items()}
    if tp is Path:
        return Path(v)
    if dataclasses.is_dataclass(tp):
        hints = typing.get_type_hints(tp)
        return tp(**{f.name: load(hints[f.name], v[f.name])
                     for f in dataclasses.fields(tp) if f.init and f.name in v})
    if tp is float and isinstance(v, int):
        return float(v)
    return v
