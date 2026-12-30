"""Remplit l'historique avec les actions passées, retrouvées dans les notifications déjà envoyées."""
import re
from datetime import datetime, timedelta

from django.db import migrations

TITRES = {
    "Livraison d'abonnement sautée": "saut", "Abonnement mis en pause": "pause", "Abonnement repris": "reprise",
    "Abonnement modifié": "modification", "Abonnement résilié": "resiliation",
    # actions faites par le personnel (notification envoyée au client)
    "Votre abonnement a été mis en pause": "pause", "Votre abonnement a été repris": "reprise",
    "Votre abonnement a été résilié": "resiliation",
}


def reprendre(apps, schema_editor):
    Notification = apps.get_model("ventes", "Notification")
    Evenement = apps.get_model("ventes", "EvenementAbonnement")
    existants = set(apps.get_model("ventes", "Abonnement").objects.values_list("pk", flat=True))
    vus = {}      # une même action a été notifiée à plusieurs administrateurs
    for n in Notification.objects.filter(titre__in=TITRES).order_by("date", "id"):
        numero = re.search(r"abonnement #(\d+)", n.message, re.I)
        if not numero or int(numero[1]) not in existants:
            continue
        cle = (n.titre, n.message)
        if cle in vus and n.date - vus[cle] < timedelta(seconds=10):
            continue
        vus[cle] = n.date
        livraison = re.search(r"livraison du (\d\d/\d\d/\d{4}) sautée", n.message)
        Evenement.objects.create(
            abonnement_id=int(numero[1]), type=TITRES[n.titre], date=n.date,
            date_livraison=datetime.strptime(livraison[1], "%d/%m/%Y").date() if livraison else None,
            detail="par Azirate" if n.titre.startswith("Votre") else "")


class Migration(migrations.Migration):
    dependencies = [("ventes", "0008_historique_abonnements")]
    operations = [migrations.RunPython(reprendre, migrations.RunPython.noop)]
