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
- **Inscription** (`/inscription/`) puis **Profil** (`/mon-compte/profil/`) : chaque client ne voit que ses commandes.
- **Commande** : confirmée **automatiquement** (pas d'étape de validation) ; la facture et le reçu sont créés
  aussitôt et le client peut payer tout de suite. Les administrateurs sont notifiés.
- Le client peut annuler tant qu'aucun paiement n'est envoyé et que la livraison n'a pas commencé.
- Le client déclare son **paiement** (Orange Money, MTN MoMo, virement, espèces) : il est **confirmé automatiquement**, sans validation côté admin. La facture passe à « Payée », et le client comme l'admin sont notifiés.
- Les notifications (cloche) se mettent à jour toutes les 20 secondes, sans recharger la page.
- Instructions de paiement affichées au client : `AZIRATE_PAIEMENT` dans `isra/settings.py`.
- Les pages de gestion sont réservées aux comptes « staff » ; un client connecté est renvoyé vers son espace.

## Livraison (Conakry uniquement) et annulation

- **Au panier**, le client choisit :
  - une livraison **programmée** (date et créneau matin, après-midi ou soir, au moins 4 h à l'avance) ou une livraison **express** (sous 2 à 4 h, de 8 h à 16 h) ;
  - sa **commune de Conakry** et son adresse.
- Il doit cocher **deux confirmations** avant de commander : la livraison se fait à Conakry, et il accepte les conditions d'annulation des produits frais.
- **Délais d'annulation** (grille « produits frais ») :

  | Livraison | Moment de l'annulation | Remboursement |
  |---|---|---|
  | Programmée | plus de 12 h avant le créneau | 100 % |
  | Programmée | entre 12 h et 3 h avant le créneau, ou commande déjà « En préparation » | 85 % (15 % retenus) |
  | Programmée | moins de 3 h avant le créneau | annulation impossible |
  | Express | dans les 15 min suivant la commande | 100 % |
  | Express | ensuite, jusqu'au départ du livreur | 85 % (15 % retenus) |
  | Toutes | dès que la commande est « En livraison » | annulation impossible |

  Le pourcentage s'applique aux sommes déjà payées. Le reçu indique l'heure limite de l'annulation gratuite.
- **Nouveau statut** « En préparation » entre « Confirmée » et « En livraison ».
- **Annulation par l'admin** (statut « Annulée ») : elle rembourse 100 % des sommes payées. La fiche commande affiche le montant à rembourser, avec un bouton « Marquer comme remboursé ».

## Abonnements

- Au panier, « Recevoir ce panier régulièrement » propose une livraison **chaque semaine** (jour au choix) ou **chaque mois** (jour 1 à 28).
- Chaque commande est créée **2 jours avant la livraison**, au prix du moment, promotions comprises. Le client et l'admin sont notifiés.
- **Côté client** (« Mes abonnements ») : modifier le rythme, le créneau, l'adresse ou les quantités ; ajouter des produits (fenêtre de sélection) ou en retirer ; sauter une livraison ; mettre en pause ; résilier. Le bouton « Historique et factures » montre, mois par mois, les factures (payées ou à payer), les livraisons sautées, les pauses et les changements, avec des filtres ; il reste visible pour les abonnements résiliés.
- **Côté admin** (Ventes → Abonnements) : liste, filtres, pause, reprise, résiliation, et un bouton « Générer les commandes à venir ».
- La création des commandes est lancée à chaque ouverture du tableau de bord, du profil client et des pages d'abonnements. En production, planifiez-la aussi chaque jour :

  ```bash
  python3 manage.py generer_abonnements
  ```

## Achats partagés

Un client qui veut moins que la quantité minimum d'un produit peut la partager avec **un** autre client.
- **Lancer** : dans la boutique, « Moins de 20 kg ? Partager ». Le client indique sa part, son adresse et son créneau. Les autres clients sont notifiés par la cloche du site, et la boutique affiche la part à prendre directement sur le produit. Les achats partagés n'envoient aucun email.
- **Accepter** : le premier client qui accepte prend exactement le reste. Une commande et une facture sont créées pour chacun, livrées 2 jours plus tard ; chacun paie uniquement sa part.
- **Anonymat** : aucun client ne voit le nom, l'adresse ou la commande de l'autre. L'admin voit les deux (Ventes → Achats partagés, et sur chaque fiche commande).
- Le prix est fixé au lancement, promotions comprises. Sans réponse en 7 jours, la demande expire. Le client peut la retirer avant, l'admin aussi.
- Un client peut lancer 3 demandes par jour. Le stock n'est pas réservé pendant la recherche : il est vérifié à l'acceptation.
- Si l'un des deux annule ensuite sa commande, l'autre commande est conservée et l'admin est prévenu.
- Réglages : `DUREE_JOURS`, `DELAI_LIVRAISON` et `MAX_DEMANDES` dans `AchatPartage` (`ventes/models.py`). Les demandes expirées sont fermées à l'ouverture des pages concernées et par `generer_abonnements`.

## Promotions

Menu **Catalogue → Promotions** :
- Pour créer une promotion, indiquez un nom, une accroche, une remise en %, une date et heure de **début** et de **fin**, puis cochez les produits concernés. Une liste filtrable affiche le prix remisé de chaque produit.
- Pendant la période, les produits apparaissent dans le bandeau **« Promotions en cours »** en haut de la boutique. Le bandeau défile tout seul et chaque produit a une barre de progression du temps écoulé avec un compte à rebours. La barre devient rouge quand il reste moins de 24 h.
- Le prix remisé s'applique automatiquement au panier et à la commande.
- Si un produit est dans plusieurs promotions, la plus forte remise s'applique.
- Pour suspendre une promotion sans la supprimer, décochez « Active ».
- Le bouton **« Masquer du bandeau »** de la liste des promotions sert à cocher un ou plusieurs produits qui ne s'afficheront pas dans le bandeau du site. Leur remise reste appliquée au panier.
- Sur le site, le bouton **« Voir tout »** du bandeau affiche tous les produits en promotion d'un coup, en grille. « Faire défiler » revient au défilement, et le navigateur retient le choix.

## Profil (client)

Le menu **« Profil »** (`/mon-compte/profil/`) permet au client de changer à tout moment son nom, son type, son téléphone, son email, sa ville et son adresse. Changer l'email (identifiant de connexion) demande le mot de passe actuel. L'adresse des abonnements en cours se modifie dans « Mes abonnements ».

**Mot de passe** : le bouton « Recevoir le lien par email » envoie un lien valable 1 heure, utilisable une seule fois. L'envoi passe par Gmail : copiez `.env.example` en `.env`, puis renseignez `EMAIL_HOST_USER` et `EMAIL_HOST_PASSWORD` (un *mot de passe d'application* Google). Le fichier `.env` n'est jamais envoyé sur Git. Pour voir les emails dans le terminal sans les envoyer : `EMAIL_BACKEND=django.core.mail.backends.console.EmailBackend`.

## Connexion

Pas de page de connexion séparée : `/connexion/` ouvre une fenêtre sur la boutique. Le personnel arrive ensuite dans la gestion (ou sur la page demandée), le client reste sur le site.

## Emails aux clients

Chaque notification du client part aussi par email. Pour les actions du personnel : commande créée, modifiée (avec le détail), supprimée, changement de statut, annulation et remboursement ; facture créée, modifiée ou supprimée ; paiement enregistré, modifié, vérifié ou retiré ; abonnement mis en pause, repris ou résilié. Un client sans compte en ligne reçoit l'email si sa fiche a une adresse. Les changements faits dans `/admin/` (administration Django) ne préviennent pas le client.

## Emails aux administrateurs

Chaque notification de la cloche des administrateurs part aussi par email : nouvelle commande, commande annulée, paiement, nouvel abonnement, commande d'abonnement créée ou impossible, abonnement modifié, mis en pause, repris, sauté ou résilié, nouveau client.
- Destinataires : les comptes actifs du personnel qui ont un email (Administration → Utilisateurs). Si aucun n'en a, l'adresse `EMAIL_HOST_USER`.
- Répondre à l'email écrit directement au client.
- `SITE_URL` (dans `.env`) est l'adresse du site utilisée dans les liens : à changer à la mise en ligne.
- Un email en échec ne bloque jamais le client : l'erreur est écrite dans le journal du serveur.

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
