from django.urls import path
from django.views.generic import RedirectView

from . import abonnements as ab
from . import client_views as c
from . import mot_de_passe as mdp
from . import partages as pa
from . import utilisateurs as u
from . import views as v


def crud(prefix, liste, create, update, delete, detail=None):
    urls = [
        path(f"{prefix}s/", liste.as_view(), name=f"{prefix}_list"),
        path(f"{prefix}s/nouveau/", create.as_view(), name=f"{prefix}_create"),
        path(f"{prefix}s/<int:pk>/modifier/", update.as_view(), name=f"{prefix}_update"),
        path(f"{prefix}s/<int:pk>/supprimer/", delete.as_view(), name=f"{prefix}_delete"),
    ]
    if detail:
        urls.append(path(f"{prefix}s/<int:pk>/", detail.as_view(), name=f"{prefix}_detail"))
    return urls


urlpatterns = [
    path("", v.DashboardView.as_view(), name="dashboard"),
    # ---------------- site client
    path("boutique/", c.boutique, name="boutique"),
    path("panier/", c.panier, name="panier"),
    path("panier/ajouter/<int:pk>/", c.panier_ajouter, name="panier_ajouter"),
    path("panier/retirer/<int:pk>/", c.panier_retirer, name="panier_retirer"),
    path("panier/maj/", c.panier_maj, name="panier_maj"),
    path("panier/commander/", c.commander, name="commander"),
    path("inscription/", c.inscription, name="inscription"),
    path("mon-compte/", RedirectView.as_view(pattern_name="mon_profil")),       # ancienne page « Mon espace »
    path("mon-compte/profil/", c.mon_profil, name="mon_profil"),
    path("mon-compte/mot-de-passe/lien/", mdp.envoyer_lien, name="mot_de_passe_lien"),
    path("mot-de-passe/<uidb64>/<token>/", mdp.NouveauMotDePasse.as_view(), name="mot_de_passe_nouveau"),
    path("mon-compte/commandes/", c.mes_commandes, name="mes_commandes"),
    path("mon-compte/commandes/<int:pk>/", c.client_commande, name="client_commande"),
    path("mon-compte/commandes/<int:pk>/annuler/", c.client_annuler, name="client_annuler"),
    path("mon-compte/commandes/<int:pk>/payer/", c.client_payer, name="client_payer"),
    path("mon-compte/abonnements/", ab.mes_abonnements, name="mes_abonnements"),
    path("mon-compte/abonnements/creer/", ab.abonnement_creer, name="abonnement_creer"),
    path("mon-compte/abonnements/<int:pk>/modifier/", ab.abonnement_modifier, name="abonnement_modifier"),
    path("mon-compte/abonnements/<int:pk>/<str:action>/", ab.abonnement_action, name="abonnement_action"),
    path("mon-compte/partages/", pa.mes_partages, name="mes_partages"),
    path("mon-compte/partages/nouveau/<int:pk>/", pa.partage_creer, name="partage_creer"),
    path("mon-compte/partages/<int:pk>/", pa.partage_accepter, name="partage_accepter"),
    path("mon-compte/partages/<int:pk>/annuler/", pa.partage_annuler, name="partage_annuler"),
    path("notifications/", c.notifications, name="notifications"),
    path("notifications/<int:pk>/", c.notification_ouvrir, name="notification_ouvrir"),
    path("notifications/tout-lire/", c.notifications_tout_lire, name="notifications_tout_lire"),
    path("notifications/compteur/", c.notifications_compteur, name="notifications_compteur"),
    # ---------------- gestion (personnel)
    path("stock/", v.StockView.as_view(), name="stock"),
    path("rapports/", v.RapportView.as_view(), name="rapports"),
    # commandes (formulaire avec lignes)
    path("commandes/", v.CommandeList.as_view(), name="commande_list"),
    path("commandes/nouvelle/", v.CommandeFormView.as_view(), name="commande_create"),
    path("commandes/<int:pk>/", v.CommandeDetail.as_view(), name="commande_detail"),
    path("commandes/<int:pk>/modifier/", v.CommandeFormView.as_view(), name="commande_update"),
    path("commandes/<int:pk>/supprimer/", v.CommandeDelete.as_view(), name="commande_delete"),
    path("commandes/<int:pk>/statut/", v.commande_statut, name="commande_statut"),
    path("commandes/<int:pk>/rembourse/", v.commande_rembourse, name="commande_rembourse"),
    path("commandes/<int:pk>/facturer/", v.commande_facturer, name="commande_facturer"),
    path("commandes/<int:pk>/valider/", v.commande_valider, name="commande_valider"),
    path("commandes/<int:pk>/refuser/", v.commande_refuser, name="commande_refuser"),
    path("abonnements/", ab.abonnement_list, name="abonnement_list"),
    path("abonnements/generer/", ab.abonnement_generer, name="abonnement_generer"),
    path("abonnements/<int:pk>/<str:action>/", ab.abonnement_gerer, name="abonnement_gerer"),
    path("partages/", pa.partage_list, name="partage_list"),
    path("partages/<int:pk>/annuler/", pa.partage_gerer_annuler, name="partage_gerer_annuler"),
    path("paiements/<int:pk>/verifier/", v.paiement_verifier, name="paiement_verifier"),
    *crud("categorie", v.CategorieList, v.CategorieCreate, v.CategorieUpdate, v.CategorieDelete, v.CategorieDetail),
    *crud("produit", v.ProduitList, v.ProduitCreate, v.ProduitUpdate, v.ProduitDelete, v.ProduitDetail),
    path("promotions/masquer/", v.promotion_masquer, name="promotion_masquer"),
    *crud("promotion", v.PromotionList, v.PromotionCreate, v.PromotionUpdate, v.PromotionDelete),
    *crud("client", v.ClientList, v.ClientCreate, v.ClientUpdate, v.ClientDelete, v.ClientDetail),
    *crud("fournisseur", v.FournisseurList, v.FournisseurCreate, v.FournisseurUpdate, v.FournisseurDelete),
    *crud("approvisionnement", v.ApproList, v.ApproCreate, v.ApproUpdate, v.ApproDelete),
    *crud("facture", v.FactureList, v.FactureCreate, v.FactureUpdate, v.FactureDelete, v.FactureDetail),
    *crud("paiement", v.PaiementList, v.PaiementCreate, v.PaiementUpdate, v.PaiementDelete),
    # Utilisateurs (administrateurs uniquement)
    path("utilisateurs/", u.utilisateur_list, name="utilisateur_list"),
    path("utilisateurs/nouveau/", u.utilisateur_create, name="utilisateur_create"),
    path("utilisateurs/<int:pk>/", u.utilisateur_update, name="utilisateur_update"),
    path("utilisateurs/<int:pk>/mot-de-passe/", u.utilisateur_mot_de_passe, name="utilisateur_mot_de_passe"),
    path("utilisateurs/<int:pk>/activer/", u.utilisateur_activer, name="utilisateur_activer"),
    path("utilisateurs/<int:pk>/supprimer/", u.utilisateur_delete, name="utilisateur_delete"),
]
