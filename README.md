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

## Comptes de démonstration (local uniquement)
Créés par `seed_demo` — **à changer avant toute mise en ligne** :
- Gestion : utilisateur `admin`, mot de passe `azirate2026` (`AZIRATE_DEMO_USER` / `AZIRATE_DEMO_PASSWORD`).
- Client : `client.demo@azirate.local`, mot de passe `clientdemo2026` (`AZIRATE_DEMO_CLIENT_PASSWORD`),
  relié au client « Fatoumata Sylla ».

## Site client et commandes en ligne
- **Boutique** (`/boutique/`) : produits par catégorie, quantité choisie (jamais sous la *quantité minimum*
  définie sur chaque produit, ni au-delà du stock), panier.
- **Inscription** (`/inscription/`) puis **Mon espace** (`/mon-compte/`) : chaque client ne voit que ses commandes.
- **Commande** : confirmée **automatiquement** (pas d'étape de validation) ; la facture et le reçu sont créés
  aussitôt et le client peut payer tout de suite. Les administrateurs sont notifiés.
- Le client peut annuler tant qu'aucun paiement n'est envoyé et que la livraison n'a pas commencé.
- **Paiement** déclaré par le client (Orange Money, MTN MoMo, virement, espèces) → « en vérification » ;
  l'admin confirme ou rejette depuis la facture → client notifié.
- Les notifications (cloche) se mettent à jour toutes les 20 secondes, sans recharger la page.
- Instructions de paiement affichées au client : `AZIRATE_PAIEMENT` dans `isra/settings.py`.
- Les pages de gestion sont réservées aux comptes « staff » ; un client connecté est renvoyé vers son espace.

## Utilisateurs et rôles
Menu **Administration → Utilisateurs** (`/utilisateurs/`), visible uniquement des administrateurs :
- **Administrateur** : accès complet, y compris la gestion des comptes.
- **Gestionnaire** : commandes, produits, stock, factures, rapports — pas la gestion des comptes.
- **Client** : site client uniquement (une fiche client est créée et reliée au compte).

Créer, modifier, changer le rôle, désactiver/réactiver, réinitialiser le mot de passe (choisi ou généré,
affiché une seule fois), supprimer (la fiche client et ses commandes sont conservées).
Garde-fous : on ne peut ni se rétrograder, ni se désactiver, ni se supprimer soi-même, et il reste toujours
au moins un administrateur actif.

Sur le site client, « Se connecter » et « Créer un compte » ouvrent une fenêtre (modal) ; un compte créé
depuis le site est **toujours un compte client**.

## Menus
- **Tableau de bord** : KPI, évolution du CA et des commandes, répartition et évolution par catégorie,
  évolution de chaque produit dans chaque catégorie (CA ou quantités, tendance 3 mois), top 10, statuts, alertes.
- **Boutique** : catalogue public classé par catégorie, recherche.
- **Ventes** : Commandes (lignes dynamiques, statuts, génération de facture), Factures (imprimables),
  Paiements (Espèces, Orange Money, MTN MoMo…), Clients.
- **Catalogue** : Catégories (avec graphique d'évolution), Produits.
- **Stock & achats** : État du stock (calculé : initial + entrées − ventes), Approvisionnements, Fournisseurs.
- **Rapports** : ventes par période, par catégorie, par produit, par client, export CSV.
