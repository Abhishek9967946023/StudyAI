import os
from pathlib import Path
from unittest.mock import patch, MagicMock
from django.test import TestCase, override_settings
from django.conf import settings
from django.contrib.auth.models import User

from .models import Document
from .storage_service import (
    is_supabase_storage_enabled,
    store_document_file,
    read_document_bytes,
    delete_document_file,
    resolve_local_file_path,
    get_storage_health,
)


class PersistentStorageTests(TestCase):
    def test_local_fallback_store_read_delete_and_boundary(self):
        sample_bytes = b"%PDF-1.4 Test StudyAI File"
        rel_path = store_document_file(sample_bytes, "lecture notes.pdf")
        try:
            self.assertTrue(rel_path.startswith("media/documents/"))
            loaded = read_document_bytes(rel_path)
            self.assertEqual(loaded, sample_bytes)

            with self.assertRaises(ValueError):
                resolve_local_file_path("../../etc/passwd")
        finally:
            delete_document_file(rel_path)

        local = Path(settings.BASE_DIR) / rel_path
        self.assertFalse(local.exists())

    @override_settings(
        SUPABASE_URL="https://demo-project.supabase.co",
        SUPABASE_SERVICE_ROLE_KEY="test-service-role-key",
        SUPABASE_STORAGE_BUCKET="studyai-documents",
    )
    @patch("api.storage_service.requests.delete")
    @patch("api.storage_service.requests.get")
    @patch("api.storage_service.requests.post")
    def test_supabase_storage_upload_restore_and_delete(self, mock_post, mock_get, mock_delete):
        self.assertTrue(is_supabase_storage_enabled())

        # Mock bucket check -> 200 OK, and upload POST -> 200 OK
        bucket_ok = MagicMock(status_code=200)
        fetch_content = MagicMock(status_code=200, content=b"%PDF-1.5 Cloud Restored Bytes")
        mock_get.side_effect = [bucket_ok, fetch_content]
        mock_post.return_value = MagicMock(status_code=200, text="ok")
        mock_delete.return_value = MagicMock(status_code=200)

        rel_path = store_document_file(b"%PDF-1.5 Cloud Restored Bytes", "physics.pdf")
        try:
            # Verify upload to Supabase Storage happened
            self.assertTrue(mock_post.called)
            upload_url = mock_post.call_args[0][0]
            self.assertIn("https://demo-project.supabase.co/storage/v1/object/studyai-documents/", upload_url)

            # Simulate Render container ephemeral disk wipe by deleting local cached copy
            local_file = resolve_local_file_path(rel_path)
            self.assertTrue(local_file.exists())
            local_file.unlink()
            self.assertFalse(local_file.exists())

            # Reading must transparently restore bytes from Supabase Storage
            restored = read_document_bytes(rel_path)
            self.assertEqual(restored, b"%PDF-1.5 Cloud Restored Bytes")
            self.assertTrue(local_file.exists())
        finally:
            delete_document_file(rel_path)
            self.assertTrue(mock_delete.called)

    @override_settings(
        SUPABASE_URL="https://demo-project.supabase.co",
        SUPABASE_SERVICE_ROLE_KEY="test-service-role-key",
        SUPABASE_STORAGE_BUCKET="studyai-documents",
    )
    def test_storage_health_reports_persistent_supabase(self):
        health = get_storage_health()
        self.assertEqual(health["mode"], "supabase_object_storage")
        self.assertTrue(health["persistent"])
        self.assertEqual(health["status"], "healthy")


