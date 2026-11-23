"""Persistencia local de preferencias y autoguardado de sesiones en ~/.ethqual/."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def get_data_dir() -> Path:
    return Path.home() / ".ethqual"


def get_autosave_path() -> Path:
    return get_data_dir() / "last_session.jsonl"


def get_prefs_path() -> Path:
    return get_data_dir() / "prefs.json"


def get_log_path() -> Path:
    return get_data_dir() / "ethqual.log"


def load_autosave(path: Path | None = None) -> list[dict[str, Any]]:
    """Carga el lote autoguardado tolerando líneas corruptas individuales."""
    target = path or get_autosave_path()
    if not target.exists():
        return []
    loaded: list[dict[str, Any]] = []
    try:
        lines = target.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    for line in lines:
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(item, dict):
            loaded.append(item)
    return loaded


def append_autosave(report: dict[str, Any], path: Path | None = None) -> None:
    target = path or get_autosave_path()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(report, ensure_ascii=False) + "\n")
    except OSError:
        pass


def rewrite_autosave(reports: list[dict[str, Any]], path: Path | None = None) -> None:
    target = path or get_autosave_path()
    try:
        if not reports:
            if target.exists():
                target.unlink()
            return
        target.parent.mkdir(parents=True, exist_ok=True)
        lines = [json.dumps(r, ensure_ascii=False) for r in reports]
        target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except OSError:
        pass


def load_prefs(path: Path | None = None) -> dict[str, Any]:
    target = path or get_prefs_path()
    if not target.exists():
        return {}
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def save_prefs(payload: dict[str, Any], path: Path | None = None) -> None:
    target = path or get_prefs_path()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
    except OSError:
        pass
