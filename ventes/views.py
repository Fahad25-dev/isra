import csv
from datetime import date, timedelta
from decimal import Decimal

from django.contrib import messages
from .acces import StaffRequiredMixin, staff_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, DecimalField, ExpressionWrapper, F, ProtectedError, Q, Sum
from django.db.models.functions import Coalesce, TruncMonth
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views import generic
from django.views.decorators.http import require_POST

from . import forms
from .models import (ZERO, AchatPartage, Approvisionnement, Categorie, Client, Commande, Facture, Fournisseur,
                     LigneCommande, Notification, Paiement, Produit, Promotion)

MONTANT = ExpressionWrapper(F("quantite") * F("prix_unitaire"),
                            output_field=DecimalField(max_digits=18, decimal_places=2))
MOIS_FR = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]
PALETTE = ["#2f7d33", "#203d82", "#4fac4a", "#9ccc65", "#00897b", "#f9a825", "#ef6c00", "#6d4c41",
           "#26a69a", "#7cb342", "#c0ca33", "#8d6e63", "#5c6bc0"]


# --------------------------------------------------------------------------- utilitaires
def liste_mois(n, fin=None):
    """Les n derniers premiers-du-mois, du plus ancien au plus récent."""
    fin = (fin or date.today()).replace(day=1)
    mois, y, m = [], fin.year, fin.month
    for _ in range(n):
        mois.append(date(y, m, 1))
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return list(reversed(mois))


def label_mois(d):
    return f"{MOIS_FR[d.month - 1]} {d:%y}"


def _d(v):
    return v.date() if hasattr(v, "date") else v


def lignes_valides():
    return LigneCommande.objects.exclude(commande__statut=Commande.ANNULEE)


def serie_mensuelle(qs, mois, champ):
    d = {_d(r["mois"]): float(r[champ] or 0) for r in qs}
    return [d.get(m, 0) for m in mois]


def evolution_produits(produits, mois):
    """{produit_id: {'qte': [...], 'ca': [...]}} alignés sur `mois`."""
    rows = (lignes_valides().filter(produit__in=produits, commande__date__gte=mois[0])
            .annotate(mois=TruncMonth("commande__date"))
            .values("produit_id", "mois").annotate(qte=Sum("quantite"), ca=Sum(MONTANT)))
    idx = {m: i for i, m in enumerate(mois)}
    res = {p.pk: {"qte": [0] * len(mois), "ca": [0] * len(mois)} for p in produits}
    for r in rows:
        m = _d(r["mois"])
        if m in idx and r["produit_id"] in res:
            res[r["produit_id"]]["qte"][idx[m]] = float(r["qte"] or 0)
            res[r["produit_id"]]["ca"][idx[m]] = float(r["ca"] or 0)
    return res


def paginer(request, elements, par_page=10, param="page"):
    """Découpe une liste ou un queryset en pages (paramètre GET `param`)."""
    return Paginator(elements, par_page).get_page(request.GET.get(param))


def tendance(serie):
    """Variation (%) des 3 derniers mois par rapport aux 3 précédents."""
    recent, avant = sum(serie[-3:]), sum(serie[-6:-3])
    return round((recent - avant) / avant * 100, 1) if avant else None


