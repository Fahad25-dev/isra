import json
from decimal import Decimal, InvalidOperation

from django import template

from .. import livraison

register = template.Library()


@register.filter
def money(value, devise="GNF"):
    """1250000 -> '1 250 000 GNF'"""
    try:
        v = Decimal(value or 0)
    except (InvalidOperation, TypeError, ValueError):
        return value
    txt = f"{v:,.0f}".replace(",", " ")
    return f"{txt} {devise}" if devise else txt


@register.filter
def qty(value):
    try:
        v = Decimal(value or 0)
    except (InvalidOperation, TypeError, ValueError):
        return value
    v = v.normalize()
    txt = f"{v:,.2f}".rstrip("0").rstrip(".") if v != v.to_integral() else f"{v:,.0f}"
    return txt.replace(",", " ")


@register.filter
def attr(obj, path):
    """Accès dynamique à un attribut : {{ obj|attr:'categorie.nom' }}"""
    for part in path.split("."):
        if obj is None:
            return ""
        display = getattr(obj, f"get_{part}_display", None)
        obj = display() if callable(display) else getattr(obj, part, "")
        if callable(obj):
            obj = obj()
    return obj


STATUT_COULEURS = {
    "en_attente": "warning", "confirmee": "info", "en_preparation": "warning", "en_livraison": "primary", "livree": "success",
    "annulee": "danger", "impayee": "danger", "partielle": "warning", "payee": "success",
    "ouvert": "warning", "complet": "success", "annule": "danger",
}


@register.filter
def statut_badge(code):
    return STATUT_COULEURS.get(code, "secondary")


@register.simple_tag(takes_context=True)
def url_replace(context, **kwargs):
    q = context["request"].GET.copy()
    for k, v in kwargs.items():
        q[k] = v
    return q.urlencode()


@register.simple_tag(takes_context=True)
def page_url(context, param, numero):
    """Lien vers une page en gardant les autres paramètres (filtres, recherche, autres paginations)."""
    q = context["request"].GET.copy()
    q[param] = numero
    return "?" + q.urlencode()


@register.filter
def get_item(d, cle):
    """{{ dico|get_item:cle }} — lecture d'un dictionnaire dans un gabarit."""
    return d.get(cle) if hasattr(d, "get") else None


ICONES_CHAMPS = {
    "nom": "bi-type", "categorie": "bi-tags", "unite": "bi-rulers", "prix_achat": "bi-cart-dash", "prix_vente": "bi-tag",
    "prix_unitaire": "bi-tag", "montant": "bi-cash-stack", "quantite": "bi-123", "quantite_min": "bi-123",
    "stock_initial": "bi-boxes", "seuil_alerte": "bi-bell", "type_client": "bi-briefcase", "contact": "bi-person",
    "telephone": "bi-telephone", "email": "bi-envelope", "ville": "bi-geo", "adresse": "bi-geo-alt",
    "adresse_livraison": "bi-geo-alt", "client": "bi-person", "commande": "bi-cart3", "facture": "bi-receipt",
    "fournisseur": "bi-truck", "produit": "bi-basket2", "mode": "bi-wallet2", "reference": "bi-hash",
    "statut": "bi-flag", "description": "bi-chat-left-text", "remise": "bi-percent", "mot_de_passe": "bi-lock",
}


@register.filter
def icone_champ(nom):
    """Icône affichée devant un champ de formulaire (les dates ont déjà celle du navigateur)."""
    return ICONES_CHAMPS.get(nom, "")


@register.filter
def unite_champ(nom):
    return "GNF" if nom in ("prix_achat", "prix_vente", "prix_unitaire", "montant") else "%" if nom == "remise" else ""


@register.inclusion_tag("client/_adresse.html")
def champs_adresse(commune, adresse, prefixe="", petit=False):
    """Commune, quartier, rue et repère, remplis à partir de l'adresse enregistrée."""
    d = livraison.decouper_adresse(adresse, commune)
    quartiers = livraison.QUARTIERS.get(commune, [])
    return {"communes": livraison.COMMUNES, "commune": commune, "quartiers": quartiers, **d, "prefixe": prefixe,
            "autre": d["quartier"] if d["quartier"] not in quartiers else "", "petit": petit,
            "quartiers_json": json.dumps(livraison.QUARTIERS)}
