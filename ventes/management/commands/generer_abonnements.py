from django.core.management.base import BaseCommand

from ventes.abonnements import generer_commandes_abonnements


class Command(BaseCommand):
    help = "Crée les commandes des abonnements dont la livraison approche (à lancer chaque jour, ex. via cron)."

    def handle(self, *args, **options):
        n = generer_commandes_abonnements()
        self.stdout.write(self.style.SUCCESS(f"{n} commande(s) d'abonnement créée(s)."))
