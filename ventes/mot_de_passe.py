"""Changement de mot de passe par email : le client reçoit un lien valable une heure et une seule fois."""
import logging
from smtplib import SMTPException

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.tokens import default_token_generator
from django.contrib.auth.views import PasswordResetConfirmView
from django.core.mail import send_mail
from django.shortcuts import redirect
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from django.views.decorators.http import require_POST

logger = logging.getLogger(__name__)
ATTENTE = 60                      # secondes entre deux envois
DERNIER_ENVOI = "mdp_lien_envoye"  # clé de session


@login_required
@require_POST
def envoyer_lien(request):
    """Bouton « Recevoir le lien par email » du profil."""
    user = request.user
    if not user.email:
        messages.error(request, "Enregistrez d'abord votre email dans « Mes informations ».")
        return redirect("mon_profil")
    maintenant = timezone.now().timestamp()
    if maintenant - request.session.get(DERNIER_ENVOI, 0) < ATTENTE:
        messages.info(request, "Un lien vient déjà d'être envoyé. Patientez une minute avant d'en demander un autre.")
        return redirect("mon_profil")
    lien = request.build_absolute_uri(reverse("mot_de_passe_nouveau", args=[
        urlsafe_base64_encode(force_bytes(user.pk)), default_token_generator.make_token(user)]))
    contexte = {"nom": user.first_name or user.username, "lien": lien,
                "minutes": settings.PASSWORD_RESET_TIMEOUT // 60}
    try:
        send_mail("Changer votre mot de passe Azirate", render_to_string("emails/mot_de_passe.txt", contexte),
                  None, [user.email], html_message=render_to_string("emails/mot_de_passe.html", contexte))
    except (SMTPException, OSError):
        logger.exception("Envoi du lien de changement de mot de passe impossible")
        messages.error(request, "L'email n'a pas pu être envoyé. Réessayez plus tard.")
        return redirect("mon_profil")
    request.session[DERNIER_ENVOI] = maintenant
    messages.success(request, f"Un lien a été envoyé à {user.email}. Ouvrez-le pour choisir votre nouveau mot de "
                              "passe. Pensez à regarder dans les spams.")
    return redirect("mon_profil")


class NouveauMotDePasse(PasswordResetConfirmView):
    """Page ouverte par le lien reçu : saisie du nouveau mot de passe."""
    template_name = "client/mot_de_passe.html"

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        for f in form.fields.values():
            f.widget.attrs["class"] = "form-control"
        return form

    def form_valid(self, form):
        connecte = self.request.user == self.user
        super().form_valid(form)                      # enregistre et rend le lien inutilisable
        if connecte:
            update_session_auth_hash(self.request, self.user)      # reste connecté sur cet appareil
            messages.success(self.request, "Votre mot de passe a été changé.")
            return redirect("mon_profil")
        messages.success(self.request, "Votre mot de passe a été changé. Connectez-vous avec le nouveau.")
        return redirect("login")

    def get_success_url(self):
        return reverse("login")
