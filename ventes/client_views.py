"""Site client : boutique, panier, commande en ligne, reçu, paiement et notifications."""
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, get_user_model, login
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Case, Count, F, Q, Value, When
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme, urlencode
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_POST

from . import livraison
from .forms import InscriptionForm, PaiementClientForm, ProfilForm
from .models import (Abonnement, AchatPartage, Categorie, Client, Commande, Facture, LigneCommande, Notification, Paiement,
                     Produit, promotions_actives)
from .views import paginer

VIENT_DE_PAYER = "vient_de_payer"   # clé de session : commande payée à l'instant
PANIER = "panier"   # clé de session : {"<produit_id>": "<quantité>"}


# --------------------------------------------------------------------------- outils
def _dec(v):
    try:
        return Decimal(str(v).replace(",", ".")).quantize(Decimal("0.01"))
    except (InvalidOperation, TypeError, ValueError):
        return None


def _fmt(q):
    q = q.normalize()
    return f"{q:f}"


def client_de(user):
    return getattr(user, "client", None) if user.is_authenticated else None


def panier_session(request):
    return request.session.setdefault(PANIER, {})


def contenu_panier(request):
    """Lignes du panier avec produits, stocks et erreurs éventuelles."""
    panier = panier_session(request)
    produits = {str(p.pk): p for p in Produit.avec_stock().filter(pk__in=panier.keys(), actif=True)}
    promos = promotions_actives() if produits else {}
    lignes, total = [], Decimal("0")
    for pid, qte in list(panier.items()):
        p = produits.get(pid)
        if not p:                    # produit supprimé ou désactivé
            panier.pop(pid, None)
            request.session.modified = True
            continue
        qte = _dec(qte) or p.quantite_min
        erreur = verifier_quantite(p, qte)
        promo = promos.get(p.pk)
        prix = promo.prix(p) if promo else p.prix_vente       # prix remisé pendant une promotion
        montant = (qte * prix).quantize(Decimal("0.01"))
        total += montant
        lignes.append({"produit": p, "quantite": qte, "prix": prix, "promo": promo,
                       "montant": montant, "erreur": erreur})
    return lignes, total


def verifier_quantite(produit, qte):
    if qte is None or qte <= 0:
        return "Quantité invalide."
    if qte < produit.quantite_min:
        return f"Minimum {_fmt(produit.quantite_min)} {produit.unite} pour ce produit."
    stock = getattr(produit, "stock_calc", None)
    if stock is not None and qte > stock:
        return f"Stock disponible : {_fmt(max(stock, Decimal('0')))} {produit.unite}."
    return None


def commande_du_client(request, pk):
    client = client_de(request.user)
    if not client:
        raise Http404
    return get_object_or_404(Commande.objects.select_related("client").prefetch_related("lignes__produit"),
                             pk=pk, client=client)


# --------------------------------------------------------------------------- boutique
TRIS = [("", "Par rayon"), ("ventes", "Les plus commandés"), ("prix", "Prix croissant"), ("-prix", "Prix décroissant"),
        ("nouveautes", "Nouveautés")]


def boutique(request):
    cat = request.GET.get("categorie", "")
    cat = cat if cat.isdigit() else ""
    q = request.GET.get("q", "").strip()
    offre, tri = request.GET.get("offre", ""), request.GET.get("tri", "")
    promos = promotions_actives()
    partages = partages_ouverts(client_de(request.user))
    produits = Produit.avec_stock().filter(actif=True)
    if cat:
        produits = produits.filter(categorie_id=cat)
    if q:
        produits = produits.filter(Q(nom__icontains=q) | Q(description__icontains=q) | Q(categorie__nom__icontains=q))
    if offre == "promo":
        produits = produits.filter(pk__in=promos)
    elif offre == "partage":
        produits = produits.filter(pk__in=partages)
    produits = trier(produits, tri, promos)
    page = paginer(request, produits, 25)
    for p in page:
        marquer_promo(p, promos)
        p.partage = partages.get(p.pk)
    # Bandeau défilant : les produits en promotion (en stock d'abord, la plus forte remise en premier)
    accueil = not (cat or q or offre or tri) and page.number == 1
    en_promo = []
    if accueil:
        en_promo = [marquer_promo(p, promos) for p in Produit.avec_stock().filter(actif=True, masque_bandeau=False, pk__in=promos)]
        en_promo.sort(key=lambda p: (p.stock_calc <= 0, -p.promo.remise, p.promo.date_fin))
        for p in en_promo:
            p.partage = partages.get(p.pk)
    return render(request, "client/boutique.html", {
        "page": page, "categorie_active": cat, "q": q, "offre": offre, "tri": tri, "tris": TRIS, "accueil": accueil,
        "rayon": Categorie.objects.filter(pk=cat).first() if cat else None,
        "panier": panier_session(request), "en_promo": en_promo, "nb_promos": len(promos),
        "remise_max": max((x.remise for x in promos.values()), default=0), "nb_partages": len(partages),
        "a_partager": [a for a in partages.values() if not a.a_moi][:6] if accueil else [],
    })


