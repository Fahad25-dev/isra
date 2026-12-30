from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path

from ventes.client_views import connexion

urlpatterns = [
    path("admin/", admin.site.urls),
    path("connexion/", connexion, name="login"),
    path("deconnexion/", auth_views.LogoutView.as_view(), name="logout"),
    path("", include("ventes.urls")),
] + static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
