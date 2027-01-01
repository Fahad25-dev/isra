"""Achats partagés : deux clients se répartissent la quantité minimum d'un produit.

Un client lance une demande pour une partie du minimum, les autres clients sont notifiés, et le premier qui accepte
prend le reste. Chacun reçoit alors sa propre commande et sa propre facture, et paie uniquement sa part.
Les notifications passent uniquement par la cloche du site (aucun email).
Les clients restent anonymes l'un pour l'autre : seul le personnel voit les deux noms.
"""
import logging
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import livraison
from .acces import staff_required
from .models import (AchatPartage, Client, Commande, Facture, LigneCommande, Notification, Produit, promotions_actives)

logger = logging.getLogger(__name__)


def _fmt(q):
    return f"{q.normalize():f}"


def _gnf(v):
    return f"{v:,.0f} GNF".replace(",", " ")


# --------------------------------------------------------------------------- expiration
def cloturer_expires():
    """Ferme les demandes restées sans partenaire et prévient leur auteur. Retourne le nombre fermé."""
    n = 0
    for pk in list(AchatPartage.objects.filter(statut=AchatPartage.OUVERT, date_expiration__lte=timezone.now())
                   .values_list("pk", flat=True)):
        with transaction.atomic():
            a = AchatPartage.objects.select_for_update(of=("self",)).select_related("produit", "initiateur").get(pk=pk)
            if a.statut != AchatPartage.OUVERT:
                continue                       # accepté ou fermé entre-temps
            a.statut = AchatPartage.EXPIRE
            a.save(update_fields=["statut"])
            Notification.au_client(a.initiateur, f"Achat partagé expiré – {a.produit.nom}",
                                   f"Aucun client n'a pris le reste en {AchatPartage.DUREE_JOURS} jours. Rien ne vous est "
                                   "facturé : vous pouvez relancer une demande.", reverse("mes_partages"), "refus", email=False)
            n += 1
    return n


def cloturer_sans_bloquer():
    """Appelée à l'ouverture de certaines pages : ne doit jamais casser la page."""
    try:
        return cloturer_expires()
    except Exception:
        logger.exception("Clôture des achats partagés impossible")
        return 0


# --------------------------------------------------------------------------- site client
def _client(request):
    return getattr(request.user, "client", None)


def _pas_client(request):
    messages.error(request, "Les achats partagés sont réservés aux comptes clients.")
    return redirect("dashboard" if request.user.is_staff else "boutique")


def _formulaire(request, client, produit, partage=None, quantite=None):
    """Page commune : lancer une demande (partage vide) ou accepter celle d'un autre client."""
    from .client_views import LIVRAISON, marquer_promo
    marquer_promo(produit, promotions_actives())
    prec = request.session.get(LIVRAISON, {})
    contexte = {
        "produit": produit, "partage": partage, "quantite": quantite,
        "prix": partage.prix_unitaire if partage else produit.prix_promo or produit.prix_vente,
        "duree": AchatPartage.DUREE_JOURS, "delai": AchatPartage.DELAI_LIVRAISON,
        "communes": livraison.COMMUNES, "creneaux": livraison.CRENEAUX,
        "texte_cgv": livraison.TEXTE_CGV, "texte_conakry": livraison.TEXTE_CONAKRY,
        "liv": {"creneau": prec.get("creneau") or "matin",
                "commune": prec.get("commune") or (client.ville or "").lower(),
                "adresse": prec.get("adresse") or client.adresse},
    }
    if not partage:
        contexte["autres"] = AchatPartage.ouverts().filter(produit=produit).exclude(initiateur=client)
    return render(request, "client/partage_form.html", contexte)


def _lire_livraison(request):
    from .client_views import erreurs_livraison, lire_livraison, memoriser_livraison
    liv = lire_livraison(request)
    memoriser_livraison(request, liv)
    return liv, erreurs_livraison(liv, abonnement=True)      # la date est fixée automatiquement à l'accord


