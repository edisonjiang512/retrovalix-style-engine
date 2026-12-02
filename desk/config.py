"""Load config.toml and apply --set section.key=value overrides (dotted keys allowed)."""
from __future__ import annotations

import copy
import tomllib


def _coerce(old, v: str):
    if isinstance(old, bool):
        return v.lower() in ("1", "true", "yes")
    if isinstance(old, int):
        return int(v)
    if isinstance(old, float):
        return float(v)
    return v


def apply_overrides(cfg: dict, overrides: list[str] | None) -> dict:
    cfg = copy.deepcopy(cfg)
    for o in overrides or []:
        k, v = o.split("=", 1)
        parts = k.split(".")
        node = cfg
        for p in parts[:-1]:
            node = node.setdefault(p, {})
        node[parts[-1]] = _coerce(node.get(parts[-1]), v)
    return cfg


def load(path: str = "config.toml", overrides: list[str] | None = None) -> dict:
    with open(path, "rb") as f:
        cfg = tomllib.load(f)
    return apply_overrides(cfg, overrides)
