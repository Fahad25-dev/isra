"""Contrôle d'accès : la gestion est réservée au personnel, l'espace client aux clients."""
from functools import wraps

from django.contrib.auth.mixins import AccessMixin
from django.contrib.auth.views import redirect_to_login
from django.shortcuts import redirect


def _refuser(request):
    if not request.user.is_authenticated:
        return redirect_to_login(request.get_full_path())
    return redirect("mon_profil")             # un client connecté va vers son profil


class StaffRequiredMixin(AccessMixin):
    def dispatch(self, request, *args, **kwargs):
        if not (request.user.is_authenticated and request.user.is_staff):
            return _refuser(request)
        return super().dispatch(request, *args, **kwargs)


def staff_required(vue):
    @wraps(vue)
    def wrapper(request, *args, **kwargs):
        if not (request.user.is_authenticated and request.user.is_staff):
            return _refuser(request)
        return vue(request, *args, **kwargs)
    return wrapper
