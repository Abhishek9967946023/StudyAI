"""
=============================================================================
StudyAI — Main Project URL Configuration
=============================================================================
Routes URLs to the Django admin, StudyAI REST API, and optional bundled
React SPA entry point for single-host full-stack deployments (e.g. Render).
Allows administrative URL path obfuscation via DJANGO_ADMIN_URL_PATH.
=============================================================================
"""

import os
from pathlib import Path
from django.conf import settings
from django.contrib import admin
from django.http import HttpResponse, JsonResponse
from django.urls import path, include, re_path

admin_path = os.environ.get('DJANGO_ADMIN_URL_PATH', 'admin/').strip('/') + '/'


def serve_spa_view(request, resource=''):
    """Serves bundled React index.html for client routes, or API status JSON when absent."""
    dist_dir = getattr(settings, 'FRONTEND_DIST_DIR', None)
    index_path = Path(dist_dir) / 'index.html' if dist_dir else None
    if index_path and index_path.is_file():
        response = HttpResponse(
            index_path.read_text(encoding='utf-8'),
            content_type='text/html; charset=utf-8',
        )
        response['Cache-Control'] = 'no-cache, no-store, must-revalidate'
        return response
    return JsonResponse({
        "service": "StudyAI Educational Intelligence Engine",
        "status": "online",
        "health": "/api/health/",
    })


urlpatterns = [
    # Built-in Django Admin Interface (configurable path for security)
    path(admin_path, admin.site.urls),

    # StudyAI REST API Endpoints
    path('api/', include('api.urls')),

    # Bundled React SPA Fallback (excludes API, static, media, and Vite asset paths)
    re_path(r'^(?!api/|static/|media/|assets/).*$', serve_spa_view, name='spa_entry'),
]