# --------------------------------------------------------------------------- tableau de bord
class DashboardView(StaffRequiredMixin, generic.TemplateView):
    template_name = "ventes/dashboard.html"

    def get(self, request, *args, **kwargs):
        from .abonnements import generer_sans_bloquer
        generer_sans_bloquer()          # commandes des abonnements dont la livraison approche
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        try:
            nb_mois = int(self.request.GET.get("mois", 12))
        except ValueError:
            nb_mois = 12
        nb_mois = nb_mois if nb_mois in (3, 6, 12, 24) else 12
        mois = liste_mois(nb_mois)
        lignes = lignes_valides()
        debut_mois = date.today().replace(day=1)
        debut_prec = (debut_mois - timedelta(days=1)).replace(day=1)

        somme = lambda qs: qs.aggregate(t=Coalesce(Sum(MONTANT), ZERO))["t"]
        ca_mois = somme(lignes.filter(commande__date__gte=debut_mois))
        ca_prec = somme(lignes.filter(commande__date__gte=debut_prec, commande__date__lt=debut_mois))

        alertes = [p for p in Produit.avec_stock() if p.stock_calc <= p.seuil_alerte]
        impayes = sum((f.reste_a_payer for f in Facture.objects.exclude(statut=Facture.PAYEE)
                       .prefetch_related("commande__lignes", "paiements")), Decimal("0"))
        ctx["kpi"] = {
            "ca_total": somme(lignes), "ca_mois": ca_mois,
            "evol": round(float((ca_mois - ca_prec) / ca_prec * 100), 1) if ca_prec else None,
            "nb_commandes": Commande.objects.exclude(statut=Commande.ANNULEE).count(),
            "commandes_attente": Commande.objects.filter(statut=Commande.EN_ATTENTE).count(),
            "nb_clients": Client.objects.count(), "nb_produits": Produit.objects.count(),
            "nb_categories": Categorie.objects.count(), "impayes": impayes, "nb_alertes": len(alertes),
        }

        periode = lignes.filter(commande__date__gte=mois[0]).annotate(mois=TruncMonth("commande__date"))
        ca_mensuel = serie_mensuelle(periode.values("mois").annotate(v=Sum(MONTANT)), mois, "v")
        cmd_mensuel = serie_mensuelle(
            Commande.objects.exclude(statut=Commande.ANNULEE).filter(date__gte=mois[0])
            .annotate(mois=TruncMonth("date")).values("mois").annotate(v=Count("id")), mois, "v")

        cat_mois = {(r["produit__categorie_id"], _d(r["mois"])): float(r["v"] or 0)
                    for r in periode.values("mois", "produit__categorie_id").annotate(v=Sum(MONTANT))}

        categories = list(Categorie.objects.prefetch_related("produits"))
        evo = evolution_produits([p for c in categories for p in c.produits.all()], mois)
        categories_data = []
        for c in categories:
            serie = [cat_mois.get((c.pk, m), 0) for m in mois]
            prods = []
            for i, p in enumerate(c.produits.all()):
                qte, ca = evo[p.pk]["qte"], evo[p.pk]["ca"]
                prods.append({"id": p.pk, "nom": p.nom, "unite": p.get_unite_display(),
                              "couleur": PALETTE[i % len(PALETTE)], "qte": qte, "ca": ca,
                              "total_qte": sum(qte), "total_ca": sum(ca), "tendance": tendance(ca)})
            prods.sort(key=lambda x: -x["total_ca"])
            categories_data.append({"id": c.pk, "nom": c.nom, "icone": c.icone, "couleur": c.couleur,
                                    "serie": serie, "total": sum(serie), "tendance": tendance(serie),
                                    "produits": prods})

        top = sorted(((p["nom"], p["total_ca"], c["couleur"]) for c in categories_data for p in c["produits"]),
                     key=lambda x: -x[1])[:10]
        statuts = dict(Commande.objects.values_list("statut").annotate(n=Count("id")))
        ctx["chart_data"] = {
            "labels": [label_mois(m) for m in mois],
            "ca_mensuel": ca_mensuel, "cmd_mensuel": cmd_mensuel, "categories": categories_data,
            "top": {"labels": [t[0] for t in top], "data": [t[1] for t in top], "couleurs": [t[2] for t in top]},
            "statuts": {"labels": [l for _, l in Commande.STATUTS],
                        "data": [statuts.get(k, 0) for k, _ in Commande.STATUTS]},
        }
        ctx.update(categories_data=categories_data, nb_mois=nb_mois,
                   alertes=sorted(alertes, key=lambda p: p.stock_calc)[:8],
                   dernieres_commandes=Commande.objects.select_related("client").prefetch_related("lignes")[:7])
        return ctx


# --------------------------------------------------------------------------- CRUD générique
class CrudMixin(StaffRequiredMixin):
    titre = titre_singulier = url_base = ""
    icone = "bi-list"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        feminin = self.titre_singulier in ("Catégorie", "Commande", "Facture", "Promotion")
        ctx.update(nouveau="Nouvelle" if feminin else "Nouvel" if self.titre_singulier[:1] in "AEIOU" else "Nouveau",
                   article="une" if feminin else "un")
        ctx.update(titre=self.titre, titre_singulier=self.titre_singulier, icone=self.icone,
                   url_base=self.url_base, url_liste=reverse(f"{self.url_base}_list"),
                   url_creer=reverse(f"{self.url_base}_create"))
        return ctx


class CrudList(CrudMixin, generic.ListView):
    template_name = "ventes/crud_list.html"
    paginate_by = 15
    a_detail = False
    colonnes = []      # (libellé, attribut, type) — type : text|money|qty|date|bool|stock
    recherche = []
    filtres = []       # (paramètre GET, lookup ORM, [(valeur, libellé)])

    def get_filtres(self):
        return self.filtres

    def get_queryset(self):
        qs = super().get_queryset()
        q = self.request.GET.get("q", "").strip()
        if q and self.recherche:
            cond = Q()
            for f in self.recherche:
                cond |= Q(**{f"{f}__icontains": q})
            qs = qs.filter(cond)
        for param, lookup, _ in self.get_filtres():
            if self.request.GET.get(param):
                qs = qs.filter(**{lookup: self.request.GET[param]})
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx.update(colonnes=self.colonnes, q=self.request.GET.get("q", ""), a_detail=self.a_detail,
                   filtres=[(p, choix, self.request.GET.get(p, "")) for p, _, choix in self.get_filtres()])
        return ctx


class CrudCreate(CrudMixin, generic.CreateView):
    template_name = "ventes/crud_form.html"

    def get_success_url(self):
        return reverse(f"{self.url_base}_list")

    def form_valid(self, form):
        messages.success(self.request, f"{self.titre_singulier} enregistré(e) avec succès.")
        return super().form_valid(form)


class CrudUpdate(CrudCreate, generic.UpdateView):
    pass


class CrudDelete(CrudMixin, generic.DeleteView):
    template_name = "ventes/crud_confirm_delete.html"

    def get_form_class(self):
        from django.forms import Form
        return Form  # formulaire de confirmation vide (les mixins définissent form_class pour create/update)

    def get_success_url(self):
        return reverse(f"{self.url_base}_list")

    def form_valid(self, form):
        try:
            self.object.delete()
        except ProtectedError:
            messages.error(self.request, "Suppression impossible : cet élément est utilisé ailleurs "
                                         "(produits, commandes, factures…).")
            return redirect(self.get_success_url())
        messages.success(self.request, f"{self.titre_singulier} supprimé(e).")
        self.apres_suppression()
        return redirect(self.get_success_url())

    def apres_suppression(self):
        """À compléter pour prévenir le client."""


