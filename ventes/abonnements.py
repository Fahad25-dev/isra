"""Abonnements : un panier livré automatiquement chaque semaine ou chaque mois.

Chaque commande est créée DELAI_GENERATION jours avant la date de livraison
(par `generer_commandes_abonnements`, appelée à l'ouverture du tableau de bord, du profil client et des abonnements,
et par la commande `python3 manage.py generer_abonnements` à planifier chaque jour).
"""
from datetime import timedelta
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import livraison
from .acces import staff_required
from .historique import FILTRES, PRECHARGER, historique
from .models import (Abonnement, Commande, EvenementAbonnement as Ev, Facture, LigneAbonnement, LigneCommande, Notification, Produit,
                     promotions_actives)


def _fmt_gnf(v):
    return f"{v:,.0f} GNF".replace(",", " ")


# --------------------------------------------------------------------------- génération des commandes
def generer_commandes_abonnements(aujourd_hui=None):
    """Crée les commandes des abonnements actifs dont la livraison approche. Retourne le nombre créé."""
    aujourd_hui = aujourd_hui or timezone.localdate()
    horizon = aujourd_hui + timedelta(days=Abonnement.DELAI_GENERATION)
    crees = 0
    ids = list(Abonnement.objects.filter(statut=Abonnement.ACTIF, prochaine_livraison__lte=horizon)
               .values_list("pk", flat=True))
    for pk in ids:
        with transaction.atomic():
            ab = Abonnement.objects.select_for_update().select_related("client").get(pk=pk)
            if ab.statut != Abonnement.ACTIF or ab.prochaine_livraison > horizon:
                continue                                   # déjà traité par un autre passage
            if ab.prochaine_livraison <= aujourd_hui:      # date passée (pause, site fermé…) : on la saute
                while ab.prochaine_livraison <= aujourd_hui:
                    ab.prochaine_livraison = ab.date_suivante(ab.prochaine_livraison)
                ab.save(update_fields=["prochaine_livraison"])
                if ab.prochaine_livraison > horizon:
                    continue
            if _creer_commande(ab):
                crees += 1
            ab.prochaine_livraison = ab.date_suivante(ab.prochaine_livraison)
            ab.save(update_fields=["prochaine_livraison"])
    return crees


def _details_produits(lignes):
    return ["Produits", *(f"  - {p.nom} : {q.normalize():f} {p.unite}" for p, q in lignes)]


def _creer_commande(ab):
    stocks = {p.pk: p for p in Produit.avec_stock().filter(pk__in=ab.lignes.values("produit"))}
    promos = promotions_actives()
    lignes, absents = [], []
    for l in ab.lignes.select_related("produit"):
        p = stocks.get(l.produit_id)
        if not p or not p.actif or p.stock_calc < l.quantite:
            absents.append(l.produit.nom)
            continue
        promo = promos.get(p.pk)
        lignes.append((p, l.quantite, promo.prix(p) if promo else p.prix_vente))
    if not lignes:
        Notification.au_client(ab.client, "Livraison d'abonnement reportée",
                               f"Aucun produit de votre abonnement n'est disponible pour le "
                               f"{ab.prochaine_livraison:%d/%m}. Nous passons à la livraison suivante.",
                               reverse("mes_abonnements"), "refus")
        ab.evenements.create(type=Ev.IMPOSSIBLE, date_livraison=ab.prochaine_livraison, detail=", ".join(absents))
        Notification.aux_admins("Livraison d'abonnement impossible",
                                f"{ab.client.nom} · aucun produit disponible pour le {ab.prochaine_livraison:%d/%m} : "
                                f"{', '.join(absents)}", reverse("abonnement_list"), "refus", client=ab.client)
        return None
    cmd = Commande.objects.create(
        client=ab.client, statut=Commande.CONFIRMEE, en_ligne=True, abonnement=ab,
        mode_livraison=livraison.PROGRAMMEE, date_livraison=ab.prochaine_livraison, creneau=ab.creneau,
        commune=ab.commune, adresse_livraison=ab.adresse, conditions_acceptees_le=ab.date_creation,
        notes=f"Abonnement #{ab.pk} ({ab.libelle_rythme.lower()})" + (f" · {ab.notes}" if ab.notes else ""))
    LigneCommande.objects.bulk_create([LigneCommande(commande=cmd, produit=p, quantite=q, prix_unitaire=prix)
                                       for p, q, prix in lignes])
    Facture.objects.create(commande=cmd, date_echeance=ab.prochaine_livraison + timedelta(days=7))
    total = sum((q * prix for _p, q, prix in lignes), Decimal("0"))
    manque = f" Indisponibles cette fois : {', '.join(absents)}." if absents else ""
    Notification.au_client(ab.client, f"Commande d'abonnement {cmd.numero} prête",
                           f"Livraison le {ab.prochaine_livraison:%d/%m} ({ab.get_creneau_display()}) · "
                           f"{_fmt_gnf(total)}. Vous pouvez la payer dès maintenant.{manque}",
                           reverse("client_commande", args=[cmd.pk]), "commande")
    Notification.aux_admins(f"Commande d'abonnement {cmd.numero}",
                            f"{ab.client.nom} · livraison le {ab.prochaine_livraison:%d/%m} · {_fmt_gnf(total)}",
                            reverse("commande_detail", args=[cmd.pk]), "commande", client=ab.client,
                            details=[*_details_produits((p, q) for p, q, _prix in lignes),
                                     f"Livraison : {ab.get_creneau_display()}, {ab.get_commune_display()}, {ab.adresse}",
                                     *([manque.strip()] if manque else [])])
    return cmd


