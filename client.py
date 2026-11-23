"""Wrapper de compatibilidad para la CLI cliente de ethqual."""

from __future__ import annotations

from collections.abc import Sequence

from ethqual.cli import client as _cli
from ethqual.cli.client import (
    DiagnosticConfig,
    build_parser,
    evaluate_verdict,
    run_diagnostic,
    run_soak_test,
    write_markdown_summary,
)

__all__ = [
    "DiagnosticConfig",
    "evaluate_verdict",
    "run_diagnostic",
    "run_soak_test",
    "write_markdown_summary",
    "build_parser",
    "main",
]


def main(argv: Sequence[str] | None = None) -> None:
    orig = (_cli.run_diagnostic, _cli.run_soak_test, _cli.write_markdown_summary)
    _cli.run_diagnostic = run_diagnostic
    _cli.run_soak_test = run_soak_test
    _cli.write_markdown_summary = write_markdown_summary
    try:
        _cli.main(argv)
    finally:
        _cli.run_diagnostic, _cli.run_soak_test, _cli.write_markdown_summary = orig


if __name__ == "__main__":
    main()
