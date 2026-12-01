"""Bench error type (P10)."""

from __future__ import annotations


class BenchError(Exception):
    """The official bench refused an input, a plan or a report (fail closed)."""


__all__ = ["BenchError"]