def choix_categories():
    return [(str(c.pk), c.nom) for c in Categorie.objects.all()]


# ---- Catégories
class CategorieMixin:
    model, form_class = Categorie, forms.CategorieForm
    titre, titre_singulier, icone, url_base = "Catégories", "Catégorie", "bi-tags", "categorie"


class CategorieList(CategorieMixin, CrudList):
    template_name = "ventes/categorie_list.html"
    recherche = ["nom", "description"]

    def get_queryset(self):
        self.queryset = Categorie.objects.annotate(nb_produits=Count("produits", distinct=True)).order_by("nom")
        return super().get_queryset()

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ca = dict(lignes_valides().values_list("produit__categorie_id").annotate(t=Sum(MONTANT)))
        for c in ctx["object_list"]:
            c.ca = ca.get(c.pk, 0)
        return ctx


class CategorieCreate(CategorieMixin, CrudCreate): pass
class CategorieUpdate(CategorieMixin, CrudUpdate): pass
class CategorieDelete(CategorieMixin, CrudDelete): pass


class CategorieDetail(StaffRequiredMixin, generic.DetailView):
    model = Categorie
    template_name = "ventes/categorie_detail.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        mois = liste_mois(12)
        produits = list(Produit.avec_stock().filter(categorie=self.object))
        evo = evolution_produits(produits, mois)
        for i, p in enumerate(produits):
            p.couleur = PALETTE[i % len(PALETTE)]
            p.total_qte, p.total_ca = sum(evo[p.pk]["qte"]), sum(evo[p.pk]["ca"])
            p.tendance = tendance(evo[p.pk]["ca"])
        ctx["produits"] = paginer(self.request, produits, 10)
        ctx["chart_data"] = {"labels": [label_mois(m) for m in mois],
                             "produits": [{"nom": p.nom, "couleur": p.couleur, **evo[p.pk]} for p in produits]}
        ctx["ca_total"] = sum(p.total_ca for p in produits)
        return ctx


# ---- Produits
class ProduitMixin:
    model, form_class = Produit, forms.ProduitForm
    titre, titre_singulier, icone, url_base = "Produits", "Produit", "bi-basket2", "produit"


class ProduitList(ProduitMixin, CrudList):
    template_name = "ventes/produit_list.html"
    paginate_by = 12   # 3 lignes de 4 cartes
    recherche = ["nom", "categorie__nom", "description"]

    def get_filtres(self):
        return [("categorie", "categorie_id", choix_categories()),
                ("actif", "actif", [("True", "Actifs"), ("False", "Inactifs")])]

    def get_queryset(self):
        self.queryset = Produit.avec_stock().order_by("categorie__nom", "nom")
        return super().get_queryset()

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["categories"] = Categorie.objects.annotate(n=Count("produits"))
        ctx["categorie_active"] = self.request.GET.get("categorie", "")
        return ctx


class ProduitCreate(ProduitMixin, CrudCreate):
    def get_initial(self):
        return {"categorie": self.request.GET.get("categorie")}


class ProduitUpdate(ProduitMixin, CrudUpdate): pass
class ProduitDelete(ProduitMixin, CrudDelete): pass


class ProduitDetail(StaffRequiredMixin, generic.DetailView):
    model = Produit
    template_name = "ventes/produit_detail.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        p, mois = self.object, liste_mois(12)
        evo = evolution_produits([p], mois)[p.pk]
        prix = [round(ca / q) if q else None for ca, q in zip(evo["ca"], evo["qte"])]
        ctx["chart_data"] = {"labels": [label_mois(m) for m in mois], **evo, "prix": prix}
        ctx.update(total_qte=sum(evo["qte"]), total_ca=sum(evo["ca"]), tendance=tendance(evo["ca"]),
                   ventes=paginer(self.request, p.lignes.select_related("commande__client")
                                  .order_by("-commande__date", "-id"), 10, "pv"),
                   appros=paginer(self.request, p.approvisionnements.select_related("fournisseur"), 10, "pa"))
        return ctx


# ---- Clients
class ClientMixin:
    model, form_class = Client, forms.ClientForm
    titre, titre_singulier, icone, url_base = "Clients", "Client", "bi-people", "client"


class ClientList(ClientMixin, CrudList):
    a_detail = True
    recherche = ["nom", "telephone", "email", "ville"]
    colonnes = [("Nom", "nom", "text"), ("Type", "type_client", "text"), ("Téléphone", "telephone", "text"),
                ("Ville", "ville", "text"), ("Commandes", "nb_commandes", "text")]
    filtres = [("type", "type_client", Client.TYPES)]
    queryset = Client.objects.annotate(nb_commandes=Count("commandes")).order_by("nom")


class ClientCreate(ClientMixin, CrudCreate): pass
class ClientUpdate(ClientMixin, CrudUpdate): pass
class ClientDelete(ClientMixin, CrudDelete): pass


