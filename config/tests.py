import os
import tempfile
from html.parser import HTMLParser
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.contrib.auth.signals import user_login_failed
from django.contrib.staticfiles import finders
from django.core.cache import cache
from django.core.exceptions import ImproperlyConfigured
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from storages.backends.s3 import S3Storage

from config import settings as base_settings
from config.channels import channel_layer_settings
from config.env import env_bool, load_env_file
from config.permissions import (
    CAPABILITIES,
    CREATE_STAFF,
    MANAGE_MARKET_DATA,
    MODERATE_LISTINGS,
    has_capability,
)
from config.ratelimit import _fallback_counts
from config.throttling import allow as allow_request
from config.database import (
    database_config,
    direct_database_config,
    encode_url_password,
    is_supabase_database_url,
    uses_transaction_pooler,
)
from config.storage import supabase_storage_options

class _FlashStackParser(HTMLParser):
    """Collect notification items and whether each sits inside the stack."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.depth = 0
        self.stacks = 0
        self.items = []

    def handle_starttag(self, tag, attrs):
        if tag != "div":
            return
        attributes = dict(attrs)
        if attributes.get("id") == "flash-stack":
            self.stacks += 1
            self.depth = 1
            return
        inside = self.depth > 0
        if inside:
            self.depth += 1
        if "data-flash" in attributes:
            self.items.append(
                {
                    "level": attributes.get("data-flash-level"),
                    "role": attributes.get("role"),
                    "inside_stack": inside,
                }
            )

    def handle_endtag(self, tag):
        if tag == "div" and self.depth:
            self.depth -= 1


def flash_stack_state(html):
    """Return ``(stack_count, items)`` for the notifications rendered in html."""

    parser = _FlashStackParser()
    parser.feed(html)
    parser.close()
    return parser.stacks, parser.items


POOLER_URL = (
    "postgresql://postgres.project:secret@"
    "aws-0-ap-southeast-1.pooler.supabase.com:6543/postgres"
)
DIRECT_URL = "postgresql://postgres:secret@db.project.supabase.co:5432/postgres"


class SupabaseStorageOptionsTests(SimpleTestCase):
    def make_options(self, **overrides):
        values = {
            "endpoint": "https://demo.supabase.co/storage/v1/s3",
            "bucket": "listings",
            "access_key": "key",
            "secret_key": "secret",
            "region": "ap-southeast-1",
        }
        values.update(overrides)
        return supabase_storage_options(**values)

    def test_public_bucket_uses_supabase_object_url(self):
        options = self.make_options()

        self.assertEqual(
            options["custom_domain"],
            "demo.supabase.co/storage/v1/object/public/listings",
        )
        self.assertFalse(options["querystring_auth"])
        self.assertEqual(options["addressing_style"], "path")
        self.assertEqual(options["signature_version"], "s3v4")
        self.assertFalse(options["file_overwrite"])
        self.assertEqual(options["url_protocol"], "https:")

    def test_explicit_custom_domain_is_normalized(self):
        options = self.make_options(
            custom_domain="https://cdn.example.com/media/",
        )

        self.assertEqual(options["custom_domain"], "cdn.example.com/media")

    def test_explicit_http_custom_domain_keeps_protocol(self):
        options = self.make_options(
            custom_domain="http://cdn.example.com/media/",
        )
        storage = S3Storage(**options)

        self.assertEqual(options["url_protocol"], "http:")
        self.assertTrue(
            storage.url("photo.png").startswith(
                "http://cdn.example.com/media/photo.png"
            )
        )

    def test_local_http_endpoint_returns_http_public_urls(self):
        options = self.make_options(
            endpoint="http://127.0.0.1:54321/storage/v1/s3",
        )
        storage = S3Storage(**options)

        self.assertEqual(options["url_protocol"], "http:")
        self.assertEqual(
            storage.url("listings/photo.png"),
            "http://127.0.0.1:54321/storage/v1/object/public/"
            "listings/listings/photo.png",
        )

    def test_storage_returns_public_object_url(self):
        storage = S3Storage(**self.make_options())

        self.assertEqual(
            storage.url("listings/photo.png"),
            "https://demo.supabase.co/storage/v1/object/public/listings/listings/photo.png",
        )

    def test_private_bucket_keeps_signed_s3_urls(self):
        options = self.make_options(
            querystring_auth=True,
            custom_domain="cdn.example.com",
        )

        self.assertTrue(options["querystring_auth"])
        self.assertNotIn("custom_domain", options)

    def test_invalid_endpoint_is_rejected(self):
        with self.assertRaises(ValueError):
            self.make_options(endpoint="not-a-url")

    def test_blank_credentials_are_rejected(self):
        with self.assertRaises(ValueError):
            self.make_options(access_key="")
        with self.assertRaises(ValueError):
            self.make_options(secret_key="  ")


class EnvBoolTests(SimpleTestCase):
    def test_true_spellings_are_accepted(self):
        for value in ("1", "true", "TRUE", "Yes", "on", " True "):
            with self.subTest(value=value):
                with mock.patch.dict(os.environ, {"FLAG": value}):
                    self.assertTrue(env_bool("FLAG"))

    def test_false_and_blank_use_the_default(self):
        for value in ("0", "false", "no", "off"):
            with self.subTest(value=value):
                with mock.patch.dict(os.environ, {"FLAG": value}):
                    self.assertFalse(env_bool("FLAG"))
                    self.assertFalse(env_bool("FLAG", default=True))

        with mock.patch.dict(os.environ, {"FLAG": "  "}):
            self.assertFalse(env_bool("FLAG"))
            self.assertTrue(env_bool("FLAG", default=True))


class EnvFileTests(SimpleTestCase):
    """A stale runserver parent must not hide an edited .env value."""

    def write_env(self, directory, text):
        path = Path(directory) / ".env"
        path.write_text(text, encoding="utf-8")
        return path

    def test_an_empty_inherited_value_is_filled_from_the_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self.write_env(directory, "LOCAL_DB_WRITES=1\n")
            with mock.patch.dict(os.environ, {"LOCAL_DB_WRITES": ""}):
                load_env_file(path)
                self.assertEqual(os.environ["LOCAL_DB_WRITES"], "1")

    def test_a_real_environment_value_still_wins(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self.write_env(directory, "LOCAL_DB_WRITES=1\n")
            with mock.patch.dict(os.environ, {"LOCAL_DB_WRITES": "0"}):
                load_env_file(path)
                self.assertEqual(os.environ["LOCAL_DB_WRITES"], "0")

    def test_a_missing_file_leaves_the_environment_alone(self):
        missing = Path(tempfile.gettempdir()) / "no-such-env-file-here"
        with mock.patch.dict(os.environ, {"LOCAL_DB_WRITES": ""}):
            load_env_file(missing)
            self.assertEqual(os.environ["LOCAL_DB_WRITES"], "")


@override_settings(MARKETPLACE_RATE_LIMITS_ENABLED=True)
class ThrottleTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def test_limit_is_per_identity(self):
        self.assertTrue(
            allow_request("test", "one", limit=1, window=60)
        )
        self.assertFalse(
            allow_request("test", "one", limit=1, window=60)
        )
        self.assertTrue(
            allow_request("test", "two", limit=1, window=60)
        )


@override_settings(MARKETPLACE_RATE_LIMITS_ENABLED=True)
class SecurityLoggingTests(SimpleTestCase):
    """Security events must reach the dedicated logger, without secrets."""

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def test_throttle_denial_is_logged(self):
        allow_request("test-log", "one", limit=1, window=60)

        with self.assertLogs("security", level="WARNING") as logs:
            allow_request("test-log", "one", limit=1, window=60)

        self.assertIn("scope=test-log", logs.output[0])
        self.assertIn("identity=one", logs.output[0])

    def test_failed_login_is_logged_without_credentials(self):
        request = RequestFactory().post("/accounts/login/", REMOTE_ADDR="10.1.2.3")

        with self.assertLogs("security", level="WARNING") as logs:
            user_login_failed.send(
                sender=None,
                credentials={
                    "username": "buyer@example.com",
                    "password": "hunter2",
                },
                request=request,
            )

        self.assertIn("ip=10.1.2.3", logs.output[0])
        self.assertNotIn("hunter2", logs.output[0])
        self.assertNotIn("buyer@example.com", logs.output[0])


class _BrokenCache:
    """A cache that fails every operation, as during a database outage."""

    def add(self, *args, **kwargs):
        raise RuntimeError("cache unavailable")

    def incr(self, *args, **kwargs):
        raise RuntimeError("cache unavailable")


@override_settings(
    MARKETPLACE_RATE_LIMITS_ENABLED=True,
    REQUEST_RATE_LIMIT_ANONYMOUS=(2, 60),
    REQUEST_RATE_LIMIT_USER=(4, 60),
)
class RequestRateLimitTests(TestCase):
    """The app-wide cap covers every request, not only throttled actions."""

    def setUp(self):
        cache.clear()
        _fallback_counts.clear()
        self.addCleanup(cache.clear)
        self.addCleanup(_fallback_counts.clear)

    def test_requests_under_the_cap_are_unaffected(self):
        for _ in range(2):
            response = self.client.get(reverse("home"))

            self.assertEqual(response.status_code, 200)

    def test_burst_past_the_cap_is_rejected_with_a_clean_429(self):
        for _ in range(2):
            self.assertEqual(self.client.get(reverse("home")).status_code, 200)

        response = self.client.get(reverse("home"))

        self.assertEqual(response.status_code, 429)
        self.assertIn("Too many requests", response.content.decode())
        self.assertEqual(response.headers["Retry-After"], "60")

    def test_each_window_starts_a_fresh_count(self):
        """Past the cap, the block ends with the window, not 5 minutes later.

        ``cache.incr`` re-saves a row with the backend's default timeout, so a
        counter keyed only by identity stayed alive long after its window and
        kept answering 429 to a client that waited the advertised ``Retry-After``.
        """

        with override_settings(REQUEST_RATE_LIMIT_ANONYMOUS=(1, 60)):
            with mock.patch("config.ratelimit._now", return_value=10000.0):
                self.assertEqual(self.client.get(reverse("home")).status_code, 200)
                self.assertEqual(self.client.get(reverse("home")).status_code, 429)

            with mock.patch("config.ratelimit._now", return_value=10061.0):
                self.assertEqual(self.client.get(reverse("home")).status_code, 200)

    def test_health_check_is_exempt_from_the_cap(self):
        for _ in range(5):
            response = self.client.get(reverse("health_check"))

            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.content.decode(), "ok")

    def test_static_files_are_exempt_from_the_cap(self):
        with override_settings(REQUEST_RATE_LIMIT_ANONYMOUS=(1, 60)):
            self.assertEqual(self.client.get(reverse("home")).status_code, 200)

            for _ in range(2):
                response = self.client.get(
                    f"{settings.STATIC_URL}js/htmx.min.js"
                )

                self.assertNotEqual(response.status_code, 429)

    def test_authenticated_cap_is_per_account_not_per_address(self):
        from accounts.models import User

        first = User.objects.create_user(
            "rate-first",
            email="rate-first@example.com",
            password="temporary-pass-1",
        )
        second = User.objects.create_user(
            "rate-second",
            email="rate-second@example.com",
            password="temporary-pass-1",
        )

        self.client.force_login(first)
        for _ in range(4):
            self.assertEqual(self.client.get(reverse("home")).status_code, 200)
        self.assertEqual(self.client.get(reverse("home")).status_code, 429)

        # Same socket address, different account: the busy account must not
        # lock out everyone behind the same NAT.
        self.client.force_login(second)
        self.assertEqual(self.client.get(reverse("home")).status_code, 200)

    def test_cache_failure_degrades_to_in_process_counting(self):
        with mock.patch("config.ratelimit.cache", _BrokenCache()):
            with self.assertLogs("security", level="ERROR") as logs:
                responses = [
                    self.client.get(reverse("home")).status_code
                    for _ in range(3)
                ]

        self.assertEqual(responses, [200, 200, 429])
        self.assertIn("request cap cache unavailable", logs.output[0])

    def test_forwarded_header_is_ignored_without_a_trusted_proxy(self):
        for address in ("203.0.113.9", "203.0.113.10", "203.0.113.11"):
            response = self.client.get(
                reverse("home"),
                HTTP_X_FORWARDED_FOR=address,
            )

        self.assertEqual(response.status_code, 429)

    @override_settings(TRUST_X_FORWARDED_PROTO=True)
    def test_forwarded_header_is_used_behind_a_trusted_proxy(self):
        # Only the last hop counts: the proxy appends it, so a forged earlier
        # entry must not buy a fresh identity.
        for forwarded in (
            "203.0.113.9",
            "198.51.100.7, 203.0.113.9",
        ):
            response = self.client.get(
                reverse("home"),
                HTTP_X_FORWARDED_FOR=forwarded,
            )

            self.assertEqual(response.status_code, 200)

        response = self.client.get(
            reverse("home"),
            HTTP_X_FORWARDED_FOR="198.51.100.7, 203.0.113.9",
        )
        self.assertEqual(response.status_code, 429)

        response = self.client.get(
            reverse("home"),
            HTTP_X_FORWARDED_FOR="203.0.113.10",
        )
        self.assertEqual(response.status_code, 200)

    @override_settings(
        REQUEST_RATE_LIMIT_ANONYMOUS=(30, 60),
        REQUEST_RATE_LIMIT_USER=(60, 60),
    )
    def test_normal_sign_in_and_authenticated_page_load_succeed(self):
        from allauth.account.models import EmailAddress

        from accounts.models import User

        user = User.objects.create_user(
            "rate-login",
            email="rate-login@example.com",
            password="temporary-pass-1",
        )
        EmailAddress.objects.create(
            user=user,
            email=user.email,
            verified=True,
            primary=True,
        )

        self.assertEqual(
            self.client.get(reverse("account_login")).status_code, 200
        )
        response = self.client.post(
            reverse("account_login"),
            {"login": user.email, "password": "temporary-pass-1"},
        )

        self.assertRedirects(
            response,
            settings.LOGIN_REDIRECT_URL,
            fetch_redirect_response=False,
        )
        self.assertEqual(self.client.get(reverse("profile")).status_code, 200)


class DatabaseConfigTests(SimpleTestCase):
    def test_sqlite_url_is_not_given_tls_options(self):
        config = database_config("sqlite:///db.sqlite3", ssl_require=True)

        self.assertEqual(config["ENGINE"], "django.db.backends.sqlite3")
        self.assertFalse(config.get("OPTIONS"))

    def test_postgres_url_requires_tls_outside_debug(self):
        config = database_config(POOLER_URL, ssl_require=True)

        self.assertEqual(config["ENGINE"], "django.db.backends.postgresql")
        self.assertEqual(config["OPTIONS"]["sslmode"], "require")

    def test_postgres_url_can_skip_tls(self):
        config = database_config(POOLER_URL, ssl_require=False)

        self.assertNotEqual(config.get("OPTIONS", {}).get("sslmode"), "require")

    def test_server_side_cursors_are_disabled(self):
        config = database_config(POOLER_URL, ssl_require=True)

        self.assertTrue(config["DISABLE_SERVER_SIDE_CURSORS"])

    def test_psycopg3_prepared_statements_are_disabled(self):
        config = database_config(POOLER_URL, ssl_require=True)

        self.assertIsNone(config["OPTIONS"]["prepare_threshold"])

    def test_missing_url_is_rejected(self):
        with self.assertRaisesRegex(ImproperlyConfigured, "DATABASE_URL"):
            database_config("", ssl_require=True)

    def test_unsupported_scheme_is_rejected(self):
        with self.assertRaisesRegex(ImproperlyConfigured, "mysql"):
            database_config("mysql://user:secret@localhost/db", ssl_require=True)

    def test_transaction_pooler_is_detected_by_port(self):
        self.assertTrue(
            uses_transaction_pooler(
                "postgresql://postgres:secret@db.example.com:6543/postgres"
            )
        )

    def test_transaction_pooler_is_detected_by_host(self):
        self.assertTrue(uses_transaction_pooler(POOLER_URL))

    def test_pooler_detection_works_with_reserved_password_characters(self):
        # Detection runs before parsing succeeds for bracketed passwords.
        self.assertTrue(
            uses_transaction_pooler(
                "postgresql://postgres.emlaiex:pa[ss]@"
                "aws-0-ap-southeast-1.pooler.supabase.com:6543/postgres"
            )
        )

    def test_direct_connection_is_not_a_pooler(self):
        self.assertFalse(uses_transaction_pooler(DIRECT_URL))
        self.assertFalse(uses_transaction_pooler("sqlite:///db.sqlite3"))
        self.assertFalse(uses_transaction_pooler(""))

    def test_session_pooler_is_not_a_transaction_pooler(self):
        # The session pooler shares the transaction pooler's host; only the
        # port differs, and migrations work on 5432.
        self.assertFalse(
            uses_transaction_pooler(
                "postgresql://postgres.project:secret@"
                "aws-0-ap-southeast-1.pooler.supabase.com:5432/postgres"
            )
        )


class SupabaseDatabaseUrlTests(SimpleTestCase):
    def test_supabase_hosts_are_recognised(self):
        self.assertTrue(is_supabase_database_url(POOLER_URL))
        self.assertTrue(is_supabase_database_url(DIRECT_URL))
        self.assertTrue(
            is_supabase_database_url(
                "postgresql://postgres:secret@db.abcdefghijklmno.supabase.co:5432/postgres"
            )
        )

    def test_a_lookalike_host_is_not_supabase(self):
        self.assertFalse(
            is_supabase_database_url(
                "postgresql://postgres:secret@supabase.com.example/db"
            )
        )
        self.assertFalse(
            is_supabase_database_url("postgresql://postgres:secret@notsupabase.com/db")
        )

    def test_the_vendor_name_in_the_password_does_not_count(self):
        self.assertFalse(
            is_supabase_database_url(
                "postgresql://postgres:supabase.com@db.example.com/postgres"
            )
        )

    def test_sqlite_and_empty_urls_are_not_supabase(self):
        self.assertFalse(is_supabase_database_url("sqlite:///db.sqlite3"))
        self.assertFalse(is_supabase_database_url(""))


class DirectDatabaseConfigTests(SimpleTestCase):
    def test_direct_url_takes_precedence(self):
        config = direct_database_config(
            POOLER_URL,
            DIRECT_URL,
            ssl_require=True,
        )

        self.assertEqual(config["HOST"], "db.project.supabase.co")
        self.assertEqual(str(config["PORT"]), "5432")
        self.assertEqual(config["OPTIONS"]["sslmode"], "require")

    def test_missing_direct_url_warns_when_falling_back_to_pooler(self):
        with self.assertLogs("config.database", level="WARNING") as logs:
            config = direct_database_config(POOLER_URL, "", ssl_require=True)

        self.assertIn("DIRECT_URL", logs.output[0])
        self.assertEqual(
            config["HOST"],
            "aws-0-ap-southeast-1.pooler.supabase.com",
        )

    def test_pooler_direct_url_is_reported(self):
        with self.assertLogs("config.database", level="WARNING") as logs:
            config = direct_database_config(
                DIRECT_URL,
                POOLER_URL,
                ssl_require=True,
            )

        self.assertIn(
            "DIRECT_URL points at the Supabase transaction pooler",
            logs.output[0],
        )
        self.assertEqual(str(config["PORT"]), "6543")

    def test_sqlite_fallback_does_not_warn(self):
        with self.assertNoLogs("config.database", level="WARNING"):
            config = direct_database_config(
                "sqlite:///db.sqlite3",
                "",
                ssl_require=True,
            )

        self.assertEqual(config["ENGINE"], "django.db.backends.sqlite3")

    def test_runtime_settings_build_from_the_configured_url(self):
        # The test runner rewrites the alias's NAME to its own database, so
        # only the engine and cursor settings are comparable here.
        expected = database_config(
            base_settings.DATABASE_URL,
            ssl_require=base_settings.DB_SSL_REQUIRE,
        )
        runtime = base_settings.DATABASES["default"]

        self.assertEqual(runtime["ENGINE"], expected["ENGINE"])
        self.assertTrue(runtime["DISABLE_SERVER_SIDE_CURSORS"])


class DatabaseUrlPasswordTests(SimpleTestCase):
    def test_reserved_password_characters_are_encoded(self):
        passwords = (
            'pa ss',
            'pa"ss',
            "pa#ss",
            "pa/ss",
            "pa:ss",
            "pa?ss",
            "pa@ss",
            "pa[ss]",
            "pa&ss",
        )
        for password in passwords:
            with self.subTest(password=password):
                url = (
                    "postgresql://postgres."
                    f"project:{password}@db.project.supabase.co:5432/postgres"
                )

                config = database_config(url, ssl_require=True)

                self.assertEqual(config["HOST"], "db.project.supabase.co")
                self.assertEqual(config["PORT"], 5432)
                self.assertEqual(config["NAME"], "postgres")
                self.assertEqual(config["PASSWORD"], password)

    def test_bracketed_password_no_longer_breaks_url_parsing(self):
        # CPython reads a raw '[' in the userinfo as an IPv6 literal.
        url = "postgresql://postgres:pa[ss]word@db.project.supabase.co:5432/postgres"

        self.assertEqual(
            encode_url_password(url),
            "postgresql://postgres:pa%5Bss%5Dword@db.project.supabase.co:5432/postgres",
        )

    def test_literal_percent_in_password_survives_parsing(self):
        # A raw '%' would otherwise decode into a different password.
        config = database_config(
            "postgresql://postgres:pa%ss@db.project.supabase.co:5432/postgres",
            ssl_require=True,
        )

        self.assertEqual(config["PASSWORD"], "pa%ss")
        self.assertEqual(config["HOST"], "db.project.supabase.co")

    def test_percent_with_brackets_is_encoded_once(self):
        config = database_config(
            "postgresql://postgres:pa[%]ss@db.project.supabase.co:5432/postgres",
            ssl_require=True,
        )

        self.assertEqual(config["PASSWORD"], "pa[%]ss")

    def test_password_encoding_is_idempotent(self):
        url = "postgresql://postgres:pa[ss]%40word@db.project.supabase.co:5432/postgres"

        self.assertEqual(
            encode_url_password(encode_url_password(url)),
            encode_url_password(url),
        )

    def test_already_encoded_password_is_not_double_encoded(self):
        config = database_config(
            "postgresql://postgres:pa%5Bss%5D%40word@db.project.supabase.co:5432/postgres",
            ssl_require=True,
        )

        self.assertEqual(config["PASSWORD"], "pa[ss]@word")

    def test_query_parameters_survive_password_encoding(self):
        config = database_config(
            "postgresql://postgres:pa[ss]@db.project.supabase.co:5432/postgres"
            "?sslmode=require&connect_timeout=5",
            ssl_require=True,
        )

        self.assertEqual(config["HOST"], "db.project.supabase.co")
        self.assertEqual(config["PASSWORD"], "pa[ss]")

    def test_url_without_password_is_unchanged(self):
        url = "postgresql://postgres@db.project.supabase.co:5432/postgres"

        self.assertEqual(encode_url_password(url), url)

    def test_unparseable_url_reports_how_to_fix_it(self):
        with self.assertRaisesRegex(ImproperlyConfigured, "Percent-encode"):
            database_config(
                "postgresql://postgres:secret@ho[st:5432/postgres",
                ssl_require=True,
            )


class TestDatabaseIsolationTests(SimpleTestCase):
    def test_test_suite_never_uses_the_configured_database(self):
        # A Supabase URL in .env must not turn the test run into a client of
        # the live project.
        self.assertEqual(
            settings.DATABASES["default"]["ENGINE"],
            "django.db.backends.sqlite3",
        )
        self.assertEqual(base_settings.DATABASE_URL, "sqlite:///db.sqlite3")


class ContentSecurityPolicyTests(TestCase):
    def test_pages_enforce_csp_with_report_uri(self):
        response = self.client.get(reverse("account_login"))

        policy = response.headers["Content-Security-Policy"]

        self.assertIn("default-src 'self'", policy)
        self.assertIn("script-src 'self'", policy)
        # ``data:`` is the two-factor enrollment QR rendered as an inline SVG;
        # ``blob:`` is the listing form's local photo previews.
        self.assertIn(
            "img-src 'self' data: blob: https://*.googleusercontent.com",
            policy,
        )
        self.assertIn("object-src 'none'", policy)
        self.assertIn("base-uri 'self'", policy)
        self.assertIn("report-uri /csp-report/", policy)
        self.assertNotIn("Content-Security-Policy-Report-Only", response.headers)

    def test_listing_form_includes_matching_csp_nonce(self):
        from accounts.models import Profile, User

        farmer = User.objects.create_user(
            username="csp-farmer",
            email="csp-farmer@example.com",
            password="temporary-pass-1",
        )
        Profile.objects.filter(user=farmer).update(role=Profile.Role.FARMER)
        self.client.force_login(farmer)

        response = self.client.get(reverse("listing_create"))

        policy = response.headers["Content-Security-Policy"]
        self.assertRegex(policy, r"script-src 'self' 'nonce-[^']+'")
        nonce = policy.split("'nonce-", 1)[1].split("'", 1)[0]
        self.assertContains(response, f'<script nonce="{nonce}">')

    def test_csp_report_endpoint_accepts_reports(self):
        response = self.client.post(
            reverse("csp_report"),
            data='{"csp-report": {"blocked-uri": "inline"}}',
            content_type="application/csp-report",
        )

        self.assertEqual(response.status_code, 204)

    def test_connect_src_allows_only_the_app_origin(self):
        response = self.client.get(reverse("account_login"))

        policy = response.headers["Content-Security-Policy"]

        # Search, market, and chat traffic is all same-origin. The old entry
        # for the browser-side Overpass call the form no longer makes would
        # leave a third-party host open to exfiltration.
        self.assertIn("connect-src 'self'", policy)
        self.assertNotIn("overpass-api.de", policy)

    def test_csp_report_cannot_forge_extra_log_lines(self):
        with self.assertLogs("config.csp", level="WARNING") as logs:
            self.client.post(
                reverse("csp_report"),
                data='{"csp-report": {"blocked-uri": "a\\nsecurity forged"}}',
                content_type="application/csp-report",
            )

        self.assertEqual(len(logs.output), 1)
        # The newline is escaped in the record, so the report stays on one line.
        self.assertNotIn("\n", logs.output[0])
        self.assertIn("security forged", logs.output[0])

    def test_max_image_pixels_is_bounded(self):
        from PIL import Image

        self.assertEqual(Image.MAX_IMAGE_PIXELS, 12_000_000)


class ProductionSettingsTests(SimpleTestCase):
    def test_dev_secret_key_is_not_used(self):
        self.assertNotEqual(
            base_settings.SECRET_KEY,
            base_settings.INSECURE_DEV_SECRET_KEY,
        )

    def test_https_and_secure_cookies_are_enabled(self):
        self.assertTrue(base_settings.SECURE_SSL_REDIRECT)
        self.assertTrue(base_settings.SESSION_COOKIE_SECURE)
        self.assertTrue(base_settings.CSRF_COOKIE_SECURE)
        self.assertGreater(base_settings.SECURE_HSTS_SECONDS, 0)

    def test_the_proxy_header_is_trusted_for_https(self):
        # TLS ends at the proxy, which forwards X-Forwarded-Proto: without
        # this header Django would redirect forever in production.
        self.assertEqual(
            base_settings.SECURE_PROXY_SSL_HEADER,
            ("HTTP_X_FORWARDED_PROTO", "https"),
        )

    def test_request_cap_sits_above_the_action_limits(self):
        # A busy account must meet the per-action limits, never the global cap.
        self.assertGreater(
            base_settings.REQUEST_RATE_LIMIT_USER[0],
            base_settings.SEARCH_RATE[0],
        )
        self.assertGreater(
            base_settings.REQUEST_RATE_LIMIT_ANONYMOUS[0],
            base_settings.LIKE_RATE[0],
        )

    def test_email_uses_a_delivery_backend_outside_debug(self):
        # Either route is a real one: Mailjet's HTTPS API when both keys are
        # configured, SMTP otherwise. A console backend outside DEBUG would
        # silently drop every verification mail, so that is what is refused.
        backend = base_settings.MAILERS["default"]["BACKEND"]
        self.assertIn(
            backend,
            {
                "django.core.mail.backends.smtp.EmailBackend",
                "config.mailjet.MailjetEmailBackend",
            },
        )
        self.assertTrue(base_settings.DEFAULT_FROM_EMAIL)


class AdminPathTests(SimpleTestCase):
    def test_admin_is_not_at_the_default_path(self):
        self.assertNotEqual(settings.DJANGO_ADMIN_PATH, "admin/")
        self.assertNotEqual(settings.DJANGO_ADMIN_PATH, "control-panel/")
        self.assertEqual(
            reverse("admin:index"),
            f"/{settings.DJANGO_ADMIN_PATH}",
        )


class ErrorPageTests(TestCase):
    def test_404_uses_the_styled_template(self):
        response = self.client.get("/definitely-not-a-page/")

        self.assertEqual(response.status_code, 404)
        self.assertContains(response, "We could not find that page", status_code=404)

    def test_403_uses_the_styled_template(self):
        from accounts.models import User

        buyer = User.objects.create_user(
            "error-buyer",
            email="error-buyer@example.com",
            password="temporary-pass-1",
        )
        self.client.force_login(buyer)

        response = self.client.get(reverse("my_listings"))

        self.assertEqual(response.status_code, 403)
        self.assertContains(response, "You cannot open this page", status_code=403)


class StaticFilesTests(SimpleTestCase):
    def test_whitenoise_follows_security_middleware(self):
        middleware = settings.MIDDLEWARE

        self.assertEqual(
            middleware.index("whitenoise.middleware.WhiteNoiseMiddleware"),
            middleware.index("django.middleware.security.SecurityMiddleware") + 1,
        )

    def test_request_cap_runs_after_authentication(self):
        middleware = settings.MIDDLEWARE

        # Order, not adjacency: a middleware may sit between them as long as
        # the cap still runs after the identity is known.
        self.assertLess(
            middleware.index(
                "django.contrib.auth.middleware.AuthenticationMiddleware"
            ),
            middleware.index("config.ratelimit.RequestRateLimitMiddleware"),
        )

    def test_static_files_use_compressed_manifest_storage(self):
        self.assertEqual(
            base_settings.STORAGES["staticfiles"]["BACKEND"],
            "whitenoise.storage.CompressedManifestStaticFilesStorage",
        )

    def test_htmx_is_vendored(self):
        self.assertIsNotNone(finders.find("js/htmx.min.js"))

    def test_timezone_is_manila(self):
        self.assertEqual(settings.TIME_ZONE, "Asia/Manila")
        self.assertTrue(settings.USE_TZ)


class ChannelLayerSettingsTests(SimpleTestCase):
    """The chat layer must not require Redis on a development machine."""

    REDIS_URL = "redis://127.0.0.1:6379/0"

    def test_empty_url_uses_the_in_memory_layer(self):
        layers = channel_layer_settings("", debug=False)

        self.assertEqual(
            layers["default"]["BACKEND"], "channels.layers.InMemoryChannelLayer"
        )

    def test_reachable_redis_is_used_in_development(self):
        with mock.patch("config.channels.redis_reachable", return_value=True):
            layers = channel_layer_settings(self.REDIS_URL, debug=True)

        self.assertEqual(
            layers["default"]["BACKEND"], "channels_redis.core.RedisChannelLayer"
        )

    def test_unreachable_redis_falls_back_to_memory_in_development(self):
        with mock.patch("config.channels.redis_reachable", return_value=False):
            with self.assertLogs("config.channels", level="WARNING"):
                layers = channel_layer_settings(self.REDIS_URL, debug=True)

        self.assertEqual(
            layers["default"]["BACKEND"], "channels.layers.InMemoryChannelLayer"
        )

    def test_production_keeps_redis_even_when_the_probe_fails(self):
        with mock.patch("config.channels.redis_reachable", return_value=False):
            layers = channel_layer_settings(self.REDIS_URL, debug=False)

        self.assertEqual(
            layers["default"]["BACKEND"], "channels_redis.core.RedisChannelLayer"
        )
        self.assertEqual(layers["default"]["CONFIG"]["hosts"], [self.REDIS_URL])

    def test_fallback_warning_never_prints_the_password(self):
        url = "redis://:supersecret@127.0.0.1:6379/0"
        with mock.patch("config.channels.redis_reachable", return_value=False):
            with self.assertLogs("config.channels", level="WARNING") as logs:
                channel_layer_settings(url, debug=True)

        output = " ".join(logs.output)
        self.assertIn("127.0.0.1:6379", output)
        self.assertNotIn("supersecret", output)


class CompiledNotificationStylesTests(SimpleTestCase):
    """The built stylesheet must carry the notification and field-error rules.

    A class name in a template styles nothing until `npm run build` has
    regenerated `static/css_output/output.css`. Reading the committed artifact
    here fails when it goes stale, and proves the placement, roles and stroke
    actually reach a browser.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        path = base_settings.BASE_DIR / "static/css_output/output.css"
        cls.css = path.read_text(encoding="utf-8")

    def block_for(self, selector):
        index = self.css.find(selector)
        self.assertNotEqual(index, -1, f"{selector!r} is missing from output.css")
        opening = self.css.find("{", index)
        closing = self.css.find("}", opening)
        return self.css[opening + 1 : closing]

    def test_notification_stack_is_fixed_at_the_top_center(self):
        block = self.block_for(".flash-stack {")
        for declaration in (
            "position: fixed;",
            "top: 0.75rem;",
            "left: 50%;",
            "transform: translateX(-50%);",
            "z-index: 60;",
            "pointer-events: none;",
        ):
            self.assertIn(declaration, block)

    def test_notification_items_take_pointer_events_from_the_stack(self):
        self.assertIn("pointer-events: auto;", self.block_for(".flash {"))

    def test_dismiss_button_stays_hidden_until_the_js_class(self):
        self.assertIn("display: none;", self.block_for(".flash-dismiss {"))
        self.assertIn(
            "display: inline-flex;",
            self.block_for("html.js .flash-dismiss {"),
        )

    def test_each_level_has_its_own_colour(self):
        self.assertIn("#DC2626", self.block_for(".flash--error .flash-icon {"))
        self.assertIn(
            "var(--color-leaf-deep)",
            self.block_for(".flash--success .flash-icon {"),
        )
        self.assertIn("#B45309", self.block_for(".flash--warning .flash-icon {"))

    def test_invalid_fields_are_stroked_red(self):
        self.assertIn(
            "border-color: #DC2626;",
            self.block_for('.field-error input:not([type="checkbox"])'),
        )
        self.assertIn(
            "border-color: #DC2626;",
            self.block_for(".field-error .price-toggle"),
        )


