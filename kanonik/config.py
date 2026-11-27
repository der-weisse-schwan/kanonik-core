# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""Projektkonfiguration: projekt- und sprachspezifische Regeln und Muster aus configuration/ (bzw. KANONIK_CONFIG).

Der Code enthält nur neutrale Vorgaben (keine Nachrichtencodes, keine Ontologie-Klassen, keine Fachwörter); was für
eine Domäne bzw. ihre Dokumente gilt, steht in configuration/*.yaml. Eine Domäne bringt ihr eigenes configuration/ mit
(kanonik.domain); was dort fehlt, kommt aus configuration/ des Kerns. Dateien werden bei Änderung neu gelesen (Zeitstempel).

  get("codes", "nachrichtencodes", [])      Wert aus configuration/codes.yaml
  regex("parts", "bestandteil")             regulärer Ausdruck (Zeichenkette oder Liste -> Alternativen), Flags (?i) im Muster
  path("generic_terms.yaml", fallback)      Datei in configuration/, sonst Übergangsort (z. B. knowledge/)
"""
from __future__ import annotations

import re
from pathlib import Path

from kanonik import paths

_CACHE: dict[str, tuple[float, dict]] = {}
NEVER = re.compile(r"(?!x)x")                       # passt nie (neutrale Vorgabe für ein fehlendes Muster)


def directory() -> Path:
    return paths.CONFIG


def directories() -> list[Path]:
    """Konfiguration der Domäne, dann die des Kerns (Chat, Agent, Herkunft, Schutz)."""
    return list(dict.fromkeys((paths.CONFIG, paths.CORE_CONFIG)))


def file(name: str) -> Path | None:
    """Erste vorhandene Datei name in directories()."""
    return next((d / name for d in directories() if (d / name).exists()), None)


def path(name: str, *fallbacks) -> Path | None:
    """Datei in configuration/ (Domäne, dann Kern) bzw. am ersten vorhandenen Übergangsort."""
    for p in (*[d / name for d in directories()], *[Path(f) for f in fallbacks if f]):
        if p.exists():
            return p
    return None


def load(name: str) -> dict:
    f = file(name if name.endswith((".yaml", ".yml")) else f"{name}.yaml")
    if f is None:
        return {}
    mt = f.stat().st_mtime
    c = _CACHE.get(str(f))
    if c and c[0] == mt:
        return c[1]
    import yaml
    d = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
    _CACHE[str(f)] = (mt, d)
    return d


def get(name: str, key: str, default=None):
    v = load(name).get(key)
    return default if v is None else v


def pattern(value) -> str | None:
    """Muster aus Zeichenkette oder Liste (Alternativen)."""
    if not value:
        return None
    if isinstance(value, str):
        return value
    return "|".join(f"(?:{v})" for v in value if v)


_RX: dict[tuple[str, int], re.Pattern] = {}


def regex(name: str, key: str, default: str | None = None, flags: int = 0) -> re.Pattern:
    p = pattern(get(name, key)) or default
    if not p:
        return NEVER
    k = (p, flags)
    if k not in _RX:
        _RX[k] = re.compile(p, flags)
    return _RX[k]


def words(name: str, key: str) -> list[str]:
    return [str(x) for x in (get(name, key) or []) if str(x).strip()]