def generer_sans_bloquer():
    """Appelée à l'ouverture de certaines pages : ne doit jamais casser la page."""
    try:
        return generer_commandes_abonnements()
    except Exception:
        return 0


# --------------------------------------------------------------------------- site client
def _client(request):
    return getattr(request.user, "client", None)


@require_POST
def abonnement_creer(request):
    """Bouton « M'abonner » du panier : transforme le panier en abonnement."""
    from .client_views import contenu_panier, enregistrer_quantites, erreurs_livraison, lire_livraison, \
        memoriser_livraison
    enregistrer_quantites(request)
    if not request.user.is_authenticated:
        messages.info(request, "Connectez-vous ou créez votre compte pour vous abonner : votre panier est conservé.")
        return redirect(f"{reverse('panier')}?compte=connexion")
    client = _client(request)
    if not client:
        messages.error(request, "Ce compte n'est pas un compte client : connectez-vous avec un compte client pour vous abonner.")
        return redirect("panier")
    lignes, _total = contenu_panier(request)
    if not lignes:
        messages.error(request, "Votre panier est vide.")
        return redirect("boutique")
    liv = lire_livraison(request)
    memoriser_livraison(request, liv)
    erreurs = [f"{l['produit'].nom} : {l['erreur']}" for l in lignes if l["erreur"] and "Stock" not in l["erreur"]]
    erreurs += erreurs_livraison(liv, abonnement=True)
    frequence = request.POST.get("frequence")
    if frequence not in dict(Abonnement.FREQUENCES):
        erreurs.append("Choisissez la fréquence de l'abonnement.")
    try:
        jour_semaine = int(request.POST.get("jour_semaine", 5)) % 7
        jour_mois = min(28, max(1, int(request.POST.get("jour_mois", 1))))
    except ValueError:
        jour_semaine, jour_mois = 5, 1
    if erreurs:
        for e in erreurs:
            messages.error(request, e)
        return redirect("panier")

    ab = Abonnement(client=client, frequence=frequence, jour_semaine=jour_semaine, jour_mois=jour_mois,
                    creneau=liv["creneau"], commune=liv["commune"], adresse=liv["adresse"],
                    notes=request.POST.get("notes", "").strip()[:255])
    # Première livraison : au plus tôt demain (le temps de préparer les produits frais)
    ab.prochaine_livraison = ab.date_suivante(timezone.localdate())
    with transaction.atomic():
        ab.save()
        LigneAbonnement.objects.bulk_create([LigneAbonnement(abonnement=ab, produit=l["produit"], quantite=l["quantite"])
                                             for l in lignes])
    Notification.aux_admins("Nouvel abonnement", f"{client.nom} · {ab.libelle_rythme.lower()} · "
                            f"{len(lignes)} produit(s) · première livraison le {ab.prochaine_livraison:%d/%m/%Y}",
                            reverse("abonnement_list"), "commande", client=client,
                            details=[*_details_produits((l["produit"], l["quantite"]) for l in lignes),
                                     f"Livraison : {ab.get_creneau_display()}, {ab.get_commune_display()}, {ab.adresse}"])
    request.session["panier"] = {}
    generer_commandes_abonnements()
    messages.success(request, f"Abonnement créé : {ab.libelle_rythme.lower()}, première livraison le "
                              f"{ab.prochaine_livraison:%d/%m/%Y}. La commande sera créée 2 jours avant.")
    return redirect("mes_abonnements")