@login_required
def mes_partages(request):
    client = _client(request)
    if not client:
        return _pas_client(request)
    cloturer_sans_bloquer()
    miens = []
    for a in AchatPartage.objects.filter(Q(initiateur=client) | Q(partenaire=client)).select_related(
            "produit__categorie", "commande_initiateur__facture", "commande_partenaire__facture"):
        lance = a.initiateur_id == client.pk
        miens.append({"partage": a, "lance": lance,        # uniquement la part et la commande de ce client
                      "quantite": a.quantite if lance else a.quantite_restante,
                      "montant": a.montant if lance else a.montant_restant,
                      "commande": a.commande_initiateur if lance else a.commande_partenaire})
    return render(request, "client/partages.html", {
        "miens": miens,
        "disponibles": AchatPartage.ouverts().exclude(initiateur=client).select_related("produit__categorie"),
    })


@login_required
def partage_creer(request, pk):
    """Le client enregistre la part qu'il souhaite ; les autres clients sont notifiés."""
    from .client_views import _dec
    client = _client(request)
    if not client:
        return _pas_client(request)
    produit = get_object_or_404(Produit.avec_stock(), pk=pk, actif=True)
    if produit.stock_calc < produit.quantite_min:
        messages.error(request, f"{produit.nom} : stock insuffisant pour un achat partagé.")
        return redirect("boutique")
    if request.method != "POST":
        q = _dec(request.GET.get("quantite"))
        valable = q is not None and q.is_finite() and 0 < q < produit.quantite_min
        return _formulaire(request, client, produit,
                           quantite=q if valable else (produit.quantite_min / 2).quantize(produit.quantite_min))

    q = _dec(request.POST.get("quantite"))
    valable = q is not None and q.is_finite() and 0 < q < produit.quantite_min
    liv, erreurs = _lire_livraison(request)
    if not valable:
        erreurs.insert(0, f"Indiquez une quantité inférieure au minimum de {_fmt(produit.quantite_min)} {produit.unite}. "
                          "À partir du minimum, commandez directement depuis la boutique.")
    partage = None
    if not erreurs:
        with transaction.atomic():
            Client.objects.select_for_update().get(pk=client.pk)      # deux clics = une seule demande
            lances = client.partages_lances
            ouverts = lances.filter(statut=AchatPartage.OUVERT, date_expiration__gt=timezone.now())
            recents = lances.filter(date_creation__gt=timezone.now() - timedelta(days=1))
            if ouverts.filter(produit=produit).exists():
                messages.info(request, f"Vous avez déjà une demande en cours pour {produit.nom}.")
                return redirect("mes_partages")
            if max(ouverts.count(), recents.count()) >= AchatPartage.MAX_DEMANDES:
                erreurs.append(f"Vous pouvez lancer {AchatPartage.MAX_DEMANDES} demandes par jour et en avoir "
                               f"{AchatPartage.MAX_DEMANDES} en cours au maximum.")
            else:
                promo = promotions_actives().get(produit.pk)
                partage = AchatPartage.objects.create(
                    produit=produit, quantite_totale=produit.quantite_min, quantite=q,
                    prix_unitaire=promo.prix(produit) if promo else produit.prix_vente, initiateur=client,
                    creneau=liv["creneau"], commune=liv["commune"], adresse=liv["adresse"],
                    date_expiration=timezone.now() + timedelta(days=AchatPartage.DUREE_JOURS))
                _annoncer(partage)
    if erreurs:
        for e in erreurs:
            messages.error(request, e)
        return _formulaire(request, client, produit, quantite=q if valable else None)
    messages.success(request, f"Demande enregistrée : {_fmt(q)} {produit.unite} de {produit.nom}. Nous prévenons les autres "
                              "clients et vous serez notifié dès que l'un d'eux accepte. Rien à payer pour l'instant.")
    return redirect("mes_partages")