class ClientDetail(StaffRequiredMixin, generic.DetailView):
    model = Client
    template_name = "ventes/client_detail.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        cmds = list(self.object.commandes.select_related("facture").prefetch_related("lignes", "facture__paiements"))
        ctx["nb_commandes"] = len(cmds)
        ctx["commandes"] = paginer(self.request, cmds, 10)
        ctx["total_achats"] = sum((c.total for c in cmds if c.statut != Commande.ANNULEE), Decimal("0"))
        ctx["preferes"] = (lignes_valides().filter(commande__client=self.object)
                           .values("produit__nom", "produit__unite")
                           .annotate(ca=Sum(MONTANT), q=Sum("quantite")).order_by("-ca")[:5])
        return ctx


# ---- Fournisseurs
class FournisseurMixin:
    model, form_class = Fournisseur, forms.FournisseurForm
    titre, titre_singulier, icone, url_base = "Fournisseurs", "Fournisseur", "bi-truck", "fournisseur"


class FournisseurList(FournisseurMixin, CrudList):
    recherche = ["nom", "contact", "ville"]
    colonnes = [("Nom", "nom", "text"), ("Contact", "contact", "text"), ("Téléphone", "telephone", "text"),
                ("Ville / Région", "ville", "text"), ("Livraisons", "nb_appros", "text")]
    queryset = Fournisseur.objects.annotate(nb_appros=Count("approvisionnements")).order_by("nom")


class FournisseurCreate(FournisseurMixin, CrudCreate): pass
class FournisseurUpdate(FournisseurMixin, CrudUpdate): pass
class FournisseurDelete(FournisseurMixin, CrudDelete): pass


# ---- Approvisionnements (entrées de stock)
class ApproMixin:
    model, form_class = Approvisionnement, forms.ApprovisionnementForm
    titre, titre_singulier, icone, url_base = ("Approvisionnements", "Approvisionnement",
                                               "bi-box-arrow-in-down", "approvisionnement")


class ApproList(ApproMixin, CrudList):
    recherche = ["produit__nom", "fournisseur__nom", "reference"]
    colonnes = [("Date", "date", "date"), ("Produit", "produit", "text"), ("Fournisseur", "fournisseur", "text"),
                ("Quantité", "quantite", "qty"), ("Prix unitaire", "prix_unitaire", "money"),
                ("Montant", "montant", "money"), ("Référence", "reference", "text")]
    queryset = Approvisionnement.objects.select_related("produit__categorie", "fournisseur")

    def get_filtres(self):
        return [("categorie", "produit__categorie_id", choix_categories())]


class ApproCreate(ApproMixin, CrudCreate):
    def get_initial(self):
        return {"produit": self.request.GET.get("produit")}


class ApproUpdate(ApproMixin, CrudUpdate): pass
class ApproDelete(ApproMixin, CrudDelete): pass


# ---- Notifications au client pour les actions du personnel
def _gnf(v):
    return f"{v:,.0f} GNF".replace(",", " ")


def _prevenir(cmd, titre, message, type_="info", details=(), lien=None):
    Notification.au_client(cmd.client, titre, message, lien or reverse("client_commande", args=[cmd.pk]), type_, details)


def _prevenir_paiement(p):
    cmd = p.facture.commande
    titre, type_ = {
        Paiement.CONFIRME: (f"Paiement enregistré – {cmd.numero}", "validation"),
        Paiement.EN_VERIFICATION: (f"Paiement en vérification – {cmd.numero}", "paiement"),
        Paiement.REJETE: (f"Paiement non reçu – {cmd.numero}", "refus"),
    }[p.statut]
    reste = Facture.objects.get(pk=p.facture_id).reste_a_payer
    _prevenir(cmd, titre, f"{_gnf(p.montant)} ({p.get_mode_display()}). "
              + (f"Reste à payer : {_gnf(reste)}." if reste > 0 else "Votre commande est entièrement payée. Merci !"), type_)


def _prevenir_facture(f):
    echeance = f" à payer avant le {f.date_echeance:%d/%m/%Y}" if f.date_echeance else ""
    _prevenir(f.commande, f"Facture {f.numero} disponible", f"Commande {f.commande.numero} : {_gnf(f.montant_total)}{echeance}.",
              "paiement")


def _etat_commande(pk):
    """Photo de la commande, pour dire au client ce qui a changé (le statut a sa propre notification)."""
    cmd = Commande.objects.prefetch_related("lignes__produit").get(pk=pk)
    etat = {"Date": f"{cmd.date:%d/%m/%Y}", "Adresse de livraison": cmd.adresse_livraison or "—", "Note": cmd.notes or "—"}
    for l in cmd.lignes.all():
        texte = f"{l.quantite.normalize():f} {l.produit.unite} à {_gnf(l.prix_unitaire)}"
        etat[l.produit.nom] = f"{etat[l.produit.nom]} + {texte}" if l.produit.nom in etat else texte
    etat["Total"] = _gnf(cmd.total)
    return etat


# ---- Paiements
class PaiementMixin:
    model, form_class = Paiement, forms.PaiementForm
    titre, titre_singulier, icone, url_base = "Paiements", "Paiement", "bi-cash-coin", "paiement"


class PaiementList(PaiementMixin, CrudList):
    recherche = ["facture__numero", "facture__commande__client__nom", "reference"]
    colonnes = [("Date", "date", "date"), ("Facture", "facture", "text"),
                ("Client", "facture.commande.client", "text"), ("Mode", "mode", "text"),
                ("Montant", "montant", "money"), ("Statut", "statut", "statut"), ("Référence", "reference", "text")]
    filtres = [("mode", "mode", Paiement.MODES), ("statut", "statut", Paiement.STATUTS)]
    queryset = Paiement.objects.select_related("facture__commande__client")