def trier(produits, tri, promos):
    if tri in ("prix", "-prix"):          # le prix remisé compte pour les produits en promotion
        prix = Case(*[When(pk=p.pk, then=Value(promos[p.pk].prix(p))) for p in Produit.objects.filter(pk__in=promos)],
                    default=F("prix_vente"), output_field=Produit._meta.get_field("prix_vente"))
        produits = produits.annotate(prix_final=prix)
        return produits.order_by("prix_final" if tri == "prix" else "-prix_final", "nom")
    if tri == "ventes":
        nb = Count("lignes", filter=~Q(lignes__commande__statut=Commande.ANNULEE))
        return produits.annotate(nb_commandes=nb).order_by("-nb_commandes", "nom")
    if tri == "nouveautes":
        return produits.order_by("-date_creation", "-pk")
    return produits.order_by("categorie__nom", "nom")


def partages_ouverts(client):
    """{produit_id: achat partagé ouvert à afficher}. Celui d'un autre client passe avant celui du client (a_moi)."""
    res = {}
    for a in AchatPartage.ouverts().select_related("produit__categorie").order_by("date_creation"):
        a.a_moi = bool(client and a.initiateur_id == client.pk)
        if a.produit_id not in res or (res[a.produit_id].a_moi and not a.a_moi):
            res[a.produit_id] = a
    return res


def marquer_promo(produit, promos):
    """Ajoute promo / prix_promo au produit pour l'affichage."""
    produit.promo = promos.get(produit.pk)
    produit.prix_promo = produit.promo.prix(produit) if produit.promo else None
    return produit


@require_POST
def panier_ajouter(request, pk):
    produit = get_object_or_404(Produit.avec_stock(), pk=pk, actif=True)
    panier = panier_session(request)
    qte = _dec(request.POST.get("quantite")) or produit.quantite_min
    if request.POST.get("mode") != "remplacer" and str(pk) in panier:
        qte += _dec(panier[str(pk)]) or 0
    erreur = verifier_quantite(produit, qte)
    ajax = request.headers.get("x-requested-with") == "XMLHttpRequest"
    if erreur:
        if ajax:
            return JsonResponse({"ok": False, "erreur": f"{produit.nom} : {erreur}"}, status=400)
        messages.error(request, f"{produit.nom} : {erreur}")
    else:
        panier[str(pk)] = str(qte)
        request.session.modified = True
        if ajax:
            return JsonResponse({"ok": True, "nb": len(panier),
                                 "message": f"{produit.nom} ajouté au panier ({_fmt(qte)} {produit.unite})."})
        messages.success(request, f"{produit.nom} ajouté au panier.")
    return redirect(request.POST.get("suivant") or "panier")


@require_POST
def panier_retirer(request, pk):
    panier = panier_session(request)
    panier.pop(str(pk), None)
    request.session.modified = True
    if _est_ajax(request):
        return JsonResponse({"ok": True, "nb": len(panier)})
    return redirect("panier")


