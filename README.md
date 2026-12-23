# Azirate – Site de vente de produits agricoles (Django)

Application web dynamique (blanc / vert) : boutique par catégorie, commandes, factures, paiements,
clients, fournisseurs, stock, rapports et tableau de bord statistique.

## Base de données
PostgreSQL, base **azirate** (configurable par variables d'environnement `DB_NAME`, `DB_USER`,
`DB_PASSWORD`, `DB_HOST`, `DB_PORT` — voir `isra/settings.py`).

## Démarrage
```bash
pip install django psycopg2-binary pillow
python manage.py migrate
python manage.py seed_demo          # données de démonstration (--reset pour tout recréer)
python manage.py runserver
```
Ouvrir http://127.0.0.1:8000/ — la boutique publique est sur /boutique/.

## Compte de démonstration (local uniquement)
Créé par `seed_demo` : utilisateur `admin`, mot de passe `azirate2026`
(modifiable via `AZIRATE_DEMO_USER` / `AZIRATE_DEMO_PASSWORD`). **À changer avant toute mise en ligne.**

## Menus
- **Tableau de bord** : KPI, évolution du CA et des commandes, répartition et évolution par catégorie,
  évolution de chaque produit dans chaque catégorie (CA ou quantités, tendance 3 mois), top 10, statuts, alertes.
- **Boutique** : catalogue public classé par catégorie, recherche.
- **Ventes** : Commandes (lignes dynamiques, statuts, génération de facture), Factures (imprimables),
  Paiements (Espèces, Orange Money, MTN MoMo…), Clients.
- **Catalogue** : Catégories (avec graphique d'évolution), Produits.
- **Stock & achats** : État du stock (calculé : initial + entrées − ventes), Approvisionnements, Fournisseurs.
- **Rapports** : ventes par période, par catégorie, par produit, par client, export CSV.
