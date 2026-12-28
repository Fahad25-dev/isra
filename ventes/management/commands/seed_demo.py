"""Remplit la base Azirate avec des données de démonstration.

    python manage.py seed_demo            # ajoute les données si la base est vide
    python manage.py seed_demo --reset    # efface tout et recrée
"""
import math
import os
import random
from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction

from ventes.models import (Approvisionnement, Categorie, Client, Commande, Facture, Fournisseur,
                           LigneCommande, Paiement, Produit)

# Comptes de démonstration (local uniquement) — à changer en production.
DEMO_USER = os.environ.get("AZIRATE_DEMO_USER", "admin")
DEMO_PASSWORD = os.environ.get("AZIRATE_DEMO_PASSWORD", "azirate2026")
DEMO_CLIENT_EMAIL = "client.demo@azirate.local"
DEMO_CLIENT_PASSWORD = os.environ.get("AZIRATE_DEMO_CLIENT_PASSWORD", "clientdemo2026")
# Quantité minimum à commander selon l'unité
MINIMUMS = {"kg": 5, "sac": 1, "caisse": 1, "piece": 2, "botte": 1, "litre": 2, "plateau": 1, "tonne": 1}

# nom, icône, couleur, description, [(produit, unité, prix_vente, saison_pic (mois) ou None)]
CATALOGUE = [
    ("Céréales", "bi-flower1", "#c49a26", "Riz, maïs, fonio, mil et sorgho.", [
        ("Riz local étuvé", "kg", 12000, None), ("Riz importé (sac 50 kg)", "sac", 450000, None),
        ("Maïs grain", "kg", 6000, 9), ("Fonio", "kg", 18000, 11), ("Mil", "kg", 8000, 10), ("Sorgho", "kg", 7000, 10)]),
    ("Légumes", "bi-flower2", "#2e9e4f", "Légumes frais de saison.", [
        ("Tomate", "kg", 10000, 2), ("Oignon", "kg", 9000, 4), ("Piment", "kg", 15000, 8),
        ("Aubergine locale", "kg", 7000, 7), ("Gombo", "kg", 12000, 8), ("Chou", "piece", 8000, 1), ("Carotte", "kg", 11000, 1)]),
    ("Fruits", "bi-apple", "#ef6c00", "Fruits tropicaux frais.", [
        ("Mangue", "caisse", 60000, 5), ("Ananas", "piece", 10000, 3), ("Banane plantain", "botte", 35000, None),
        ("Orange", "caisse", 70000, 12), ("Avocat", "kg", 14000, 7), ("Papaye", "piece", 8000, None)]),
    ("Tubercules", "bi-egg-fried", "#8d6e63", "Manioc, igname, patate douce…", [
        ("Manioc", "kg", 4000, None), ("Patate douce", "kg", 5000, 11), ("Igname", "kg", 9000, 9),
        ("Pomme de terre", "kg", 10000, 3), ("Taro", "kg", 7000, 10)]),
    ("Légumineuses & oléagineux", "bi-circle-square", "#7cb342", "Arachide, niébé, soja, sésame.", [
        ("Arachide décortiquée", "kg", 16000, 11), ("Haricot niébé", "kg", 14000, 10),
        ("Soja", "kg", 12000, 11), ("Sésame", "kg", 20000, 12)]),
    ("Produits d'élevage", "bi-egg", "#f9a825", "Œufs, lait, volaille et miel.", [
        ("Œufs (plateau de 30)", "plateau", 45000, None), ("Lait frais", "litre", 12000, 8),
        ("Poulet local", "piece", 70000, 12), ("Miel naturel", "litre", 80000, 5)]),
    ("Huiles & transformés", "bi-droplet", "#d84315", "Produits transformés localement.", [
        ("Huile de palme", "litre", 25000, 3), ("Beurre de karité", "kg", 30000, 7),
        ("Gari (farine de manioc)", "kg", 9000, None), ("Farine de fonio", "kg", 22000, None)]),
    ("Semences & intrants", "bi-tree", "#00897b", "Pour les producteurs : semences, engrais, compost.", [
        ("Semences de riz NERICA", "kg", 15000, 5), ("Engrais NPK 15-15-15", "sac", 380000, 6),
        ("Urée 46 %", "sac", 350000, 7), ("Compost organique", "sac", 60000, 5)]),
]