@override_settings(STAFF_MFA_REQUIRED=False)
class CapabilityTests(TestCase):
    """A capability only moves the staff question until a role holds one."""

    def setUp(self):
        self.buyer = get_user_model().objects.create_user(
            username="cap-buyer", email="cap-buyer@example.com", password="x"
        )
        self.staff = get_user_model().objects.create_user(
            username="cap-staff", email="cap-staff@example.com", password="x"
        )
        self.staff.is_staff = True
        self.staff.save(update_fields=["is_staff"])

    def test_a_buyer_holds_no_capability(self):
        for capability in CAPABILITIES:
            with self.subTest(capability=capability):
                self.assertFalse(has_capability(self.buyer, capability))

    def test_a_staff_account_holds_the_panel_capabilities(self):
        self.assertTrue(has_capability(self.staff, MANAGE_MARKET_DATA))
        self.assertTrue(has_capability(self.staff, MODERATE_LISTINGS))
        # Staff creation belongs to a super-administrator alone.
        self.assertFalse(has_capability(self.staff, CREATE_STAFF))

    def test_a_superuser_holds_every_capability(self):
        self.staff.is_superuser = True
        self.staff.save(update_fields=["is_superuser"])

        for capability in CAPABILITIES:
            with self.subTest(capability=capability):
                self.assertTrue(has_capability(self.staff, capability))

    def test_an_unknown_capability_is_refused(self):
        with self.assertRaises(ValueError):
            has_capability(self.staff, "fly")

    def test_an_anonymous_visitor_holds_nothing(self):
        self.assertFalse(has_capability(AnonymousUser(), MANAGE_MARKET_DATA))

    def test_a_staff_page_keeps_its_redirect_for_a_visitor(self):
        response = self.client.get(reverse("staff_monitor"))
        self.assertEqual(response.status_code, 302)

    def test_a_staff_page_refuses_a_buyer(self):
        self.client.force_login(self.buyer)
        response = self.client.get(reverse("staff_monitor"))
        self.assertEqual(response.status_code, 403)

    def test_a_staff_page_answers_a_staff_account(self):
        self.client.force_login(self.staff)
        response = self.client.get(reverse("staff_monitor"))
        self.assertEqual(response.status_code, 200)

    def test_the_template_filter_reads_the_same_rules(self):
        from django.template import Context, Template

        template = Template(
            "{% load permissions %}"
            "{% if user|can:'moderate_listings' %}yes{% else %}no{% endif %}"
        )
        self.assertEqual(template.render(Context({"user": self.staff})), "yes")
        self.assertEqual(template.render(Context({"user": self.buyer})), "no")


