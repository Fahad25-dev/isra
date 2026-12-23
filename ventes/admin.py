from django.contrib import admin

from .models import (Approvisionnement, Categorie, Client, Commande, Facture, Fournisseur,
                     LigneCommande, Paiement, Produit)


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
