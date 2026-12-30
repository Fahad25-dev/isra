"""Copie par email de chaque notification, pour les administrateurs et pour les clients."""
import logging
import threading

from django.conf import settings
from django.core.mail import EmailMessage
from django.db import transaction

logger = logging.getLogger(__name__)


def _envoyer(email):
    try:
        email.send()
    except Exception:      # l'action est déjà enregistrée : un email en échec ne doit rien bloquer
        logger.exception("Email de notification non envoyé : %s", email.subject)


def _programmer(titre, corps, destinataires, repondre_a=None):
    """Envoie l'email une fois l'enregistrement confirmé, sans faire attendre la page."""
    email = EmailMessage(" ".join(f"[Azirate] {titre}".split()), "\n".join(corps), to=destinataires, reply_to=repondre_a)
    if settings.EMAIL_ARRIERE_PLAN:
        transaction.on_commit(lambda: threading.Thread(target=_envoyer, args=(email,)).start())
    else:
        transaction.on_commit(lambda: _envoyer(email))


def envoyer_au_client(client, titre, message, lien, details=()):
    adresse = client.adresse_email
    if not adresse:
        return
    corps = [f"Bonjour {client.nom},", "", titre, *([message] if message else [])]
    if details:
        corps += ["", *details]
    if lien and client.user_id:            # sans compte en ligne, le lien ne s'ouvrirait pas
        corps += ["", f"Voir sur le site : {settings.SITE_URL}{lien}"]
    _programmer(titre, [*corps, "", "L'équipe Azirate"], [adresse])


def envoyer_aux_admins(admins, titre, message, lien, client=None, details=()):
    destinataires = sorted({u.email for u in admins if u.email}) or [e for e in [settings.EMAIL_HOST_USER] if e]
    if not destinataires:
        return
    corps = [titre, "", message]
    if details:
        corps += ["", *details]
    if client:
        corps += ["", "Client", f"  Nom : {client.nom}", f"  Téléphone : {client.telephone or '—'}",
                  f"  Email : {client.email or '—'}"]
    if lien:
        corps += ["", f"Ouvrir dans Azirate : {settings.SITE_URL}{lien}"]
    _programmer(titre, corps, destinataires, [client.email] if client and client.email else None)