class LanguageSwitchTests(TestCase):
    def test_switching_to_filipino_translates_the_navigation(self):
        from django.urls import reverse

        response = self.client.post(
            reverse("set_language"),
            {"language": "fil", "next": reverse("listings")},
            follow=True,
        )

        self.assertContains(response, "Mag-browse")
        self.assertContains(response, "Lumaktaw sa nilalaman")
        self.assertContains(response, 'lang="fil"')

    def test_switching_to_english_restores_the_source_copy(self):
        from django.urls import reverse

        self.client.post(
            reverse("set_language"),
            {"language": "fil", "next": reverse("listings")},
        )
        response = self.client.post(
            reverse("set_language"),
            {"language": "en", "next": reverse("listings")},
            follow=True,
        )

        self.assertContains(response, "Browse")
        self.assertContains(response, 'lang="en"')

    def test_the_choice_is_saved_on_a_signed_in_profile(self):
        from django.contrib.auth import get_user_model
        from django.urls import reverse

        user = get_user_model().objects.create_user(
            "language-user",
            email="language-user@example.com",
            password="temporary-pass-1",
        )
        self.client.force_login(user)

        self.client.post(
            reverse("set_language"),
            {"language": "fil", "next": reverse("listings")},
        )

        user.profile.refresh_from_db()
        self.assertEqual(user.profile.language, "fil")

    def test_an_unknown_language_is_ignored(self):
        from django.contrib.auth import get_user_model
        from django.urls import reverse

        user = get_user_model().objects.create_user(
            "language-bad",
            email="language-bad@example.com",
            password="temporary-pass-1",
        )
        self.client.force_login(user)

        self.client.post(
            reverse("set_language"),
            {"language": "xx", "next": reverse("listings")},
        )

        user.profile.refresh_from_db()
        self.assertEqual(user.profile.language, "en")


