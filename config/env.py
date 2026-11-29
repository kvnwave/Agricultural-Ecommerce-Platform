"""Environment parsing helpers shared by settings modules."""

import os

TRUE_VALUES = frozenset({"1", "true", "yes", "on"})


def env_bool(name, default=False):
    """Read a boolean environment variable without case surprises.

    ``DEBUG=true`` and ``DEBUG=True`` must mean the same thing. An unset or
    blank variable falls back to ``default`` so production-only flags cannot
    be switched on by an empty ``.env`` entry.
    """

    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in TRUE_VALUES