@require_POST
def enregistrer_quantites(request):
    """Reprend les quantités saisies dans le panier (champs q_<id>)."""
    panier = panier_session(request)
    for pid in list(panier):
        v = request.POST.get(f"q_{pid}")
        if v is not None and _dec(v):
            panier[pid] = str(_dec(v))
    request.session.modified = True


def panier_maj(request):
    enregistrer_quantites(request)
    messages.success(request, "Panier mis à jour.")
    return redirect("panier")


LIVRAISON = "livraison"   # clé de session : derniers choix de livraison (pour pré-remplir le panier)


def lire_livraison(request):
    """Champs de livraison du formulaire du panier."""
    from datetime import date
    jour = None
    try:
        jour = date.fromisoformat(request.POST.get("date_livraison", ""))
    except ValueError:
        pass
    return {
        "mode": request.POST.get("mode_livraison", ""), "jour": jour,
        "creneau": request.POST.get("creneau", ""), "commune": request.POST.get("commune", ""),
        "adresse": livraison.lire_adresse(request.POST, "adresse_livraison"),
        "conakry": request.POST.get("confirme_conakry") == "on", "cgv": request.POST.get("accepte_cgv") == "on",
    }


def memoriser_livraison(request, liv):
    request.session[LIVRAISON] = {"mode": liv["mode"], "jour": liv["jour"].isoformat() if liv["jour"] else "",
                                  "creneau": liv["creneau"], "commune": liv["commune"], "adresse": liv["adresse"]}


def erreurs_livraison(liv, abonnement=False):
    erreurs = []
    if not abonnement:
        erreurs = livraison.verifier_livraison(liv["mode"], liv["jour"], liv["creneau"], liv["commune"], liv["adresse"])
    else:
        if liv["commune"] not in dict(livraison.COMMUNES):
            erreurs.append("Choisissez votre commune : la livraison est disponible uniquement à Conakry.")
        if not liv["adresse"]:
            erreurs.append("Indiquez l'adresse de livraison (quartier, rue, repère).")
        if liv["creneau"] not in dict(livraison.CRENEAUX):
            erreurs.append("Choisissez le créneau de livraison.")
    if not liv["conakry"]:
        erreurs.append("Confirmez que la livraison se fait à Conakry (seule zone desservie).")
    if not liv["cgv"]:
        erreurs.append("Acceptez les conditions de vente et d'annulation des produits frais.")
    return erreurs


def panier(request):
    lignes, total = contenu_panier(request)
    client = client_de(request.user)
    prec = request.session.get(LIVRAISON, {})
    premiere = livraison.premiere_date_possible()
    return render(request, "client/panier.html", {
        "lignes": lignes, "total": total, "client": client,
        "a_erreurs": any(l["erreur"] for l in lignes),
        "communes": livraison.COMMUNES, "creneaux": livraison.CRENEAUX,
        "express_ok": livraison.express_disponible(), "express_de": livraison.EXPRESS_DE, "express_a": livraison.EXPRESS_A,
        "date_min": premiere, "date_max": timezone.localdate() + timedelta(days=livraison.JOURS_MAX),
        "liv": {"mode": prec.get("mode") or "programmee", "jour": prec.get("jour") or premiere.isoformat(),
                "creneau": prec.get("creneau") or "matin",
                "commune": prec.get("commune") or (client.ville.lower() if client and client.ville else ""),
                "adresse": prec.get("adresse") or (client.adresse if client else "")},
        "texte_cgv": livraison.TEXTE_CGV, "texte_conakry": livraison.TEXTE_CONAKRY,
        "jours": Abonnement.JOURS, "frequences": Abonnement.FREQUENCES, "jours_mois": range(1, 29),
    })