def _annoncer(a):
    """Prévient tous les autres clients (sans nommer l'auteur) et les administrateurs (avec son nom)."""
    p = a.produit
    Notification.aux_clients(
        Client.objects.filter(user__is_active=True).exclude(pk=a.initiateur_id).select_related("user"),
        f"Achat partagé : {p.nom}",
        f"Un client cherche quelqu'un pour prendre {_fmt(a.quantite_restante)} {p.unite} sur {_fmt(a.quantite_totale)}. "
        f"Votre part : {_gnf(a.montant_restant)}.", reverse("partage_accepter", args=[a.pk]), "commande")
    Notification.aux_admins(
        f"Nouvel achat partagé – {p.nom}",
        f"{a.initiateur.nom} prend {_fmt(a.quantite)} {p.unite} sur {_fmt(a.quantite_totale)} · "
        f"recherche un client pour {_fmt(a.quantite_restante)} {p.unite}",
        reverse("partage_list"), "commande", email=False)


@login_required
def partage_accepter(request, pk):
    """Un autre client prend le reste : les deux commandes et les deux factures sont créées."""
    client = _client(request)
    if not client:
        return _pas_client(request)
    cloturer_sans_bloquer()
    partage = get_object_or_404(AchatPartage.objects.select_related("produit__categorie"), pk=pk)
    if client.pk in (partage.initiateur_id, partage.partenaire_id):
        return redirect("mes_partages")
    if request.method != "POST":
        if not AchatPartage.ouverts().filter(pk=pk).exists():
            messages.info(request, "Cet achat partagé n'est plus disponible.")
            return redirect("mes_partages")
        return _formulaire(request, client, partage.produit, partage)

    liv, erreurs = _lire_livraison(request)
    if erreurs:
        for e in erreurs:
            messages.error(request, e)
        return _formulaire(request, client, partage.produit, partage)
    with transaction.atomic():
        # Verrou : si deux clients acceptent en même temps, un seul est retenu
        a = AchatPartage.objects.select_for_update(of=("self",)).select_related("produit", "initiateur").get(pk=pk)
        if not AchatPartage.ouverts().filter(pk=pk).exists():
            messages.error(request, "Trop tard : cet achat partagé n'est plus disponible.")
            return redirect("mes_partages")
        if Produit.avec_stock().get(pk=a.produit_id).stock_calc < a.quantite_totale:
            messages.error(request, f"{a.produit.nom} : le stock est insuffisant pour le moment, réessayez plus tard.")
            return redirect("mes_partages")
        a.partenaire, a.statut, a.date_accord = client, AchatPartage.COMPLET, timezone.now()
        a.commande_initiateur = _creer_commande(a, a.initiateur, a.quantite, a.creneau, a.commune, a.adresse, a.date_creation)
        a.commande_partenaire = _creer_commande(a, client, a.quantite_restante, liv["creneau"], liv["commune"],
                                                liv["adresse"], a.date_accord)
        a.save()
        _prevenir_accord(a)
    messages.success(request, f"C'est fait ! Votre commande {a.commande_partenaire.numero} est créée : "
                              "vous payez uniquement votre part.")
    return redirect("client_commande", pk=a.commande_partenaire_id)


def _creer_commande(a, client, quantite, creneau, commune, adresse, conditions_le):
    jour = timezone.localdate() + timedelta(days=AchatPartage.DELAI_LIVRAISON)
    cmd = Commande.objects.create(
        client=client, statut=Commande.CONFIRMEE, en_ligne=True, mode_livraison=livraison.PROGRAMMEE, date_livraison=jour,
        creneau=creneau, commune=commune, adresse_livraison=adresse, conditions_acceptees_le=conditions_le,
        notes=f"Achat partagé #{a.pk}")
    LigneCommande.objects.create(commande=cmd, produit=a.produit, quantite=quantite, prix_unitaire=a.prix_unitaire)
    Facture.objects.create(commande=cmd, date_echeance=jour + timedelta(days=7))
    return cmd