@login_required
def mes_abonnements(request):
    client = _client(request)
    if not client:
        messages.info(request, "Les abonnements sont réservés aux comptes clients.")
        return redirect("dashboard" if request.user.is_staff else "boutique")
    generer_sans_bloquer()
    tous = list(client.abonnements.prefetch_related("lignes__produit__categorie", *PRECHARGER))
    for a in tous:
        a.historique = historique(a)
    return render(request, "client/abonnements.html", {
        "abonnements": [a for a in tous if a.statut != Abonnement.RESILIE],
        "resilies": [a for a in tous if a.statut == Abonnement.RESILIE], "filtres_historique": FILTRES, "frequences": Abonnement.FREQUENCES, "jours": Abonnement.JOURS,
        "jours_mois": range(1, 29), "creneaux": livraison.CRENEAUX, "communes": livraison.COMMUNES,
        "produits": Produit.avec_stock().filter(actif=True).order_by("categorie__nom", "nom"),
    })


def _abonnement_du_client(request, pk):
    client = _client(request)
    return get_object_or_404(Abonnement, pk=pk, client=client) if client else None


@login_required
@require_POST
def abonnement_action(request, pk, action):
    ab = _abonnement_du_client(request, pk)
    if not ab or ab.statut == Abonnement.RESILIE:
        return redirect("mes_abonnements")
    avis = None                                   # (titre, précision, type) pour les administrateurs
    if action != "resilier" and ab.statut != (Abonnement.PAUSE if action == "reprendre" else Abonnement.ACTIF):
        return redirect("mes_abonnements")        # déjà fait (double clic, page ancienne)
    if action == "pause":
        ab.statut = Abonnement.PAUSE
        ab.evenements.create(type=Ev.PAUSE)
        avis = ("Abonnement mis en pause", "aucune nouvelle commande ne sera créée", "refus")
        messages.success(request, "Abonnement mis en pause : aucune nouvelle commande ne sera créée.")
    elif action == "reprendre":
        ab.statut = Abonnement.ACTIF
        demain = timezone.localdate() + timedelta(days=1)
        if ab.prochaine_livraison < demain:
            ab.prochaine_livraison = ab.date_suivante(timezone.localdate())
        messages.success(request, f"Abonnement repris : prochaine livraison le {ab.prochaine_livraison:%d/%m/%Y}.")
        ab.evenements.create(type=Ev.REPRISE)
        avis = ("Abonnement repris", f"prochaine livraison le {ab.prochaine_livraison:%d/%m/%Y}", "validation")
    elif action == "sauter":
        sautee = ab.prochaine_livraison
        ab.prochaine_livraison = ab.date_suivante(sautee)
        ab.evenements.create(type=Ev.SAUT, date_livraison=sautee)
        avis = ("Livraison d'abonnement sautée",
                f"livraison du {sautee:%d/%m/%Y} sautée, la suivante est le {ab.prochaine_livraison:%d/%m/%Y}", "info")
        messages.success(request, f"Livraison sautée : la suivante aura lieu le {ab.prochaine_livraison:%d/%m/%Y}.")
    elif action == "resilier":
        ab.statut = Abonnement.RESILIE
        messages.success(request, "Abonnement résilié. Les commandes déjà créées restent visibles dans vos commandes.")
        ab.evenements.create(type=Ev.RESILIATION)
        avis = ("Abonnement résilié", "les commandes déjà créées restent valables", "refus")
    ab.save()
    if avis:
        _prevenir_admins(ab, *avis)
    if action == "reprendre":
        generer_commandes_abonnements()
    return redirect("mes_abonnements")


def _prevenir_admins(ab, titre, precision, type_, details=()):
    Notification.aux_admins(titre, f"{ab.client.nom} · abonnement #{ab.pk} ({ab.libelle_rythme.lower()}) · {precision}",
                            reverse("abonnement_list"), type_, client=ab.client, details=details)


