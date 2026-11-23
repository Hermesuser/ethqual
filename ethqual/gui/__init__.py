"""Interfaz gráfica nativa multiplataforma (PySide6) de ethqual."""

from __future__ import annotations

from typing import Any

__all__ = ["APP_STYLESHEET", "EthqualMainWindow", "MainWindow", "main"]


def __getattr__(name: str) -> Any:
    if name == "APP_STYLESHEET":
        from ethqual.gui.styles import APP_STYLESHEET

        return APP_STYLESHEET
    if name in {"EthqualMainWindow", "MainWindow", "main"}:
        from ethqual.gui import app as _app

        return getattr(_app, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