@require_POST
def commander(request):
    """Bouton « Commander » du panier : enregistre les quantités puis passe la commande."""
    if request.POST.get("action") == "abonner":      # « M'abonner » arrivé ici : c'est un abonnement
        from .abonnements import abonnement_creer
        return abonnement_creer(request)
    enregistrer_quantites(request)
    if not request.user.is_authenticated:
        messages.info(request, "Connectez-vous ou créez votre compte pour finaliser la commande : votre panier est conservé.")
        return redirect(f"{reverse('panier')}?compte=connexion")
    client = client_de(request.user)
    if not client:
        messages.error(request, "Ce compte n'est pas un compte client : créez un compte client pour commander.")
        return redirect("panier")
    lignes, total = contenu_panier(request)
    if not lignes:
        messages.error(request, "Votre panier est vide.")
        return redirect("boutique")
    liv = lire_livraison(request)
    memoriser_livraison(request, liv)
    erreurs = [f"{l['produit'].nom} : {l['erreur']}" for l in lignes if l["erreur"]] + erreurs_livraison(liv)
    if erreurs:
        for e in erreurs:
            messages.error(request, e)
        return redirect("panier")

    express = liv["mode"] == livraison.EXPRESS
    with transaction.atomic():
        cmd = Commande.objects.create(
            client=client, statut=Commande.CONFIRMEE, en_ligne=True,   # confirmée automatiquement
            adresse_livraison=liv["adresse"], notes=request.POST.get("notes", "").strip(),
            mode_livraison=liv["mode"], commune=liv["commune"],
            date_livraison=timezone.localdate() if express else liv["jour"],
            creneau="" if express else liv["creneau"], conditions_acceptees_le=timezone.now(),
        )
        LigneCommande.objects.bulk_create([
            LigneCommande(commande=cmd, produit=l["produit"], quantite=l["quantite"], prix_unitaire=l["prix"])
            for l in lignes])
        # Pas d'étape de validation : la facture est créée tout de suite, le client peut payer
        Facture.objects.create(commande=cmd, date_echeance=timezone.localdate() + timedelta(days=30))
        Notification.aux_admins(
            f"Nouvelle commande {cmd.numero}",
            f"{client.nom} · {len(lignes)} produit(s) · {total:,.0f} GNF · confirmée automatiquement".replace(",", " "),
            reverse("commande_detail", args=[cmd.pk]), "commande", client=client,
            details=["Produits", *(f"  - {l['produit'].nom} : {_fmt(l['quantite'])} {l['produit'].unite}" for l in lignes),
                     f"Livraison : {cmd.get_mode_livraison_display()} le {cmd.date_livraison:%d/%m/%Y} "
                     f"{cmd.get_creneau_display()}".rstrip(),
                     f"Adresse : {cmd.get_commune_display()}, {cmd.adresse_livraison}",
                     *([f"Note : {cmd.notes}"] if cmd.notes else [])])
    request.session[PANIER] = {}
    cond = cmd.conditions_annulation()
    limite = (f" Annulation gratuite possible jusqu'à {timezone.localtime(cond['limite_gratuite']):%H:%M le %d/%m}."
              if cond["limite_gratuite"] else "")
    messages.success(request, f"Merci ! Votre commande {cmd.numero} est confirmée. Voici votre reçu : vous pouvez payer dès maintenant.{limite}")
    return redirect("client_commande", pk=cmd.pk)


# --------------------------------------------------------------------------- compte client
def _est_ajax(request):
    return request.headers.get("X-Requested-With") == "XMLHttpRequest"


