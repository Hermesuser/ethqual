"""Wrapper de compatibilidad para la CLI servidor de ethqual."""

from __future__ import annotations

from ethqual.cli.server import build_parser, main

__all__ = ["build_parser", "main"]

if __name__ == "__main__":
    main()
