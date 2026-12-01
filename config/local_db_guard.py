"""Keep a local ``runserver`` from writing to the shared deployment database.

Pointing ``.env`` at Supabase is useful: the local server then shows exactly
what the preview shows. It also means an ordinary click could create a
listing, send a message or register an account in the database other people
are browsing, and nothing about that would look different.

This middleware makes a local run read-only while the guard is active. It is
installed only for the combination that needs it — ``DEBUG`` on, a remote
Postgres database, and ``LOCAL_DB_WRITES`` unset — so production and SQLite
development are untouched. Reads (GET, HEAD, OPTIONS) pass straight through.

Turning writes on is deliberate, not a default: set ``LOCAL_DB_WRITES=1`` in
``.env`` and restart. The startup warning in ``config.settings`` says which
mode the server is in.
"""

from django.http import HttpResponseForbidden

UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

MESSAGE = """\
Blocked: this local server is read-only.

  {method} {path}

The database it is connected to is the shared Supabase one, so a write here
would change what everyone else sees. Browsing, searching and reading listings
all work.

To allow writes on purpose, put this in .env and restart runserver:

  LOCAL_DB_WRITES=1

To work offline again instead, point DATABASE_URL and DIRECT_URL back at
sqlite:///db.sqlite3.
"""


class LocalDatabaseWriteGuardMiddleware:
    """Reject unsafe requests while local development reads the shared database."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.method in UNSAFE_METHODS:
            return HttpResponseForbidden(
                MESSAGE.format(method=request.method, path=request.path),
                content_type="text/plain; charset=utf-8",
            )
        return self.get_response(request)
