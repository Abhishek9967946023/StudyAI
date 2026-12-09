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
