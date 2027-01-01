from django.core.management.base import BaseCommand

from ventes.abonnements import generer_commandes_abonnements
from ventes.partages import cloturer_expires


class Command(BaseCommand):
    help = "Crée les commandes des abonnements dont la livraison approche (à lancer chaque jour, ex. via cron)."

    def handle(self, *args, **options):
        n = generer_commandes_abonnements()
        self.stdout.write(self.style.SUCCESS(f"{n} commande(s) d'abonnement créée(s)."))
        self.stdout.write(self.style.SUCCESS(f"{cloturer_expires()} achat(s) partagé(s) expiré(s)."))