class EmailDeliveryAndCookieConfigTests(TestCase):
    @override_settings(
        EMAIL_BACKEND="django.core.mail.backends.smtp.EmailBackend",
        BREVO_API_KEY="xkeysib-test-brevo-key",
        BREVO_SENDER_EMAIL="sender@studyai.test",
        DEFAULT_FROM_EMAIL="StudyAI <sender@studyai.test>",
    )
    @patch("api.email_service.requests.post")
    def test_brevo_https_otp_delivery(self, mock_post):
        from .email_service import send_verification_otp_email, is_email_backend_configured

        configured, _ = is_email_backend_configured()
        self.assertTrue(configured)
        mock_post.return_value = MagicMock(status_code=201, text='{"messageId":"123"}')

        ok = send_verification_otp_email("student@example.com", "123456", purpose="REGISTRATION")
        self.assertTrue(ok)
        self.assertEqual(mock_post.call_args[0][0], "https://api.brevo.com/v3/smtp/email")
        payload = mock_post.call_args[1]["json"]
        self.assertEqual(payload["sender"]["email"], "sender@studyai.test")
        self.assertEqual(payload["to"], [{"email": "student@example.com"}])

    @override_settings(
        EMAIL_BACKEND="django.core.mail.backends.smtp.EmailBackend",
        BREVO_API_KEY="",
        RESEND_API_KEY="re_test_resend_key",
        DEFAULT_FROM_EMAIL="StudyAI <onboarding@resend.dev>",
    )
    @patch("api.email_service.requests.post")
    def test_resend_fallback_still_works_when_brevo_unset(self, mock_post):
        from .email_service import send_verification_otp_email

        mock_post.return_value = MagicMock(status_code=200, text='{"id":"abc"}')
        ok = send_verification_otp_email("student@example.com", "654321", purpose="PASSWORD_RESET")
        self.assertTrue(ok)
        self.assertEqual(mock_post.call_args[0][0], "https://api.resend.com/emails")

    @override_settings(DEBUG=False, SESSION_COOKIE_SAMESITE="None")
    def test_auth_cookie_respects_cross_site_samesite_setting(self):
        from django.http import HttpResponse
        from .auth_views import _set_auth_cookie

        resp = HttpResponse()
        _set_auth_cookie(resp, "sample-raw-token-value")
        cookie = resp.cookies["studyai_auth_token"]
        self.assertEqual(cookie["samesite"], "None")
        self.assertTrue(cookie["secure"])
        self.assertTrue(cookie["httponly"])


class SingleHostSpaRoutingTests(TestCase):
    def test_root_and_nested_spa_routes_serve_index_html_when_bundle_exists(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmpdir:
            dist_dir = Path(tmpdir)
            (dist_dir / "index.html").write_text("<!doctype html><html><body>StudyAI SPA</body></html>", encoding="utf-8")

            with override_settings(FRONTEND_DIST_DIR=dist_dir):
                root_resp = self.client.get("/")
                self.assertEqual(root_resp.status_code, 200)
                self.assertIn(b"StudyAI SPA", root_resp.content)
                self.assertIn("no-cache", root_resp["Cache-Control"])

                nested_resp = self.client.get("/exam/42")
                self.assertEqual(nested_resp.status_code, 200)
                self.assertIn(b"StudyAI SPA", nested_resp.content)

                # Unknown API routes or missing Vite chunks must never swallow into index.html
                api_missing = self.client.get("/api/nonexistent-endpoint-check/")
                self.assertEqual(api_missing.status_code, 404)
                asset_missing = self.client.get("/assets/missing-chunk.js")
                self.assertEqual(asset_missing.status_code, 404)

    def test_root_returns_json_status_when_frontend_bundle_absent(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmpdir:
            with override_settings(FRONTEND_DIST_DIR=Path(tmpdir)):
                resp = self.client.get("/")
                self.assertEqual(resp.status_code, 200)
                self.assertEqual(resp.json()["status"], "online")


class DatabaseUrlParsingTests(TestCase):
    def test_parses_unencoded_hash_at_and_slash_in_supabase_password(self):
        from studyai_backend.settings import _parse_postgres_database_url

        cfg = _parse_postgres_database_url(
            '"postgresql://postgres.projref:Pass@8867#Extra/Part@aws-0-ap-south-1.pooler.supabase.com:5432/postgres?sslmode=require"'
        )
        self.assertEqual(cfg["HOST"], "aws-0-ap-south-1.pooler.supabase.com")
        self.assertEqual(cfg["PORT"], "5432")
        self.assertEqual(cfg["USER"], "postgres.projref")
        self.assertEqual(cfg["PASSWORD"], "Pass@8867#Extra/Part")
        self.assertEqual(cfg["NAME"], "postgres")
        self.assertEqual(cfg["OPTIONS"].get("sslmode"), "require")

    def test_parses_pgbouncer_6543_pooler_disables_cursors(self):
        from studyai_backend.settings import _parse_postgres_database_url

        cfg = _parse_postgres_database_url(
            "postgresql://postgres.projref:CleanPass123@aws-0-ap-south-1.pooler.supabase.com:6543/postgres"
        )
        self.assertEqual(cfg["PORT"], "6543")
        self.assertEqual(cfg["CONN_MAX_AGE"], 0)
        self.assertTrue(cfg.get("DISABLE_SERVER_SIDE_CURSORS"))
        self.assertEqual(cfg["OPTIONS"].get("sslmode"), "require")
