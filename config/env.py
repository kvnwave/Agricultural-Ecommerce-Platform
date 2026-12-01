"""Environment parsing helpers shared by settings modules."""

import os
from pathlib import Path

from dotenv import dotenv_values, load_dotenv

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


def load_env_file(path):
    """Load ``.env``, letting the file fill values inherited empty.

    ``load_dotenv`` never overwrites a variable that is already set, and an
    empty string counts as set. A ``runserver`` parent that started before a
    value was filled in passes ``NAME=""`` to its autoreload child, so the
    child would keep the blank value however often ``.env`` is edited — the
    documented "restart the server" then changes nothing. Only empty values
    are filled here, so a real environment variable (CI, a deployment) still
    wins over the file.
    """

    load_dotenv(Path(path))
    for name, value in dotenv_values(path).items():
        if value and not os.environ.get(name):
            os.environ[name] = value
