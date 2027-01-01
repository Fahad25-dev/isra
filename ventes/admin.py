from django.contrib import admin

from .models import (Approvisionnement, Categorie, Client, Commande, Facture, Fournisseur,
                     LigneCommande, Paiement, Produit, Promotion, Abonnement, AchatPartage, LigneAbonnement)


class LigneInline(admin.TabularInline):
    model = LigneCommande
    extra = 1


@admin.register(Categorie)
class CategorieAdmin(admin.ModelAdmin):
    list_display = ("nom", "icone", "couleur")
    search_fields = ("nom",)
    readonly_fields = ("icone",)


@admin.register(Produit)
class ProduitAdmin(admin.ModelAdmin):
    list_display = ("nom", "categorie", "unite", "prix_vente", "actif")
    list_filter = ("categorie", "actif")
    search_fields = ("nom",)


@admin.register(Commande)
class CommandeAdmin(admin.ModelAdmin):
    list_display = ("numero", "client", "date", "statut")
    list_filter = ("statut",)
    inlines = [LigneInline]


admin.site.register([Client, Fournisseur, Facture, Paiement, Approvisionnement])
admin.site.site_header = "Azirate – Administration"


@admin.register(Promotion)
class PromotionAdmin(admin.ModelAdmin):
    list_display = ("nom", "remise", "date_debut", "date_fin", "actif")
    list_filter = ("actif",)
    filter_horizontal = ("produits",)
    search_fields = ("nom",)


class LigneAbonnementInline(admin.TabularInline):
    model = LigneAbonnement
    extra = 0


@admin.register(Abonnement)
class AbonnementAdmin(admin.ModelAdmin):
    list_display = ("id", "client", "frequence", "prochaine_livraison", "statut")
    list_filter = ("statut", "frequence")
    inlines = [LigneAbonnementInline]


@admin.register(AchatPartage)
class AchatPartageAdmin(admin.ModelAdmin):
    list_display = ("id", "produit", "initiateur", "partenaire", "statut", "date_creation")
    list_filter = ("statut",)
