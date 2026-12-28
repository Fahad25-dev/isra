from decimal import Decimal, InvalidOperation

from django import template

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