def _etat(ab):
    """Photo de l'abonnement, pour dire aux administrateurs ce que le client a changé."""
    etat = {"Rythme": ab.libelle_rythme, "Créneau": ab.get_creneau_display(), "Commune": ab.get_commune_display(),
            "Adresse": ab.adresse}
    for l in ab.lignes.select_related("produit"):
        etat[l.produit.nom] = f"{l.quantite.normalize():f} {l.produit.unite}"
    return etat


def _changements(avant, apres):
    return [f"  - {cle} : {avant.get(cle, 'ajouté')} → {apres.get(cle, 'retiré')}"
            for cle in {**avant, **apres} if avant.get(cle) != apres.get(cle)]


def _ajouter_produits(ab, donnees):
    """Ajoute à l'abonnement les produits des champs ajout_<id>. Retourne les erreurs."""
    from .client_views import _dec, verifier_quantite
    ajouts = {}
    for champ, valeur in donnees.items():
        pid = champ.removeprefix("ajout_")
        if pid != champ and pid.isdecimal() and len(pid) < 10:
            ajouts[int(pid)] = valeur
    if not ajouts:
        return []
    erreurs = []
    deja = set(ab.lignes.values_list("produit_id", flat=True))
    # Sans contrôle du stock, comme à la création : il est vérifié à chaque livraison.
    produits = Produit.objects.filter(pk__in=ajouts, actif=True)
    for p in produits:
        q = _dec(ajouts[p.pk])
        if q is not None and (not q.is_finite() or q >= 10 ** 12):
            q = None
        erreur = "déjà dans l'abonnement." if p.pk in deja else verifier_quantite(p, q)
        if erreur:
            erreurs.append(f"{p.nom} : {erreur}")
        else:
            LigneAbonnement.objects.create(abonnement=ab, produit=p, quantite=q)
    if len(produits) < len(ajouts):
        erreurs.append("Un produit choisi n'est plus disponible : il n'a pas été ajouté.")
    return erreurs


@login_required
@require_POST
def abonnement_modifier(request, pk):
    """Modifie le rythme, le créneau, l'adresse, les quantités et les produits d'un abonnement.

    Les produits ajoutés arrivent dans les champs ajout_<id du produit> (valeur : la quantité).
    """
    ab = _abonnement_du_client(request, pk)
    if not ab or ab.statut == Abonnement.RESILIE:
        return redirect("mes_abonnements")
    P = request.POST
    avant = _etat(ab)
    ancien_rythme = (ab.frequence, ab.jour_semaine, ab.jour_mois)
    if P.get("frequence") in dict(Abonnement.FREQUENCES):
        ab.frequence = P["frequence"]
    try:
        ab.jour_semaine = int(P.get("jour_semaine", ab.jour_semaine)) % 7
        ab.jour_mois = min(28, max(1, int(P.get("jour_mois", ab.jour_mois))))
    except ValueError:
        pass
    if P.get("creneau") in dict(livraison.CRENEAUX):
        ab.creneau = P["creneau"]
    if P.get("commune") in dict(livraison.COMMUNES):
        ab.commune = P["commune"]
    adresse = livraison.lire_adresse(P, "adresse")
    if adresse and livraison.decouper_adresse(adresse, ab.commune) != livraison.decouper_adresse(ab.adresse, ab.commune):
        ab.adresse = adresse
    # La date ne change que si le rythme change : sinon on recréerait une commande déjà générée
    # ou on annulerait une livraison sautée.
    if (ab.frequence, ab.jour_semaine, ab.jour_mois) != ancien_rythme:
        ab.prochaine_livraison = ab.date_suivante(timezone.localdate())
    erreurs = []
    for l in ab.lignes.select_related("produit"):
        v = P.get(f"q_{l.pk}")
        if v is None:
            continue
        try:
            q = Decimal(v.replace(",", "."))
        except Exception:
            continue
        if q <= 0 or P.get(f"retirer_{l.pk}") == "on":
            l.delete()
        elif q < l.produit.quantite_min:
            erreurs.append(f"{l.produit.nom} : minimum {l.produit.quantite_min.normalize():f} {l.produit.unite}.")
        else:
            l.quantite = q
            l.save(update_fields=["quantite"])
    erreurs += _ajouter_produits(ab, P)
    if not ab.lignes.exists():
        ab.statut = Abonnement.RESILIE
        messages.info(request, "Plus aucun produit : l'abonnement a été résilié.")
    for e in erreurs:
        messages.error(request, e)
    ab.save()
    changements = _changements(avant, _etat(Abonnement.objects.get(pk=ab.pk)))
    if ab.statut == Abonnement.RESILIE:
        ab.evenements.create(type=Ev.RESILIATION, detail="tous les produits ont été retirés")
        _prevenir_admins(ab, "Abonnement résilié", "le client a retiré tous les produits", "refus")
    elif changements:
        ab.evenements.create(type=Ev.MODIFICATION, detail=" ; ".join(c.removeprefix("  - ") for c in changements))
        _prevenir_admins(ab, "Abonnement modifié", f"prochaine livraison le {ab.prochaine_livraison:%d/%m/%Y}", "info",
                         ["Changements", *changements])
    if not erreurs and ab.statut != Abonnement.RESILIE:
        messages.success(request, f"Abonnement mis à jour : {ab.libelle_rythme.lower()}, prochaine livraison le "
                                  f"{ab.prochaine_livraison:%d/%m/%Y}.")
    generer_commandes_abonnements()
    return redirect("mes_abonnements")


