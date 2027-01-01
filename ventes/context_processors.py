from django.db.models import Count, Q

from .models import Categorie, Client, Commande, Paiement, Produit, Promotion


def rayons():
    """Rayons du site client (menu et recherche). Appelée par le gabarit : aucune requête sur les autres pages."""
    return list(Categorie.objects.annotate(n=Count("produits", filter=Q(produits__actif=True))).filter(n__gt=0).order_by("nom"))


def notifications(request):
    """Cloche de notifications, compteurs du menu et nombre d'articles dans le panier."""
    ctx = {"panier_nb": len(request.session.get("panier", {})) if hasattr(request, "session") else 0,
           "rayons": rayons}
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        ctx["types_client"] = Client.TYPES      # pour le modal « Créer un compte » du site
        return ctx
    ctx["notifs"] = list(user.notifications.all()[:8])
    ctx["notifs_nb"] = user.notifications.filter(lue=False).count()
    ctx["notifs_dernier"] = ctx["notifs"][0].pk if ctx["notifs"] else 0
    if user.is_staff:
        alertes = [p for p in Produit.avec_stock() if p.stock_calc <= p.seuil_alerte]
        ctx.update(notif_alertes=alertes[:5], notif_nb_alertes=len(alertes),
                   notif_nb_attente=Commande.objects.filter(statut=Commande.EN_ATTENTE).count(),
                   notif_nb_paiements=Paiement.objects.filter(statut=Paiement.EN_VERIFICATION).count(),
                   notif_nb_promos=Promotion.en_cours().count())
    return ctx