class BrowseAndPostStepsTests(TestCase):
    def make_farmer(self):
        from accounts.models import Profile, User

        farmer = User.objects.create_user(
            "steps-farmer",
            email="steps-farmer@example.com",
            password="temporary-pass-1",
        )
        farmer.profile.role = Profile.Role.FARMER
        farmer.profile.save(update_fields=["role"])
        return farmer

    def test_the_header_links_land_on_the_grid_and_the_create_form(self):
        from django.urls import reverse

        self.client.force_login(self.make_farmer())

        grid = self.client.get(reverse("listings"))
        form = self.client.get(reverse("listing_create"))

        self.assertContains(grid, f'href="{reverse("listings")}"')
        self.assertTemplateUsed(form, "listings/listing_form.html")

    def test_a_card_opens_the_detail_in_one_step(self):
        from decimal import Decimal

        from django.urls import reverse
        from listings.models import Category, Listing

        farmer = self.make_farmer()
        category = Category.objects.create(name="Steps Produce")
        listing = Listing.objects.create(
            available_on="2026-12-01",
            farmer=farmer,
            category=category,
            title="Steps listing",
            description="Fresh from the farm.",
            price=Decimal("100.00"),
            unit=Listing.Unit.KILOGRAM,
            stock_quantity=Decimal("5"),
            meetup_location="Public market",
            status=Listing.Status.ACTIVE,
        )
        detail_url = reverse("listing_detail", args=[listing.public_id])

        grid = self.client.get(reverse("listings"))
        detail = self.client.get(detail_url)

        self.assertContains(grid, detail_url)
        self.assertEqual(detail.status_code, 200)