# --------------------------------------------------------------------------- gestion (personnel)
@staff_required
def abonnement_list(request):
    from .views import paginer
    generer_sans_bloquer()
    qs = Abonnement.objects.select_related("client").prefetch_related("lignes__produit") \
        .annotate(nb_commandes=Count("commandes")).order_by("statut", "prochaine_livraison", "-id")
    statut, frequence, q = request.GET.get("statut", ""), request.GET.get("frequence", ""), request.GET.get("q", "").strip()
    if statut:
        qs = qs.filter(statut=statut)
    if frequence:
        qs = qs.filter(frequence=frequence)
    if q:
        qs = qs.filter(Q(client__nom__icontains=q) | Q(adresse__icontains=q))
    tous = Abonnement.objects
    semaine = timezone.localdate() + timedelta(days=7)
    return render(request, "ventes/abonnement_list.html", {
        "page": paginer(request, qs, 15), "statut": statut, "frequence": frequence, "q": q,
        "statuts": Abonnement.STATUTS, "frequences": Abonnement.FREQUENCES,
        "stats": {"actifs": tous.filter(statut=Abonnement.ACTIF).count(),
                  "pause": tous.filter(statut=Abonnement.PAUSE).count(),
                  "semaine": tous.filter(statut=Abonnement.ACTIF, prochaine_livraison__lte=semaine).count(),
                  "hebdo": tous.filter(statut=Abonnement.ACTIF, frequence=Abonnement.HEBDO).count(),
                  "mensuel": tous.filter(statut=Abonnement.ACTIF, frequence=Abonnement.MENSUEL).count()},
    })


@staff_required
@require_POST
def abonnement_gerer(request, pk, action):
    ab = get_object_or_404(Abonnement, pk=pk)
    titres = {"pause": "mis en pause", "reprendre": "repris", "resilier": "résilié"}
    if action == "pause" and ab.statut == Abonnement.ACTIF:
        ab.statut = Abonnement.PAUSE
    elif action == "reprendre" and ab.statut == Abonnement.PAUSE:
        ab.statut = Abonnement.ACTIF
        if ab.prochaine_livraison <= timezone.localdate():
            ab.prochaine_livraison = ab.date_suivante(timezone.localdate())
    elif action == "resilier" and ab.statut != Abonnement.RESILIE:
        ab.statut = Abonnement.RESILIE
    else:
        return redirect("abonnement_list")
    ab.save()
    ab.evenements.create(type={"pause": Ev.PAUSE, "reprendre": Ev.REPRISE, "resilier": Ev.RESILIATION}[action],
                         detail="par Azirate")
    Notification.au_client(ab.client, f"Votre abonnement a été {titres[action]}",
                           f"Abonnement #{ab.pk} · {ab.libelle_rythme.lower()}", reverse("mes_abonnements"),
                           "refus" if action == "resilier" else "info")
    messages.success(request, f"Abonnement #{ab.pk} {titres[action]}. Le client a été notifié.")
    return redirect(request.POST.get("suivant") or "abonnement_list")


@staff_required
@require_POST
def abonnement_generer(request):
    n = generer_commandes_abonnements()
    messages.success(request, f"{n} commande(s) d'abonnement créée(s)." if n else
                     "Aucune commande d'abonnement à créer pour le moment.")
    return redirect("abonnement_list")