class PaiementCreate(PaiementMixin, CrudCreate):
    def get_initial(self):
        init = super().get_initial()
        if self.request.GET.get("facture"):
            f = get_object_or_404(Facture, pk=self.request.GET["facture"])
            init.update(facture=f, montant=f.reste_a_payer)
        return init

    def form_valid(self, form):
        reponse = super().form_valid(form)
        _prevenir_paiement(self.object)
        return reponse

    def get_success_url(self):
        return self.object.facture.get_absolute_url()


class PaiementUpdate(PaiementMixin, CrudUpdate):
    def form_valid(self, form):
        reponse = super().form_valid(form)
        if {"facture", "montant", "mode", "statut"} & set(form.changed_data):
            _prevenir_paiement(self.object)
        return reponse


class PaiementDelete(PaiementMixin, CrudDelete):
    def apres_suppression(self):
        cmd = self.object.facture.commande
        _prevenir(cmd, f"Paiement retiré – {cmd.numero}",
                  f"Le paiement de {_gnf(self.object.montant)} a été retiré de votre facture. Contactez-nous si besoin.", "refus")


# ---- Commandes
class CommandeMixin:
    model = Commande
    titre, titre_singulier, icone, url_base = "Commandes", "Commande", "bi-cart3", "commande"


class CommandeList(CommandeMixin, CrudList):
    template_name = "ventes/commande_list.html"
    recherche = ["numero", "client__nom"]
    filtres = [("statut", "statut", Commande.STATUTS)]

    def get_queryset(self):
        self.queryset = Commande.objects.select_related("client").prefetch_related("lignes")
        qs = super().get_queryset()
        if self.request.GET.get("du"):
            qs = qs.filter(date__gte=self.request.GET["du"])
        if self.request.GET.get("au"):
            qs = qs.filter(date__lte=self.request.GET["au"])
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx.update(du=self.request.GET.get("du", ""), au=self.request.GET.get("au", ""))
        return ctx


class CommandeDelete(CommandeMixin, CrudDelete):
    def apres_suppression(self):
        _prevenir(self.object, f"Votre commande {self.object.numero} a été supprimée",
                  "Contactez-nous pour plus d'informations.", "refus", lien=reverse("mes_commandes"))


class CommandeFormView(StaffRequiredMixin, generic.View):
    template_name = "ventes/commande_form.html"

    def rendu(self, request, form, formset, objet):
        produits = {p.pk: {"prix": float(p.prix_vente), "unite": p.get_unite_display()}
                    for p in Produit.objects.all()}
        return render(request, self.template_name, {
            "form": form, "formset": formset, "object": objet if objet.pk else None, "produits_json": produits})

    def get(self, request, pk=None):
        objet = get_object_or_404(Commande, pk=pk) if pk else Commande()
        initial = {"client": request.GET["client"]} if request.GET.get("client") else {}   # sinon : client de la commande
        return self.rendu(request, forms.CommandeForm(instance=objet, initial=initial),
                          forms.LigneFormSet(instance=objet), objet)

    def post(self, request, pk=None):
        objet = get_object_or_404(Commande, pk=pk) if pk else Commande()
        ancien_statut, ancien_client = objet.statut, objet.client_id
        avant = _etat_commande(pk) if pk else None
        form = forms.CommandeForm(request.POST, instance=objet)
        formset = forms.LigneFormSet(request.POST, instance=objet)
        if form.is_valid() and formset.is_valid():
            nouveau_statut = form.cleaned_data["statut"]
            with transaction.atomic():
                if pk:
                    objet.statut = ancien_statut     # changé ensuite par changer_statut (facture, remboursement, avis)
                cmd = form.save()
                formset.instance = cmd
                formset.save()
                if hasattr(cmd, "facture"):
                    cmd.facture.maj_statut()
                self.prevenir(cmd, avant if cmd.client_id == ancien_client else None)
                if pk and nouveau_statut != ancien_statut:
                    changer_statut(Commande.objects.get(pk=cmd.pk), nouveau_statut)
            messages.success(request, f"Commande {cmd.numero} enregistrée.")
            return redirect(cmd)
        return self.rendu(request, form, formset, objet)

    @staticmethod
    def prevenir(cmd, avant):
        """« avant » est vide pour une nouvelle commande (ou une commande attribuée à un autre client)."""
        from .abonnements import _changements
        apres = _etat_commande(cmd.pk)
        if avant is None:
            _prevenir(cmd, f"Nouvelle commande {cmd.numero}",
                      f"Azirate a enregistré une commande pour vous : {apres['Total']} ({cmd.get_statut_display().lower()}).",
                      "commande", [f"  - {cle} : {valeur}" for cle, valeur in apres.items()])
        elif avant != apres:
            _prevenir(cmd, f"Votre commande {cmd.numero} a été modifiée", f"Nouveau total : {apres['Total']}.", "info",
                      ["Changements", *_changements(avant, apres)])


