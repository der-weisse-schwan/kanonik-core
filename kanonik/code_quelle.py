# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Mykhaylo Khazanovych
"""Herkunft des Codes einer Domäne (offener Kern): Code-Repository, geprüfte Fassung, dauerhafte Links.

  code_quelle()                  input/inputs.json -> code: {repo, url, commit, rights, …}
  code_repo()                    Ordner des Code-Repositorys (relativ zu input/ oder absolut) bzw. None
  permalink(quelle, datei, z)    Link auf die Datei in der geprüften Fassung (GitHub: /blob/<commit>/<datei>#L<zeile>)
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from kanonik import paths


def _json(f: Path, std):
    try:
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else std
    except (OSError, ValueError):
        return std


def code_quelle(inputs: Path | None = None) -> dict:
    """Herkunft des Codes aus input/inputs.json (code: url, commit, rights) – für Links auf die geprüfte Fassung."""
    return ((_json(inputs or paths.INPUT / "inputs.json", {}) or {}).get("code") or {})


def permalink(quelle: dict, datei: str, zeile: int | None = None) -> str | None:
    """Dauerhafter Link auf die Datei in der geprüften Fassung (GitHub: /blob/<commit>/<datei>#L<zeile>), sonst None."""
    from urllib.parse import quote
    url, commit = (quelle or {}).get("url") or "", (quelle or {}).get("commit") or ""
    if not datei or not commit or not re.match(r"^https://github\.com/[\w.-]+/[\w.-]+/?$", url.removesuffix(".git")):
        return None
    return f"{url.removesuffix('.git').rstrip('/')}/blob/{commit}/{quote(datei)}" + (f"#L{int(zeile)}" if zeile else "")


def code_repo() -> Path | None:
    f = paths.INPUT / "inputs.json"
    code = (_json(f, {}) or {}).get("code") or {}
    if not code.get("repo"):
        return None
    r = Path(code["repo"])
    r = r if r.is_absolute() else (paths.INPUT / r).resolve()
    return r if r.is_dir() else None