class FilipinoCatalogTests(TestCase):
    """The committed catalog must survive the dependency-free compiler."""

    def test_non_ascii_entries_are_translated(self):
        from django.utils import translation

        with translation.override("fil"):
            self.assertEqual(
                translation.gettext(
                    "AgriCommerce — fresh produce from local farms"
                ),
                "AgriCommerce — sariwang ani mula sa mga lokal na bukid",
            )
            self.assertEqual(translation.gettext("Report · Staff"), "Ulat · Staff")

    def test_the_farmer_report_and_history_headings_are_present(self):
        from django.utils import translation

        with translation.override("fil"):
            self.assertEqual(translation.gettext("Gross"), "Kabuuang halaga")
            self.assertEqual(translation.gettext("Source"), "Pinagmulan")
            self.assertEqual(
                translation.gettext("No reports for this farmer yet."),
                "Wala pang ulat para sa magsasakang ito.",
            )


class TemplateCommentTests(SimpleTestCase):
    """A `{# ... #}` comment is single-line; a wrapped one prints as text.

    Django only strips the marker when the closing `#}` is on the same line,
    so a comment spread over two lines lands in the page. The check reads the
    templates rather than one page, because the mistake is easy to repeat in
    any of them.
    """

    def test_no_template_comment_spans_lines(self):
        templates = Path(settings.BASE_DIR) / "templates"
        offenders = []

        for path in sorted(templates.rglob("*.html")):
            for number, line in enumerate(
                path.read_text(encoding="utf-8").splitlines(), 1
            ):
                start = line.find("{#")
                if start != -1 and line.find("#}", start) == -1:
                    offenders.append(f"{path.relative_to(templates)}:{number}")

        self.assertEqual(
            offenders,
            [],
            "these lines open a {# comment that does not close on the line; "
            "use {% comment %} ... {% endcomment %} instead",
        )


