"""Copie par email de chaque notification destinée aux administrateurs."""
import logging
import threading

from django.conf import settings
from django.core.mail import EmailMessage
from django.db import transaction

logger = logging.getLogger(__name__)


def _envoyer(email):
    try:
        email.send()
    except Exception:      # l'action du client est déjà enregistrée : un email en échec ne doit rien bloquer
        logger.exception("Email aux administrateurs non envoyé : %s", email.subject)


def envoyer_aux_admins(admins, titre, message, lien, client=None, details=()):
    """Envoie l'email une fois l'enregistrement confirmé, sans faire attendre le client."""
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
    email = EmailMessage(" ".join(f"[Azirate] {titre}".split()), "\n".join(corps), to=destinataires,
                         reply_to=[client.email] if client and client.email else None)
    if settings.EMAIL_ARRIERE_PLAN:
        transaction.on_commit(lambda: threading.Thread(target=_envoyer, args=(email,)).start())
    else:
        transaction.on_commit(lambda: _envoyer(email))