class CommandeDetail(StaffRequiredMixin, generic.DetailView):
    model = Commande
    template_name = "ventes/commande_detail.html"

    def get_queryset(self):
        return Commande.objects.select_related("client").prefetch_related("lignes__produit__categorie")

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        cmd, facture = self.object, getattr(self.object, "facture", None)
        ctx["etapes"] = [
            ("Confirmée", cmd.statut != Commande.EN_ATTENTE),
            ("Payée", bool(facture and facture.statut == Facture.PAYEE)),
            ("En préparation", cmd.statut in (Commande.EN_PREPARATION, Commande.EN_LIVRAISON, Commande.LIVREE)),
            ("En livraison", cmd.statut in (Commande.EN_LIVRAISON, Commande.LIVREE)),
            ("Livrée", cmd.statut == Commande.LIVREE),
        ]
        a = ctx["partage"] = AchatPartage.de_la_commande(self.object)
        if a:
            lance = a.commande_initiateur_id == self.object.pk
            ctx["autre_client"] = a.partenaire if lance else a.initiateur
            ctx["autre_commande"] = a.commande_partenaire if lance else a.commande_initiateur
        return ctx


MESSAGES_STATUT = {
    Commande.CONFIRMEE: ("validation", "Votre commande {n} est confirmée",
                         "Vous pouvez maintenant passer au paiement de {t}."),
    Commande.EN_PREPARATION: ("info", "Votre commande {n} est en préparation",
                              "Récolte, tri et conditionnement en cours."),
    Commande.EN_LIVRAISON: ("info", "Votre commande {n} est en route", "Elle est en cours de livraison."),
    Commande.LIVREE: ("validation", "Votre commande {n} a été livrée", "Merci pour votre confiance !"),
    Commande.ANNULEE: ("refus", "Votre commande {n} a été annulée", "{motif}"),
    Commande.EN_ATTENTE: ("info", "Votre commande {n} est en attente", "Elle sera traitée rapidement."),
}


def changer_statut(cmd, statut, motif=""):
    """Change le statut, crée la facture à la validation et prévient le client."""
    if statut == cmd.statut:
        return None
    if statut == Commande.ANNULEE:
        # Annulation par Azirate : tout ce qui a été payé est remboursé
        from .client_views import annuler_commande
        montant = annuler_commande(cmd, "admin", 100, motif)
        rembourse = f" Les {montant:,.0f} GNF payés vous seront remboursés.".replace(",", " ") if montant else ""
        Notification.au_client(cmd.client, f"Votre commande {cmd.numero} a été annulée",
                               (motif or "Contactez-nous pour plus d'informations.") + rembourse,
                               reverse("client_commande", args=[cmd.pk]), "refus")
        return None
    cmd.statut = statut
    cmd.save(update_fields=["statut"])
    facture = getattr(cmd, "facture", None)
    if statut in (Commande.CONFIRMEE, Commande.EN_PREPARATION, Commande.EN_LIVRAISON, Commande.LIVREE) and not facture:
        facture = Facture.objects.create(commande=cmd, date_echeance=date.today() + timedelta(days=30))
    type_, titre, msg = MESSAGES_STATUT[statut]
    total = f"{cmd.total:,.0f} GNF".replace(",", " ")
    Notification.au_client(cmd.client, titre.format(n=cmd.numero),
                           msg.format(t=total, motif=motif or "Contactez-nous pour plus d'informations."),
                           reverse("client_commande", args=[cmd.pk]), type_)
    return facture


@staff_required
@require_POST
def commande_statut(request, pk):
    cmd = get_object_or_404(Commande, pk=pk)
    statut = request.POST.get("statut")
    if statut in dict(Commande.STATUTS):
        changer_statut(cmd, statut, request.POST.get("motif", "").strip())
        messages.success(request, f"Statut mis à jour : {cmd.get_statut_display()}."
                         + (" Le client a été notifié." if cmd.client.joignable else ""))
    return redirect(cmd)


@staff_required
@require_POST
def commande_valider(request, pk):
    cmd = get_object_or_404(Commande, pk=pk)
    if cmd.statut != Commande.EN_ATTENTE:
        messages.error(request, "Seule une commande en attente peut être validée.")
        return redirect(cmd)
    changer_statut(cmd, Commande.CONFIRMEE)
    messages.success(request, f"Commande {cmd.numero} validée, facture {cmd.facture.numero} créée."
                     + (" Le client a été notifié et peut payer." if cmd.client.joignable else ""))
    return redirect(cmd)


@staff_required
@require_POST
def commande_refuser(request, pk):
    cmd = get_object_or_404(Commande, pk=pk)
    changer_statut(cmd, Commande.ANNULEE, request.POST.get("motif", "").strip())
    messages.success(request, f"Commande {cmd.numero} refusée." + (" Le client a été notifié." if cmd.client.joignable else ""))
    return redirect(cmd)


@staff_required
@require_POST
def commande_facturer(request, pk):
    cmd = get_object_or_404(Commande, pk=pk)
    if hasattr(cmd, "facture"):
        return redirect(cmd.facture)
    if cmd.statut == Commande.ANNULEE:
        messages.error(request, "Impossible de facturer une commande annulée.")
        return redirect(cmd)
    f = Facture.objects.create(commande=cmd, date_echeance=date.today() + timedelta(days=30))
    _prevenir_facture(f)
    messages.success(request, f"Facture {f.numero} générée.")
    return redirect(f)


