"""Historique d'un abonnement, mois par mois : factures, livraisons sautées, pauses et changements."""
from datetime import date

from django.utils import timezone

from .models import Commande, EvenementAbonnement as Ev, Facture, Paiement

# type d'événement : (titre, catégorie du filtre, icône, couleur)
STYLES = {
    Ev.SAUT: ("Livraison sautée", "saut", "bi-skip-forward", "warning"),
    Ev.PAUSE: ("Mis en pause", "pause", "bi-pause-circle", "secondary"),
    Ev.REPRISE: ("Repris", "pause", "bi-play-circle", "success"),
    Ev.MODIFICATION: ("Abonnement modifié", "autre", "bi-pencil", "info"),
    Ev.IMPOSSIBLE: ("Livraison impossible : produits en rupture", "autre", "bi-exclamation-triangle", "danger"),
    Ev.RESILIATION: ("Abonnement résilié", "autre", "bi-x-circle", "danger"),
}
FILTRES = [("", "Tout"), ("payee", "Payées"), ("a_payer", "À payer"), ("saut", "Sautées"), ("pause", "Pauses")]
PRECHARGER = ["evenements", "commandes__lignes", "commandes__facture__paiements"]


def _mois(d):
    return date(d.year, d.month, 1)


def _mois_suivant(m):
    return date(m.year + m.month // 12, m.month % 12 + 1, 1)


def _entree_commande(c):
    e = {"jour": c.date_livraison or c.date, "titre": f"Commande {c.numero}", "cmd": c, "facture": None,
         "icone": "bi-receipt", "detail": ""}
    facture = c.facture if hasattr(c, "facture") else None
    if c.statut == Commande.ANNULEE:
        return {**e, "facture": facture, "categorie": "annulee", "etat": "Annulée", "couleur": "danger"}
    if not facture:
        return {**e, "categorie": "autre", "etat": "Sans facture", "couleur": "secondary"}
    e["facture"] = facture
    if facture.statut == Facture.PAYEE:
        paiements = [p for p in facture.paiements.all() if p.statut == Paiement.CONFIRME]
        if paiements:
            dernier = max(paiements, key=lambda p: p.date)
            e["detail"] = f"payée le {dernier.date:%d/%m/%Y} ({dernier.get_mode_display()})"
        return {**e, "categorie": "payee", "etat": "Payée", "couleur": "success"}
    if facture.montant_en_verification:
        return {**e, "categorie": "a_payer", "etat": "Paiement en vérification", "couleur": "info"}
    return {**e, "categorie": "a_payer", "etat": facture.get_statut_display(), "couleur": "danger", "payer": True}


def _pauses(evenements):
    """Périodes de pause (début, fin) ; la dernière va jusqu'à aujourd'hui si elle est en cours."""
    periodes, debut = [], None
    for ev in evenements:
        jour = timezone.localdate(ev.date)
        if ev.type == Ev.PAUSE and debut is None:
            debut = jour
        elif ev.type in (Ev.REPRISE, Ev.RESILIATION) and debut:
            periodes.append((debut, jour))
            debut = None
    if debut:
        periodes.append((debut, timezone.localdate()))
    return periodes


def historique(ab):
    """Liste des mois, du plus récent au plus ancien. Un saut est classé au mois de la livraison sautée."""
    evenements = sorted(ab.evenements.all(), key=lambda ev: (ev.date, ev.pk))
    entrees = [{"jour": timezone.localdate(ab.date_creation), "titre": "Abonnement créé", "detail": "",
                "categorie": "autre", "icone": "bi-plus-circle", "couleur": "success"}]
    for ev in evenements:
        titre, categorie, icone, couleur = STYLES[ev.type]
        entrees.append({"jour": ev.date_livraison or timezone.localdate(ev.date), "titre": titre, "detail": ev.detail,
                        "categorie": categorie, "icone": icone, "couleur": couleur})
    entrees += [_entree_commande(c) for c in ab.commandes.all()]

    mois = {}
    for e in entrees:
        mois.setdefault(_mois(e["jour"]), []).append(e)
    en_pause = set()
    for debut, fin in _pauses(evenements):
        m = _mois(debut)
        while m <= fin:
            en_pause.add(m)
            mois.setdefault(m, [{"jour": None, "titre": "En pause tout le mois", "detail": "aucune livraison",
                                 "categorie": "pause", "icone": "bi-pause-circle", "couleur": "secondary"}])
            m = _mois_suivant(m)

    resultat = []
    for m in sorted(mois, reverse=True):
        lignes = sorted(mois[m], key=lambda e: e["jour"] or m, reverse=True)
        nb = {k: sum(e["categorie"] == k for e in lignes) for k in ("payee", "a_payer", "saut", "annulee")}
        resume = [(texte.format(n=nb[k], s="s" if nb[k] > 1 else ""), couleur) for k, texte, couleur in (
            ("payee", "{n} payée{s}", "success"), ("a_payer", "{n} à payer", "danger"),
            ("saut", "{n} sautée{s}", "warning"), ("annulee", "{n} annulée{s}", "secondary")) if nb[k]]
        if m in en_pause:
            resume.append(("En pause", "secondary"))
        resultat.append({"mois": m, "lignes": lignes, "resume": resume})
    return resultat