CLIENTS = [
    ("Marché Madina – Mme Camara", "detaillant", "Conakry"), ("Supermarché Prima Center", "entreprise", "Conakry"),
    ("Hôtel Kaloum", "restaurant", "Conakry"), ("Restaurant Le Damier", "restaurant", "Conakry"),
    ("Grossiste Diallo & Frères", "grossiste", "Kindia"), ("Mamadou Bah", "particulier", "Labé"),
    ("Fatoumata Sylla", "particulier", "Conakry"), ("Coopérative Wassa", "grossiste", "Kankan"),
    ("Cantine scolaire Ratoma", "entreprise", "Conakry"), ("Aïssatou Barry", "particulier", "Mamou"),
    ("Boutique Bonfi", "detaillant", "Conakry"), ("ONG Nutrition Plus", "entreprise", "Boké"),
    ("Mariama Condé", "particulier", "Kindia"), ("Hôtel Riviera", "restaurant", "Conakry"),
    ("Ibrahima Touré", "particulier", "Nzérékoré"), ("Dépôt Matoto", "grossiste", "Conakry"),
    ("Kadiatou Keita", "particulier", "Kankan"), ("Agro-Business Faranah", "entreprise", "Faranah"),
]

FOURNISSEURS = [
    ("Coopérative rizicole de Koba", "Boké"), ("Union des maraîchers du Fouta", "Labé"),
    ("Groupement fruitier de Kindia", "Kindia"), ("Ferme avicole de Dubréka", "Dubréka"),
    ("Coopérative des femmes de Kankan", "Kankan"), ("AgroIntrants Guinée SARL", "Conakry"),
]