@staff_required
@require_POST
def paiement_verifier(request, pk):
    """Confirme ou rejette un paiement déclaré par un client."""
    p = get_object_or_404(Paiement.objects.select_related("facture__commande__client"), pk=pk)
    cmd = p.facture.commande
    if request.POST.get("decision") == "confirmer":
        p.statut = Paiement.CONFIRME
        p.save()
        Notification.au_client(cmd.client, f"Paiement confirmé – {cmd.numero}",
                               f"Nous avons bien reçu {p.montant:,.0f} GNF. Merci !".replace(",", " "),
                               reverse("client_commande", args=[cmd.pk]), "validation")
        messages.success(request, "Paiement confirmé, le client a été notifié.")
    else:
        p.statut = Paiement.REJETE
        p.save()
        Notification.au_client(cmd.client, f"Paiement non reçu – {cmd.numero}",
                               "Nous n'avons pas trouvé votre paiement. Vérifiez la référence et réessayez.",
                               reverse("client_commande", args=[cmd.pk]), "refus")
        messages.success(request, "Paiement rejeté, le client a été notifié.")
    return redirect(p.facture)


# ---- Factures
class FactureMixin:
    model, form_class = Facture, forms.FactureForm
    titre, titre_singulier, icone, url_base = "Factures", "Facture", "bi-receipt", "facture"


class FactureList(FactureMixin, CrudList):
    template_name = "ventes/facture_list.html"
    recherche = ["numero", "commande__numero", "commande__client__nom"]
    filtres = [("statut", "statut", Facture.STATUTS)]

    def get_queryset(self):
        self.queryset = Facture.objects.select_related("commande__client").prefetch_related(
            "commande__lignes", "paiements")
        return super().get_queryset()


class FactureCreate(FactureMixin, CrudCreate):
    def form_valid(self, form):
        reponse = super().form_valid(form)
        _prevenir_facture(self.object)
        return reponse

    def get_success_url(self):
        return self.object.get_absolute_url()


class FactureUpdate(FactureMixin, CrudUpdate):
    def form_valid(self, form):
        reponse = super().form_valid(form)
        if form.changed_data:
            f = self.object
            echeance = f"{f.date_echeance:%d/%m/%Y}" if f.date_echeance else "non précisée"
            _prevenir(f.commande, f"Facture {f.numero} modifiée",
                      f"Commande {f.commande.numero} : {_gnf(f.montant_total)}, échéance {echeance}.", "paiement")
        return reponse

    def get_success_url(self):
        return self.object.get_absolute_url()


class FactureDelete(FactureMixin, CrudDelete):
    def apres_suppression(self):
        _prevenir(self.object.commande, f"Facture {self.object.numero} supprimée",
                  f"La facture de votre commande {self.object.commande.numero} a été supprimée. Contactez-nous si besoin.",
                  "refus")


class FactureDetail(StaffRequiredMixin, generic.DetailView):
    model = Facture
    template_name = "ventes/facture_detail.html"

    def get_queryset(self):
        return Facture.objects.select_related("commande__client").prefetch_related(
            "commande__lignes__produit", "paiements")


# --------------------------------------------------------------------------- stock
class StockView(StaffRequiredMixin, generic.TemplateView):
    template_name = "ventes/stock.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        qs = Produit.avec_stock()
        cat = self.request.GET.get("categorie", "")
        if cat:
            qs = qs.filter(categorie_id=cat)
        produits = list(qs)
        for p in produits:
            p.valeur = max(p.stock_calc, 0) * p.prix_achat
            p.en_alerte = p.stock_calc <= p.seuil_alerte
        alerte = self.request.GET.get("alerte", "")
        if alerte:
            produits = [p for p in produits if p.en_alerte]
        ctx.update(produits=paginer(self.request, produits, 15), nb_produits=len(produits),
                   categories=Categorie.objects.all(), categorie_active=cat, alerte=alerte,
                   valeur_totale=sum((p.valeur for p in produits), Decimal("0")),
                   nb_alertes=sum(1 for p in produits if p.en_alerte))
        return ctx


# --------------------------------------------------------------------------- rapports
class RapportView(StaffRequiredMixin, generic.TemplateView):
    template_name = "ventes/rapports.html"

    def donnees(self):
        today = date.today()
        du = self.request.GET.get("du") or today.replace(month=1, day=1).isoformat()
        au = self.request.GET.get("au") or today.isoformat()
        lignes = lignes_valides().filter(commande__date__gte=du, commande__date__lte=au)
        cout = ExpressionWrapper(F("quantite") * F("produit__prix_achat"),
                                 output_field=DecimalField(max_digits=18, decimal_places=2))
        par_produit = list(lignes.values("produit__nom", "produit__categorie__nom", "produit__unite")
                           .annotate(qte=Sum("quantite"), ca=Sum(MONTANT), cout=Sum(cout),
                                     nb=Count("commande", distinct=True))
                           .order_by("produit__categorie__nom", "-ca"))
        for r in par_produit:
            r["marge"] = r["ca"] - (r["cout"] or 0)
        par_cat = list(lignes.values("produit__categorie__nom", "produit__categorie__couleur")
                       .annotate(ca=Sum(MONTANT), qte=Sum("quantite")).order_by("-ca"))
        par_client = list(lignes.values("commande__client__nom")
                          .annotate(ca=Sum(MONTANT), nb=Count("commande", distinct=True)).order_by("-ca"))
        return du, au, par_produit, par_cat, par_client

    def get(self, request, *args, **kwargs):
        if request.GET.get("export") == "csv":
            du, au, par_produit, _, _ = self.donnees()
            resp = HttpResponse(content_type="text/csv; charset=utf-8")
            resp["Content-Disposition"] = f'attachment; filename="rapport_ventes_{du}_{au}.csv"'
            resp.write("﻿")
            w = csv.writer(resp, delimiter=";")
            w.writerow(["Catégorie", "Produit", "Unité", "Quantité", "Nb commandes", "CA (GNF)", "Marge (GNF)"])
            for r in par_produit:
                w.writerow([r["produit__categorie__nom"], r["produit__nom"], r["produit__unite"],
                            r["qte"], r["nb"], round(r["ca"]), round(r["marge"])])
            return resp
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        du, au, par_produit, par_cat, par_client = self.donnees()
        total = sum((r["ca"] for r in par_cat), Decimal("0"))
        for r in par_cat:
            r["part"] = round(float(r["ca"] / total * 100), 1) if total else 0
        ctx.update(du=du, au=au, par_produit=paginer(self.request, par_produit, 15), par_cat=par_cat,
                   par_client=paginer(self.request, par_client, 10, "pc"), total=total,
                   marge_totale=sum((r["marge"] for r in par_produit), Decimal("0")),
                   chart_data={"labels": [r["produit__categorie__nom"] for r in par_cat],
                               "data": [float(r["ca"]) for r in par_cat],
                               "couleurs": [r["produit__categorie__couleur"] for r in par_cat]})
        return ctx


