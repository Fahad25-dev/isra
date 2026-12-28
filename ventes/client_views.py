"""Site client : boutique, panier, commande en ligne, reçu, paiement et notifications."""
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, get_user_model, login
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count, Q
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils import timezone
from django.views.decorators.http import require_POST

from .forms import InscriptionForm, PaiementClientForm
from .models import Categorie, Client, Commande, Facture, LigneCommande, Notification, Paiement, Produit
from .views import paginer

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
    lignes, total = [], Decimal("0")
    for pid, qte in list(panier.items()):
        p = produits.get(pid)
        if not p:                    # produit supprimé ou désactivé
            panier.pop(pid, None)
            request.session.modified = True
            continue
        qte = _dec(qte) or p.quantite_min
        erreur = verifier_quantite(p, qte)
        montant = (qte * p.prix_vente).quantize(Decimal("0.01"))
        total += montant
        lignes.append({"produit": p, "quantite": qte, "montant": montant, "erreur": erreur})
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
def boutique(request):
    cat = request.GET.get("categorie", "")
    q = request.GET.get("q", "").strip()
    produits = Produit.avec_stock().filter(actif=True).order_by("categorie__nom", "nom")
    if cat:
        produits = produits.filter(categorie_id=cat)
    if q:
        produits = produits.filter(Q(nom__icontains=q) | Q(description__icontains=q) | Q(categorie__nom__icontains=q))
    categories = Categorie.objects.annotate(n=Count("produits", filter=Q(produits__actif=True))).filter(n__gt=0)
    return render(request, "client/boutique.html", {
        "page": paginer(request, produits, 12), "categories": categories, "categorie_active": cat, "q": q,
        "panier": panier_session(request),
    })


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
    panier_session(request).pop(str(pk), None)
    request.session.modified = True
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


def panier(request):
    lignes, total = contenu_panier(request)
    client = client_de(request.user)
    return render(request, "client/panier.html", {
        "lignes": lignes, "total": total, "client": client,
        "a_erreurs": any(l["erreur"] for l in lignes),
    })


@require_POST
def commander(request):
    """Bouton « Commander » du panier : enregistre les quantités puis passe la commande."""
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
    erreurs = [f"{l['produit'].nom} : {l['erreur']}" for l in lignes if l["erreur"]]
    if erreurs:
        for e in erreurs:
            messages.error(request, e)
        return redirect("panier")

    with transaction.atomic():
        cmd = Commande.objects.create(
            client=client, statut=Commande.CONFIRMEE, en_ligne=True,   # confirmée automatiquement
            adresse_livraison=request.POST.get("adresse_livraison", "").strip() or client.adresse or client.ville,
            notes=request.POST.get("notes", "").strip(),
        )
        LigneCommande.objects.bulk_create([
            LigneCommande(commande=cmd, produit=l["produit"], quantite=l["quantite"], prix_unitaire=l["produit"].prix_vente)
            for l in lignes])
        # Pas d'étape de validation : la facture est créée tout de suite, le client peut payer
        Facture.objects.create(commande=cmd, date_echeance=timezone.localdate() + timedelta(days=30))
        Notification.aux_admins(
            f"Nouvelle commande {cmd.numero}",
            f"{client.nom} · {len(lignes)} produit(s) · {total:,.0f} GNF · confirmée automatiquement".replace(",", " "),
            reverse("commande_detail", args=[cmd.pk]), "commande")
    request.session[PANIER] = {}
    messages.success(request, f"Merci ! Votre commande {cmd.numero} est confirmée. Voici votre reçu : vous pouvez payer dès maintenant.")
    return redirect("client_commande", pk=cmd.pk)


# --------------------------------------------------------------------------- compte client
def _est_ajax(request):
    return request.headers.get("X-Requested-With") == "XMLHttpRequest"


