from .models import Commande, Produit


def notifications(request):
    """Compteurs affichés dans le menu et la cloche de notifications."""
    if not getattr(request, "user", None) or not request.user.is_authenticated:
        return {}
    alertes = [p for p in Produit.avec_stock() if p.stock_calc <= p.seuil_alerte]
    attente = Commande.objects.filter(statut=Commande.EN_ATTENTE).select_related("client")
    return {
        "notif_alertes": alertes[:5],
        "notif_nb_alertes": len(alertes),
        "notif_attente": attente[:5],
        "notif_nb_attente": attente.count(),
    }
