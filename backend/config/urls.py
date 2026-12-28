"""
URL configuration for config project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.1/topics/http/urls/
"""
from django.conf import settings
from django.contrib import admin
from django.urls import include, path, re_path
from django.views.static import serve

urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/accounts/', include('accounts.urls')),
    path('api/catalog/', include('catalog.urls')),
]

# Serve the vanilla frontend files on the same origin during local development.
if settings.DEBUG:
    for html_page in (
        'registration.html',
        'login.html',
        'welcome.html',
        'admin.html',
        'search.html',
        'wishlist.html',
    ):
        urlpatterns.append(
            path(
                html_page,
                serve,
                {'document_root': settings.FRONTEND_DIR, 'path': html_page},
            )
        )
    urlpatterns += [
        re_path(
            r'^css/(?P<path>.*)$',
            serve,
            {'document_root': settings.FRONTEND_DIR / 'css'},
        ),
        re_path(
            r'^js/(?P<path>.*)$',
            serve,
            {'document_root': settings.FRONTEND_DIR / 'js'},
        ),
    ]