class HtmxRedirectTests(TestCase):
    """A login prompt must load the login page, not swap it into the page.

    htmx follows a 3xx with XHR and puts the target page's HTML inside the
    element that asked, so an expired session turned the login page into a
    chunk of the listing it was clicked from.
    """

    def test_an_htmx_request_that_needs_a_login_navigates_to_it(self):
        response = self.client.get(
            reverse("security_card"), headers={"hx-request": "true"}
        )

        self.assertEqual(response.status_code, 204)
        self.assertEqual(
            response["HX-Redirect"],
            f"{reverse('account_login')}?next={reverse('security_card')}",
        )
        self.assertFalse(response.content)

    def test_a_plain_request_still_answers_with_a_redirect(self):
        response = self.client.get(reverse("security_card"))

        self.assertRedirects(
            response, f"{reverse('account_login')}?next={reverse('security_card')}"
        )


@override_settings(STAFF_MFA_REQUIRED=False)
class AdminCSPTests(TestCase):
    """Unfold needs `unsafe-eval`; the public pages must still refuse it."""

    def setUp(self):
        self.admin = get_user_model().objects.create_superuser(
            "csp-admin",
            email="csp-admin@example.com",
            password="temporary-pass-1",
        )
        self.client.force_login(self.admin)

    def test_the_admin_page_allows_what_the_theme_needs(self):
        response = self.client.get(reverse("admin:index"))

        policy = response.headers["Content-Security-Policy"]

        self.assertIn("script-src 'self' 'unsafe-eval' 'unsafe-inline'", policy)
        self.assertIn("style-src 'self' 'unsafe-inline'", policy)
        self.assertIn("report-uri /csp-report/", policy)

    def test_a_public_page_keeps_the_strict_policy(self):
        policy = self.client.get(reverse("account_login")).headers[
            "Content-Security-Policy"
        ]

        self.assertNotIn("'unsafe-eval'", policy)
        self.assertNotIn("'unsafe-inline'", policy)
        self.assertIn("script-src 'self'", policy)