class Command(BaseCommand):
    help = "Crée des données de démonstration (catégories, produits, clients, commandes sur 18 mois…)."

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true", help="Supprime toutes les données avant de recréer.")
        parser.add_argument("--mois", type=int, default=18)

    @transaction.atomic
    def handle(self, *args, reset=False, mois=18, **kw):
        random.seed(42)
        User = get_user_model()
        if not User.objects.filter(username=DEMO_USER).exists():
            User.objects.create_superuser(DEMO_USER, "", DEMO_PASSWORD)
            self.stdout.write(self.style.SUCCESS(f"Utilisateur « {DEMO_USER} » créé (voir README pour le mot de passe)."))

        if reset:
            for m in (Paiement, Facture, LigneCommande, Commande, Approvisionnement, Produit, Categorie, Client, Fournisseur):
                m.objects.all().delete()
        elif Produit.objects.exists():
            self.stdout.write("Des données existent déjà : utilisez --reset pour tout recréer.")
            return

        produits = []
        for nom, icone, couleur, desc, items in CATALOGUE:
            cat = Categorie.objects.create(nom=nom, icone=icone, couleur=couleur, description=desc)
            for pnom, unite, prix, pic in items:
                p = Produit.objects.create(
                    nom=pnom, categorie=cat, unite=unite, prix_vente=prix,
                    prix_achat=round(prix * random.uniform(0.6, 0.75), -2),
                    stock_initial=random.randint(80, 300), seuil_alerte=random.choice([10, 20, 30]),
                    quantite_min=MINIMUMS.get(unite, 1),
                    description=f"{pnom} de qualité, sélectionné auprès de producteurs locaux.",
                )
                p.pic, p.popularite = pic, random.uniform(0.5, 1.6)
                produits.append(p)

        clients = [Client.objects.create(nom=n, type_client=t, ville=v, telephone=f"+224 6{random.randint(10, 69)} "
                                         f"{random.randint(10, 99)} {random.randint(10, 99)} {random.randint(10, 99)}")
                   for n, t, v in CLIENTS]
        demo = User.objects.filter(username=DEMO_CLIENT_EMAIL).first() or User.objects.create_user(
            DEMO_CLIENT_EMAIL, DEMO_CLIENT_EMAIL, DEMO_CLIENT_PASSWORD, first_name="Fatoumata Sylla")
        Client.objects.filter(nom="Fatoumata Sylla").update(user=demo, email=DEMO_CLIENT_EMAIL)
        fournisseurs = [Fournisseur.objects.create(nom=n, ville=v, contact="Responsable commercial",
                                                   telephone=f"+224 62{random.randint(0, 9)} {random.randint(10, 99)} "
                                                             f"{random.randint(10, 99)} {random.randint(10, 99)}")
                        for n, v in FOURNISSEURS]

        today = date.today()
        debut = (today.replace(day=1) - timedelta(days=30 * (mois - 1))).replace(day=1)

        def poids(p, d, idx):
            """Saisonnalité + croissance + popularité."""
            w = p.popularite * (1 + 0.035 * idx)
            if p.pic:
                ecart = min(abs(d.month - p.pic), 12 - abs(d.month - p.pic))
                w *= 0.45 + 1.6 * math.exp(-(ecart ** 2) / 3)
            return w

        lignes, commandes, appros = [], [], []
        d, idx = debut, 0
        while d <= today:
            fin_mois = (d.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
            jours = (min(fin_mois, today) - d).days + 1
            nb_cmd = int((22 + idx * 1.6) * random.uniform(0.85, 1.15) * (1.15 if d.month in (12, 4) else 1))
            nb_cmd = max(3, int(nb_cmd * jours / fin_mois.day))
            poids_mois = [poids(p, d, idx) for p in produits]
            for _ in range(nb_cmd):
                jour = d + timedelta(days=random.randrange(jours))
                age = (today - jour).days
                if age > 20:
                    statut = random.choices([Commande.LIVREE, Commande.ANNULEE], [0.93, 0.07])[0]
                elif age > 5:
                    statut = random.choice([Commande.LIVREE, Commande.LIVREE, Commande.EN_LIVRAISON, Commande.CONFIRMEE])
                else:
                    statut = random.choice([Commande.EN_ATTENTE, Commande.CONFIRMEE, Commande.EN_ATTENTE])
                client = random.choice(clients)
                cmd = Commande(client=client, date=jour, statut=statut, adresse_livraison=client.ville)
                cmd._lignes = []
                for p in set(random.choices(produits, weights=poids_mois, k=random.randint(1, 5))):
                    gros = client.type_client in ("grossiste", "entreprise", "restaurant")
                    base = {"sac": 2, "caisse": 3, "plateau": 3, "piece": 6, "botte": 3, "litre": 8}.get(p.unite, 15)
                    q = max(1, round(base * random.uniform(0.5, 2.0) * (2.5 if gros else 1)))
                    prix = Decimal(round(float(p.prix_vente) * random.uniform(0.95, 1.05), -2))
                    cmd._lignes.append(LigneCommande(produit=p, quantite=q, prix_unitaire=prix))
                commandes.append(cmd)
            # approvisionnements mensuels
            for p, w in zip(produits, poids_mois):
                appros.append(Approvisionnement(
                    fournisseur=random.choice(fournisseurs), produit=p, date=d + timedelta(days=random.randrange(jours)),
                    quantite=round(w * {"sac": 9, "caisse": 12, "plateau": 12, "piece": 30, "botte": 12, "litre": 30}
                                   .get(p.unite, 60) * random.uniform(1.1, 1.45)),
                    prix_unitaire=p.prix_achat, reference=f"BL-{d:%y%m}-{p.pk:03d}"))
            d, idx = fin_mois + timedelta(days=1), idx + 1

        commandes.sort(key=lambda c: c.date)
        Commande.objects.bulk_create(commandes)
        for c in commandes:
            c.numero = f"CMD-{c.date:%Y}-{c.pk:05d}"
            for l in c._lignes:
                l.commande = c
                lignes.append(l)
        Commande.objects.bulk_update(commandes, ["numero"])
        LigneCommande.objects.bulk_create(lignes)
        Approvisionnement.objects.bulk_create(appros)

        factures, paiements = [], []
        for c in commandes:
            if c.statut in (Commande.LIVREE, Commande.EN_LIVRAISON, Commande.CONFIRMEE):
                total = sum(l.quantite * l.prix_unitaire for l in c._lignes)
                age = (today - c.date).days
                r = random.random()
                if age > 45:
                    part = 1 if r < 0.92 else (0.5 if r < 0.97 else 0)
                elif age > 10:
                    part = 1 if r < 0.6 else (0.5 if r < 0.8 else 0)
                else:
                    part = 1 if r < 0.25 else 0
                statut = Facture.PAYEE if part == 1 else (Facture.PARTIELLE if part else Facture.IMPAYEE)
                f = Facture(commande=c, date_emission=c.date, date_echeance=c.date + timedelta(days=30), statut=statut)
                f._paiement = (Decimal(total) * Decimal(str(part))).quantize(Decimal("1")) if part else None
                factures.append(f)
        Facture.objects.bulk_create(factures)
        for f in factures:
            f.numero = f"FAC-{f.date_emission:%Y}-{f.pk:05d}"
            if f._paiement:
                paiements.append(Paiement(facture=f, montant=f._paiement,
                                          date=min(today, f.date_emission + timedelta(days=random.randint(0, 20))),
                                          mode=random.choice([m for m, _ in Paiement.MODES])))
        Facture.objects.bulk_update(factures, ["numero"])
        Paiement.objects.bulk_create(paiements)

        self.stdout.write(self.style.SUCCESS(
            f"OK : {Categorie.objects.count()} catégories, {len(produits)} produits, {len(clients)} clients, "
            f"{len(commandes)} commandes, {len(factures)} factures, {len(paiements)} paiements."))