def _prevenir_accord(a):
    p, ci, cp = a.produit, a.commande_initiateur, a.commande_partenaire
    for cmd, titre, quantite, montant in (
            (ci, f"Un client a accepté votre achat partagé – {p.nom}", a.quantite, a.montant),
            (cp, f"Achat partagé confirmé – {p.nom}", a.quantite_restante, a.montant_restant)):
        Notification.au_client(cmd.client, titre,
                               f"Votre part : {_fmt(quantite)} {p.unite}, {_gnf(montant)}. Commande {cmd.numero}, livraison le "
                               f"{cmd.date_livraison:%d/%m} ({cmd.get_creneau_display()}). Vous pouvez payer dès maintenant.",
                               reverse("client_commande", args=[cmd.pk]), "validation", email=False)
    Notification.aux_admins(
        f"Achat partagé complet – {p.nom}", f"{ci.client.nom} ({_fmt(a.quantite)} {p.unite}) + {cp.client.nom} "
        f"({_fmt(a.quantite_restante)} {p.unite}) · {ci.numero} et {cp.numero}", reverse("partage_list"), "commande", email=False)


@login_required
@require_POST
def partage_annuler(request, pk):
    """L'auteur retire sa demande tant que personne ne l'a acceptée."""
    client = _client(request)
    if not client:
        return _pas_client(request)
    a = _fermer(get_object_or_404(AchatPartage, pk=pk, initiateur=client).pk)
    if a:
        Notification.aux_admins(f"Achat partagé retiré – {a.produit.nom}", f"{client.nom} a retiré sa demande de "
                                f"{_fmt(a.quantite)} {a.produit.unite}.", reverse("partage_list"), "refus", email=False)
        messages.success(request, "Votre demande est retirée.")
    else:
        messages.error(request, "Cette demande n'est plus en recherche : elle ne peut pas être retirée.")
    return redirect("mes_partages")


def _fermer(pk):
    """Annule la demande si elle est encore ouverte ; None si elle vient d'être acceptée ou fermée."""
    with transaction.atomic():
        a = AchatPartage.objects.select_for_update(of=("self",)).select_related("produit", "initiateur").get(pk=pk)
        if a.statut != AchatPartage.OUVERT:
            return None
        a.statut = AchatPartage.ANNULE
        a.save(update_fields=["statut"])
        return a


# --------------------------------------------------------------------------- gestion (personnel)
@staff_required
def partage_list(request):
    from .views import paginer
    cloturer_sans_bloquer()
    qs = AchatPartage.objects.select_related("produit", "initiateur", "partenaire", "commande_initiateur__facture",
                                             "commande_partenaire__facture")
    statut, q = request.GET.get("statut", ""), request.GET.get("q", "").strip()
    if statut:
        qs = qs.filter(statut=statut)
    if q:
        qs = qs.filter(Q(produit__nom__icontains=q) | Q(initiateur__nom__icontains=q) | Q(partenaire__nom__icontains=q)
                       | Q(commande_initiateur__numero__icontains=q) | Q(commande_partenaire__numero__icontains=q))
    compte = {k: AchatPartage.objects.filter(statut=k).count() for k, _l in AchatPartage.STATUTS}
    return render(request, "ventes/partage_list.html", {
        "page": paginer(request, qs, 15), "statut": statut, "q": q, "statuts": AchatPartage.STATUTS, "stats": compte})


@staff_required
@require_POST
def partage_gerer_annuler(request, pk):
    a = _fermer(get_object_or_404(AchatPartage, pk=pk).pk)
    if a:
        Notification.au_client(a.initiateur, f"Achat partagé annulé – {a.produit.nom}",
                               "Azirate a annulé votre demande. Rien ne vous est facturé.", reverse("mes_partages"), "refus", email=False)
        messages.success(request, f"Achat partagé #{a.pk} annulé. Le client a été notifié.")
    else:
        messages.error(request, "Seule une demande en recherche peut être annulée. Pour un achat complet, annulez les commandes.")
    return redirect("partage_list")