# ---- Promotions
class PromotionMixin:
    model, form_class = Promotion, forms.PromotionForm
    titre, titre_singulier, icone, url_base = "Promotions", "Promotion", "bi-megaphone", "promotion"


class PromotionList(PromotionMixin, CrudList):
    template_name = "ventes/promotion_list.html"
    recherche = ["nom", "description", "produits__nom"]

    def get_queryset(self):
        now = timezone.now()
        qs = super().get_queryset().annotate(nb_produits=Count("produits", distinct=True)).order_by("-date_debut", "-id")
        statut = self.request.GET.get("statut")
        if statut == Promotion.EN_COURS:
            qs = qs.filter(actif=True, date_debut__lte=now, date_fin__gt=now)
        elif statut == Promotion.A_VENIR:
            qs = qs.filter(actif=True, date_debut__gt=now)
        elif statut == Promotion.TERMINEE:
            qs = qs.filter(actif=True, date_fin__lte=now)
        elif statut == Promotion.DESACTIVEE:
            qs = qs.filter(actif=False)
        return qs.prefetch_related("produits")

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        now = timezone.now()
        tout = Promotion.objects
        promos_utiles = Promotion.objects.filter(actif=True, date_fin__gt=now)   # en cours ou à venir
        candidats = (Produit.objects.filter(Q(promotions__in=promos_utiles) | Q(masque_bandeau=True))
                     .select_related("categorie").distinct().order_by("categorie__nom", "nom"))
        ctx["candidats_bandeau"] = candidats
        ctx["nb_masques"] = Produit.objects.filter(masque_bandeau=True).count()
        ctx.update(statuts=Promotion.STATUTS, statut=self.request.GET.get("statut", ""), stats={
            "en_cours": Promotion.en_cours().count(),
            "a_venir": tout.filter(actif=True, date_debut__gt=now).count(),
            "produits": Produit.objects.filter(promotions__in=Promotion.en_cours()).distinct().count(),
            "total": tout.count(),
        })
        return ctx


class PromotionCreate(PromotionMixin, CrudCreate):
    template_name = "ventes/promotion_form.html"

    def get_initial(self):
        debut = timezone.localtime().replace(minute=0, second=0, microsecond=0)
        return {"date_debut": debut, "date_fin": debut + timedelta(days=7), "remise": 10}


class PromotionUpdate(PromotionMixin, CrudUpdate):
    template_name = "ventes/promotion_form.html"


class PromotionDelete(PromotionMixin, CrudDelete): pass


@staff_required
@require_POST
def promotion_masquer(request):
    """Bouton « Masquer du bandeau » : les produits cochés n'apparaissent plus dans le bandeau du site."""
    candidats = set(int(i) for i in request.POST.getlist("candidats") if i.isdigit())
    masques = set(int(i) for i in request.POST.getlist("masques") if i.isdigit()) & candidats
    Produit.objects.filter(pk__in=candidats - masques).update(masque_bandeau=False)
    Produit.objects.filter(pk__in=masques).update(masque_bandeau=True)
    if masques:
        messages.success(request, f"{len(masques)} produit(s) masqué(s) du bandeau des promotions "
                                  "(la remise reste appliquée).")
    else:
        messages.success(request, "Tous les produits en promotion sont visibles dans le bandeau.")
    return redirect("promotion_list")


@staff_required
@require_POST
def commande_rembourse(request, pk):
    """Marque le remboursement d'une commande annulée comme effectué."""
    cmd = get_object_or_404(Commande, pk=pk, statut=Commande.ANNULEE)
    if cmd.rembourse:
        return redirect(cmd)                       # déjà fait (double clic)
    cmd.rembourse = True
    cmd.save(update_fields=["rembourse"])
    Notification.au_client(cmd.client, f"Remboursement effectué – {cmd.numero}",
                           f"{cmd.montant_a_rembourser:,.0f} GNF vous ont été remboursés.".replace(",", " "),
                           reverse("client_commande", args=[cmd.pk]), "validation")
    messages.success(request, "Remboursement marqué comme effectué. Le client a été notifié.")
    return redirect(cmd)