def _suivant(request, defaut):
    """Page où revenir après connexion (uniquement une adresse de ce site)."""
    s = request.POST.get("next") or request.GET.get("next")
    if s and url_has_allowed_host_and_scheme(s, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return s
    return reverse(defaut) if defaut and "/" not in defaut else defaut


@require_POST
def connexion_client(request):
    """Connexion depuis le modal du site (réponse JSON)."""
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
    if user.is_staff and not client_de(user):
        url = reverse("dashboard")
    else:
        url = _suivant(request, "panier" if panier else "espace_client")
    nom = (client_de(user).nom if client_de(user) else "") or user.first_name or user.username
    return JsonResponse({"ok": True, "redirect": url, "message": f"Bonjour {nom} !"})


def inscription(request):
    """Création de compte depuis le site : toujours un compte CLIENT (jamais d'accès à la gestion)."""
    if request.user.is_authenticated and not _est_ajax(request):
        return redirect("espace_client")
    form = InscriptionForm(request.POST or None)
    if request.method == "POST" and _est_ajax(request) and not form.is_valid():
        return JsonResponse({"ok": False, "erreurs": {k: [str(e) for e in v] for k, v in form.errors.items()}}, status=400)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        with transaction.atomic():
            user = get_user_model().objects.create_user(
                username=d["email"], email=d["email"], password=d["mot_de_passe"], first_name=d["nom"][:150],
                is_staff=False, is_superuser=False)
            Client.objects.create(user=user, nom=d["nom"], type_client=d["type_client"], telephone=d["telephone"],
                                  email=d["email"], ville=d["ville"], adresse=d["adresse"])
            Notification.aux_admins("Nouveau client inscrit", f"{d['nom']} · {d['ville']}",
                                    reverse("client_list") + f"?q={d['email']}", "info")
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
def espace_client(request):
    if request.user.is_staff and not client_de(request.user):
        return redirect("dashboard")
    client = client_de(request.user)
    if not client:
        messages.error(request, "Aucun profil client n'est associé à ce compte.")
        return redirect("boutique")
    cmds = client.commandes.select_related("facture").prefetch_related("lignes", "facture__paiements")
    return render(request, "client/espace.html", {
        "client": client, "dernieres": cmds[:5],
        "nb_total": cmds.count(),
        "nb_payees": cmds.filter(facture__statut=Facture.PAYEE).count(),
        "a_payer": [c for c in cmds.filter(statut__in=[Commande.CONFIRMEE, Commande.EN_LIVRAISON, Commande.LIVREE])
                    if hasattr(c, "facture") and c.facture.statut != Facture.PAYEE][:5],
    })


@login_required
def mes_commandes(request):
    client = client_de(request.user)
    if not client:
        return redirect("espace_client")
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
        ("En livraison", cmd.statut in (Commande.EN_LIVRAISON, Commande.LIVREE)),
        ("Livrée", cmd.statut == Commande.LIVREE),
    ]
    return render(request, "client/recu.html", {
        "cmd": cmd, "facture": facture, "etapes": etapes, "peut_annuler": peut_annuler(cmd),
        "peut_payer": bool(facture and facture.reste_a_payer > 0 and facture.montant_en_verification == 0
                           and cmd.statut != Commande.ANNULEE),
    })


def peut_annuler(cmd):
    """Le client peut annuler tant que rien n'est payé (ni déclaré) et que la livraison n'a pas commencé."""
    if cmd.statut not in (Commande.EN_ATTENTE, Commande.CONFIRMEE):
        return False
    facture = getattr(cmd, "facture", None) if hasattr(cmd, "facture") else None
    return not (facture and facture.paiements.exclude(statut=Paiement.REJETE).exists())


@login_required
@require_POST
def client_annuler(request, pk):
    cmd = commande_du_client(request, pk)
    if not peut_annuler(cmd):
        messages.error(request, "Cette commande ne peut plus être annulée en ligne (paiement envoyé ou livraison en cours) : contactez-nous.")
    else:
        with transaction.atomic():
            cmd.statut = Commande.ANNULEE
            cmd.save(update_fields=["statut"])
            if hasattr(cmd, "facture"):
                cmd.facture.paiements.all().delete()   # uniquement des paiements rejetés
                cmd.facture.delete()                   # pas de facture pour une commande annulée
        Notification.aux_admins(f"Commande {cmd.numero} annulée par le client", cmd.client.nom,
                                reverse("commande_detail", args=[cmd.pk]), "refus")
        messages.success(request, f"La commande {cmd.numero} a été annulée.")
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
        p = Paiement.objects.create(facture=facture, montant=facture.reste_a_payer, mode=form.cleaned_data["mode"],
                                    reference=form.cleaned_data["reference"], statut=Paiement.EN_VERIFICATION,
                                    par_client=True)
        Notification.aux_admins(
            f"Paiement à vérifier – {cmd.numero}",
            f"{cmd.client.nom} · {p.get_mode_display()} · {p.montant:,.0f} GNF".replace(",", " "),
            reverse("facture_detail", args=[facture.pk]), "paiement")
        messages.success(request, "Paiement enregistré : nous le vérifions et vous serez notifié dès sa confirmation.")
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
