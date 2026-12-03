"""Vercel build hook.

Vercel installs the dependencies, runs this script through ``vercel.json``,
then bundles the project as one ASGI function and serves it at every route.

* ``collectstatic`` runs here as well as in Vercel's own Django step: a custom
  build command replaces that step, and the collected files are what its CDN
  serves. The build is idempotent either way.
* Migrations run only for a production deployment, over ``DIRECT_URL`` as
  AGENTS.md prescribes for schema commands. A preview build shares the same
  database, so migrating it from a pull request would change production before
  the change is reviewed; migrations for a preview run by hand.

Nothing here reads a secret: each command inherits the deployment's
environment.
"""

import os
import subprocess
import sys


def run(*args):
    print("+", " ".join(args), flush=True)
    subprocess.run(args, check=True)


def main():
    run(sys.executable, "manage.py", "collectstatic", "--noinput")

    if os.environ.get("VERCEL_ENV") != "production":
        print(
            "Skipping migrations: VERCEL_ENV is %r, not 'production'."
            % os.environ.get("VERCEL_ENV")
        )
        return

    run(
        sys.executable,
        "manage.py",
        "migrate",
        "--noinput",
        "--settings=config.settings_direct",
    )


if __name__ == "__main__":
    main()