def _adresse_sure(request, champ):
    """Adresse reçue dans « champ », uniquement si elle appartient à ce site."""
    s = request.POST.get(champ) or request.GET.get(champ)
    if s and url_has_allowed_host_and_scheme(s, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return s
    return ""


def _suivant(request, defaut):
    """Page demandée avant la connexion, sinon la page où se trouvait le client, sinon « defaut »."""
    return _adresse_sure(request, "next") or _adresse_sure(request, "page") or reverse(defaut)


def _apres_connexion(request, user):
    """Le personnel arrive dans la gestion, le client reste sur le site."""
    if user.is_staff and not client_de(user):
        return _adresse_sure(request, "next") or reverse("dashboard")
    return _suivant(request, "panier" if request.session.get("panier") else "mon_profil")


@never_cache
@sensitive_post_parameters("password")
def connexion(request):
    """Pas de page de connexion à part : une fenêtre s'ouvre sur la boutique et envoie le formulaire (réponse JSON)."""
    if request.method != "POST":
        if request.user.is_authenticated:
            return redirect(_apres_connexion(request, request.user))
        suite = {"compte": "connexion"}
        if _adresse_sure(request, "next"):
            suite["next"] = _adresse_sure(request, "next")
        return redirect(f"{reverse('boutique')}?{urlencode(suite)}")
    ident, mdp = request.POST.get("username", "").strip(), request.POST.get("password", "")
    if not ident or not mdp:
        return JsonResponse({"ok": False, "erreur": "Saisissez votre email et votre mot de passe."}, status=400)
    user = authenticate(request, username=ident, password=mdp)
    if user is None:
        return JsonResponse({"ok": False, "erreur": "Email ou mot de passe incorrect, ou compte désactivé."}, status=400)
    panier = request.session.get("panier", {})
    login(request, user)
    if panier:
        request.session["panier"] = panier   # le panier survit à la connexion
    nom = (client_de(user).nom if client_de(user) else "") or user.first_name or user.username
    messages.success(request, f"Bonjour {nom}, vous êtes connecté(e).")
    return JsonResponse({"ok": True, "redirect": _apres_connexion(request, user)})


def inscription(request):
    """Création de compte depuis le site : toujours un compte CLIENT (jamais d'accès à la gestion)."""
    if request.user.is_authenticated and not _est_ajax(request):
        return redirect("mon_profil")
    form = InscriptionForm(request.POST or None)
    if request.method == "POST" and _est_ajax(request) and not form.is_valid():
        return JsonResponse({"ok": False, "erreurs": {k: [str(e) for e in v] for k, v in form.errors.items()}}, status=400)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        with transaction.atomic():
            user = get_user_model().objects.create_user(
                username=d["email"], email=d["email"], password=d["mot_de_passe"], first_name=d["nom"][:150],
                is_staff=False, is_superuser=False)
            client = Client.objects.create(user=user, nom=d["nom"], type_client=d["type_client"], telephone=d["telephone"],
                                           email=d["email"], ville=d["ville"], adresse=d["adresse"])
            Notification.aux_admins("Nouveau client inscrit", f"{d['nom']} · {d['ville']}",
                                    reverse("client_list") + f"?q={d['email']}", "info", client=client)
        panier = request.session.get("panier", {})
        login(request, user, backend="ventes.backends.EmailOuUsernameBackend")
        if panier:
            request.session["panier"] = panier
        messages.success(request, f"Bienvenue {d['nom']} ! Votre compte client est créé.")
        url = _suivant(request, "panier" if panier else "boutique")
        if _est_ajax(request):
            return JsonResponse({"ok": True, "redirect": url})
        return redirect(url)
    return render(request, "client/inscription.html", {"form": form})


@login_required
def mon_profil(request):
    """Le client met à jour ses informations. Le mot de passe se change par email (voir mot_de_passe.py)."""
    client = client_de(request.user)
    if not client:
        if request.user.is_staff:
            return redirect("dashboard")
        messages.error(request, "Aucun profil client n'est associé à ce compte.")
        return redirect("boutique")
    from .abonnements import generer_sans_bloquer
    generer_sans_bloquer()
    user = request.user
    form = ProfilForm(request.POST or None, user=user, initial={
        "nom": client.nom, "type_client": client.type_client, "telephone": client.telephone,
        "email": user.email or client.email, "ville": client.ville, "adresse": client.adresse})

    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        with transaction.atomic():
            # L'identifiant suit l'email, sauf identifiant historique sans « @ »
            if "@" in user.username:
                user.username = d["email"]
            user.email, user.first_name, user.last_name = d["email"], d["nom"], ""
            user.save(update_fields=["username", "email", "first_name", "last_name"])
            for champ in ("nom", "type_client", "telephone", "email", "ville", "adresse"):
                setattr(client, champ, d[champ])
            client.save()
        messages.success(request, "Vos informations ont été mises à jour.")
        return redirect("mon_profil")
    return render(request, "client/profil.html", {"form": form})


@login_required
def mes_commandes(request):
    client = client_de(request.user)
    if not client:
        return redirect("mon_profil")
    cmds = client.commandes.select_related("facture").prefetch_related("lignes", "facture__paiements")
    statut = request.GET.get("statut", "")
    if statut:
        cmds = cmds.filter(statut=statut)
    return render(request, "client/mes_commandes.html", {
        "page": paginer(request, cmds, 10), "statut": statut, "statuts": Commande.STATUTS})


@login_required
def client_commande(request, pk):
    cmd = commande_du_client(request, pk)
    facture = getattr(cmd, "facture", None) if hasattr(cmd, "facture") else None
    etapes = [
        ("Commande confirmée", True),
        ("Payée", bool(facture and facture.statut == Facture.PAYEE)),
        ("En préparation", cmd.statut in (Commande.EN_PREPARATION, Commande.EN_LIVRAISON, Commande.LIVREE)),
        ("En livraison", cmd.statut in (Commande.EN_LIVRAISON, Commande.LIVREE)),
        ("Livrée", cmd.statut == Commande.LIVREE),
    ]
    cond = cmd.conditions_annulation()
    vient_de_payer = request.session.get(VIENT_DE_PAYER) == cmd.pk
    if vient_de_payer:
        del request.session[VIENT_DE_PAYER]       # la fenêtre des délais ne s'ouvre qu'une fois
    return render(request, "client/recu.html", {
        "vient_de_payer": vient_de_payer,
        "cmd": cmd, "facture": facture, "etapes": etapes, "est_partage": bool(AchatPartage.de_la_commande(cmd)), "peut_annuler": cond["possible"], "cond": cond,
        "a_rembourser": livraison.montant_rembourse(cmd, cond["taux"]) if cond["possible"] else 0,
        "peut_payer": bool(facture and facture.reste_a_payer > 0 and facture.montant_en_verification == 0
                           and cmd.statut != Commande.ANNULEE),
    })


def peut_annuler(cmd):
    return cmd.conditions_annulation()["possible"]


def annuler_commande(cmd, par, taux, motif=""):
    """Annule la commande selon la grille : calcule le remboursement, clôt les paiements en attente."""
    a_rembourser = livraison.montant_rembourse(cmd, taux)
    with transaction.atomic():
        cmd.statut = Commande.ANNULEE
        cmd.date_annulation = timezone.now()
        cmd.annulee_par, cmd.motif_annulation = par, motif[:255]
        cmd.taux_remboursement, cmd.montant_a_rembourser = taux, a_rembourser
        cmd.save(update_fields=["statut", "date_annulation", "annulee_par", "motif_annulation",
                                "taux_remboursement", "montant_a_rembourser"])
        facture = getattr(cmd, "facture", None) if hasattr(cmd, "facture") else None
        if facture:
            facture.paiements.filter(statut=Paiement.EN_VERIFICATION).update(statut=Paiement.REJETE)
            if not facture.paiements.filter(statut=Paiement.CONFIRME).exists():
                facture.paiements.all().delete()
                facture.delete()          # rien n'a été encaissé : pas de facture pour une commande annulée
    return a_rembourser


@login_required
@require_POST
def client_annuler(request, pk):
    cmd = commande_du_client(request, pk)
    cond = cmd.conditions_annulation()
    if not cond["possible"]:
        messages.error(request, cond["message"] + " Contactez-nous si besoin.")
        return redirect("client_commande", pk=cmd.pk)
    if cond["retenue"] and request.POST.get("accepte_retenue") != "on":
        messages.error(request, f"Confirmez que vous acceptez la retenue de {cond['retenue']} % pour annuler.")
        return redirect("client_commande", pk=cmd.pk)
    motif = request.POST.get("motif", "").strip()
    montant = annuler_commande(cmd, "client", cond["taux"], motif)
    partage = AchatPartage.de_la_commande(cmd)
    autre = partage and (partage.commande_partenaire if partage.commande_initiateur_id == cmd.pk else partage.commande_initiateur)
    rembourse = f" · à rembourser : {montant:,.0f} GNF ({cond['taux']} %)".replace(",", " ") if montant else ""
    Notification.aux_admins(f"Commande {cmd.numero} annulée par le client",
                            f"{cmd.client.nom}{rembourse}{' · ' + motif if motif else ''}",
                            reverse("commande_detail", args=[cmd.pk]), "refus", client=cmd.client,
                            details=[f"Achat partagé #{partage.pk} : l'autre part ({autre.numero}, {autre.client.nom}, "
                                     f"{autre.get_statut_display().lower()}) n'est pas annulée."] if autre else [])
    if montant:
        messages.success(request, f"La commande {cmd.numero} est annulée. Remboursement prévu : "
                                  f"{montant:,.0f} GNF ({cond['taux']} % des sommes payées).".replace(",", " "))
    else:
        messages.success(request, f"La commande {cmd.numero} est annulée.")
    return redirect("client_commande", pk=cmd.pk)


@login_required
def client_payer(request, pk):
    cmd = commande_du_client(request, pk)
    facture = getattr(cmd, "facture", None) if hasattr(cmd, "facture") else None
    if not facture or cmd.statut == Commande.ANNULEE:
        messages.error(request, "Cette commande ne peut pas être payée (annulée ou sans facture) : contactez-nous.")
        return redirect("client_commande", pk=pk)
    if facture.reste_a_payer <= 0:
        messages.info(request, "Cette commande est déjà payée.")
        return redirect("client_commande", pk=pk)
    if facture.montant_en_verification > 0:
        messages.info(request, "Votre paiement est en cours de vérification.")
        return redirect("client_commande", pk=pk)
    form = PaiementClientForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        # Paiement confirmé automatiquement : aucune validation côté admin
        p = Paiement.objects.create(facture=facture, montant=facture.reste_a_payer, mode=form.cleaned_data["mode"],
                                    reference=form.cleaned_data["reference"], statut=Paiement.CONFIRME,
                                    par_client=True)
        montant = f"{p.montant:,.0f} GNF".replace(",", " ")
        Notification.aux_admins(f"Paiement reçu – {cmd.numero}",
                                f"{cmd.client.nom} · {p.get_mode_display()} · {montant} · réf. {p.reference or '—'}",
                                reverse("facture_detail", args=[facture.pk]), "paiement", client=cmd.client)
        Notification.au_client(cmd.client, f"Paiement confirmé – {cmd.numero}",
                               f"Nous avons bien enregistré votre paiement de {montant}. Merci !",
                               reverse("client_commande", args=[cmd.pk]), "validation")
        request.session[VIENT_DE_PAYER] = cmd.pk
        messages.success(request, f"Paiement de {montant} confirmé. Merci ! Votre commande est payée.")
        return redirect("client_commande", pk=pk)
    return render(request, "client/payer.html", {
        "cmd": cmd, "facture": facture, "form": form,
        "instructions": getattr(settings, "AZIRATE_PAIEMENT", {}),
    })


# --------------------------------------------------------------------------- notifications (admin et client)
@login_required
def notifications(request):
    qs = request.user.notifications.all()
    page = paginer(request, qs, 15)
    gabarit = "ventes/notifications.html" if request.user.is_staff else "client/notifications.html"
    return render(request, gabarit, {"page": page})


@login_required
def notification_ouvrir(request, pk):
    n = get_object_or_404(Notification, pk=pk, destinataire=request.user)
    if not n.lue:
        n.lue = True
        n.save(update_fields=["lue"])
    return redirect(n.lien or "notifications")


@login_required
@require_POST
def notifications_tout_lire(request):
    request.user.notifications.filter(lue=False).update(lue=True)
    return redirect(request.POST.get("suivant") or "notifications")


@login_required
def notifications_compteur(request):
    """Interrogé toutes les 20 s par la page pour afficher les nouvelles notifications sans recharger."""
    qs = request.user.notifications.filter(lue=False)
    depuis = request.GET.get("depuis")
    nouvelles = qs.filter(pk__gt=depuis) if depuis and depuis.isdigit() else qs.none()
    return JsonResponse({
        "nb": qs.count(),
        "dernier": request.user.notifications.order_by("-pk").values_list("pk", flat=True).first() or 0,
        "nouvelles": [{"titre": n.titre, "message": n.message, "url": reverse("notification_ouvrir", args=[n.pk])}
                      for n in nouvelles[:3]],
    })
