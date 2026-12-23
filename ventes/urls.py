from django.urls import path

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
    path("boutique/", v.BoutiqueView.as_view(), name="boutique"),
    path("stock/", v.StockView.as_view(), name="stock"),
    path("rapports/", v.RapportView.as_view(), name="rapports"),
    # commandes (formulaire avec lignes)
    path("commandes/", v.CommandeList.as_view(), name="commande_list"),
    path("commandes/nouvelle/", v.CommandeFormView.as_view(), name="commande_create"),
    path("commandes/<int:pk>/", v.CommandeDetail.as_view(), name="commande_detail"),
    path("commandes/<int:pk>/modifier/", v.CommandeFormView.as_view(), name="commande_update"),
    path("commandes/<int:pk>/supprimer/", v.CommandeDelete.as_view(), name="commande_delete"),
    path("commandes/<int:pk>/statut/", v.commande_statut, name="commande_statut"),
    path("commandes/<int:pk>/facturer/", v.commande_facturer, name="commande_facturer"),
    *crud("categorie", v.CategorieList, v.CategorieCreate, v.CategorieUpdate, v.CategorieDelete, v.CategorieDetail),
    *crud("produit", v.ProduitList, v.ProduitCreate, v.ProduitUpdate, v.ProduitDelete, v.ProduitDetail),
    *crud("client", v.ClientList, v.ClientCreate, v.ClientUpdate, v.ClientDelete, v.ClientDetail),
    *crud("fournisseur", v.FournisseurList, v.FournisseurCreate, v.FournisseurUpdate, v.FournisseurDelete),
    *crud("approvisionnement", v.ApproList, v.ApproCreate, v.ApproUpdate, v.ApproDelete),
    *crud("facture", v.FactureList, v.FactureCreate, v.FactureUpdate, v.FactureDelete, v.FactureDetail),
    *crud("paiement", v.PaiementList, v.PaiementCreate, v.PaiementUpdate, v.PaiementDelete),
]
