"""Exceptions shared by keel commands."""

from __future__ import annotations


class KeelError(Exception):
    """A user-facing error: printed without a traceback, exits with status 2."""

    exit_code = 2


class ConfigError(KeelError):
    """A keel file (config, action document, architecture block) is invalid."""
