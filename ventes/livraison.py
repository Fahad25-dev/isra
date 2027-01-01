"""Livraison (Conakry uniquement) et politique d'annulation des produits frais.

Les paliers reprennent la « Grille des délais d'annulation — produits frais » :
- livraison programmée : gratuite à plus de 12 h du créneau, 15 % retenus entre 12 h et 3 h,
  impossible à moins de 3 h (colis prêt ou confié au livreur) ;
- livraison express (2 à 4 h) : gratuite dans les 15 minutes suivant la commande,
  15 % retenus ensuite jusqu'au départ du livreur ;
- dès que la commande est « En livraison » : annulation impossible.
"""
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.utils import timezone

VILLE = "Conakry"
COMMUNES = [("kaloum", "Kaloum"), ("dixinn", "Dixinn"), ("matam", "Matam"), ("ratoma", "Ratoma"),
            ("matoto", "Matoto")]

# Quartiers proposés pour chaque commune. « Autre quartier » reste toujours possible : la liste peut être complétée ici.
QUARTIERS = {
    "kaloum": ["Almamya", "Boulbinet", "Coronthie", "Kouléwondy", "Manquepas", "Sandervalia", "Sans-Fil", "Témitaye", "Tombo"],
    "dixinn": ["Belle-Vue", "Camayenne", "Cameroun", "Dixinn-Centre", "Dixinn-Gare", "Dixinn-Mosquée", "Dixinn-Port",
               "Hafia", "Kénien", "Landréah", "Minière"],
    "matam": ["Bonfi", "Boussoura", "Carrière", "Coléah", "Domino", "Hermakönon", "Imprimerie", "Lansébounyi", "Madina",
              "Mafanco", "Matam", "Matam-Lido", "Touguiwondy"],
    "ratoma": ["Bambéto", "Bomboli", "Cosa", "Dar-es-Salam", "Demoudoula", "Hamdallaye", "Kaporo", "Kaporo-Rails", "Kipé",
               "Kobaya", "Koloma", "Lambanyi", "Nongo", "Ratoma", "Simambossia", "Simbaya-Gare", "Sonfonia", "Taouyah",
               "Wanindara", "Yattaya"],
    "matoto": ["Béhanzin", "Dabompa", "Dabondy", "Enta", "Gbessia", "Kissosso", "Lansanaya", "Matoto", "Sangoyah",
               "Simbaya", "Tanéné", "Tombolia", "Yimbaya"],
}
SEPARATEUR, REPERE = " · ", "Repère : "


def composer_adresse(quartier, rue="", repere=""):
    """« Kipé · rue KI-12 · Repère : face à la mosquée » ; vide sans quartier."""
    quartier, rue, repere = (" ".join((v or "").replace("·", " ").split()) for v in (quartier, rue, repere))
    if not quartier:
        return ""
    return SEPARATEUR.join(p for p in (quartier[:60], rue[:90], repere and REPERE + repere[:80]) if p)


def decouper_adresse(adresse, commune):
    """Retrouve quartier, rue et repère ; une ancienne adresse écrite librement est reconnue quand c'est possible."""
    parties = [p.strip() for p in (adresse or "").split(SEPARATEUR) if p.strip()]
    repere = parties.pop()[len(REPERE):] if parties and parties[-1].startswith(REPERE) else ""
    if not parties:
        return {"quartier": "", "rue": "", "repere": repere}
    connus = {q.lower(): q for q in QUARTIERS.get(commune, [])}
    if len(parties) == 1 and not repere:                 # un seul texte : « Kipé, rue 12 », « Cité douane »…
        debut, _, suite = parties[0].partition(",")
        if debut.strip().lower() in connus:
            parties = [debut.strip(), suite.strip()]
        elif suite or len(debut) > 60 or any(c.isdigit() for c in debut):
            parties = ["", parties[0]]
    return {"quartier": connus.get(parties[0].lower(), parties[0]), "rue": SEPARATEUR.join(parties[1:]), "repere": repere}


def lire_adresse(post, champ):
    """Adresse envoyée par le formulaire (quartier, rue, repère), sinon le champ libre « champ »."""
    if "quartier" not in post:
        return post.get(champ, "").strip()[:255]
    quartier = post["quartier"] if post["quartier"] != "autre" else post.get("quartier_autre", "")
    return composer_adresse(quartier, post.get("rue"), post.get("repere"))


PROGRAMMEE, EXPRESS = "programmee", "express"
MODES = [(PROGRAMMEE, "Livraison programmée"), (EXPRESS, "Livraison express (2 à 4 h)")]

CRENEAUX = [("matin", "Matin · 8 h – 12 h"), ("apres_midi", "Après-midi · 13 h – 17 h"),
            ("soir", "Soir · 17 h – 20 h")]
HEURE_CRENEAU = {"matin": 8, "apres_midi": 13, "soir": 17}

EXPRESS_DE, EXPRESS_A = 8, 16          # commandes express acceptées de 8 h à 16 h
DELAI_MIN_PROGRAMMEE = timedelta(hours=4)
JOURS_MAX = 14                          # on peut programmer jusqu'à 14 jours à l'avance

# Paliers de la grille
GRATUIT_PROGRAMMEE = timedelta(hours=12)
LIMITE_PROGRAMMEE = timedelta(hours=3)
GRATUIT_EXPRESS = timedelta(minutes=15)
RETENUE = 15                            # % retenus pour frais de préparation

TEXTE_CGV = ("J'accepte les Conditions Générales de Vente et je reconnais qu'en raison du caractère périssable "
             "des produits frais, toute annulation tardive entraîne une retenue pour frais de préparation ou "
             "l'impossibilité de remboursement après expédition.")
TEXTE_CONAKRY = "Je confirme que l'adresse de livraison se trouve à Conakry (seule zone desservie pour le moment)."


def debut_creneau(jour, creneau):
    """Date et heure (avec fuseau) du début d'un créneau de livraison."""
    if not jour or creneau not in HEURE_CRENEAU:
        return None
    return timezone.make_aware(datetime.combine(jour, time(HEURE_CRENEAU[creneau])))


def express_disponible(maintenant=None):
    h = timezone.localtime(maintenant or timezone.now()).hour
    return EXPRESS_DE <= h < EXPRESS_A


def premiere_date_possible(maintenant=None):
    """Premier jour où au moins un créneau respecte le délai minimum."""
    maintenant = maintenant or timezone.now()
    jour = timezone.localtime(maintenant).date()
    for _ in range(3):
        if any(debut_creneau(jour, c) - maintenant >= DELAI_MIN_PROGRAMMEE for c, _l in CRENEAUX):
            return jour
        jour += timedelta(days=1)
    return jour


def verifier_livraison(mode, jour, creneau, commune, adresse, maintenant=None):
    """Retourne la liste des erreurs (vide si la livraison demandée est possible)."""
    maintenant = maintenant or timezone.now()
    erreurs = []
    if commune not in dict(COMMUNES):
        erreurs.append(f"Choisissez votre commune : la livraison est disponible uniquement à {VILLE}.")
    if not (adresse or "").strip():
        erreurs.append("Indiquez l'adresse de livraison (quartier, rue, repère).")
    if mode == EXPRESS:
        if not express_disponible(maintenant):
            erreurs.append(f"La livraison express est possible de {EXPRESS_DE} h à {EXPRESS_A} h : "
                           "choisissez une livraison programmée.")
    elif mode == PROGRAMMEE:
        debut = debut_creneau(jour, creneau)
        if not debut:
            erreurs.append("Choisissez la date et le créneau de livraison.")
        elif debut - maintenant < DELAI_MIN_PROGRAMMEE:
            erreurs.append("Ce créneau est trop proche : choisissez un créneau au moins 4 h à l'avance.")
        elif debut.date() > timezone.localdate(maintenant) + timedelta(days=JOURS_MAX):
            erreurs.append(f"La livraison peut être programmée au plus {JOURS_MAX} jours à l'avance.")
    else:
        erreurs.append("Choisissez le mode de livraison.")
    return erreurs


def conditions_annulation(cmd, maintenant=None):
    """Calcule si la commande peut être annulée par le client, et à quelles conditions.

    Retourne un dict : possible, taux (remboursé, %), retenue (%), palier, message,
    limite_gratuite (datetime ou None), limite (fin de l'annulation possible, datetime ou None).
    """
    from .models import Commande, Paiement   # import tardif (évite l'import circulaire)

    maintenant = maintenant or timezone.now()
    res = {"possible": False, "taux": 0, "retenue": 0, "palier": "", "message": "",
           "limite_gratuite": None, "limite": None}
    if cmd.statut == Commande.ANNULEE:
        res["message"] = "Commande déjà annulée."
        return res
    if cmd.statut in (Commande.EN_LIVRAISON, Commande.LIVREE):
        res["message"] = ("La commande est en cours de livraison ou livrée : annulation impossible "
                          "(sauf produit abîmé ou erreur constatée à la réception).")
        return res

    if not cmd.mode_livraison:
        # Anciennes commandes (avant la grille) : annulation gratuite tant que rien n'est payé
        facture = getattr(cmd, "facture", None) if hasattr(cmd, "facture") else None
        if facture and facture.paiements.exclude(statut=Paiement.REJETE).exists():
            res["message"] = "Un paiement a déjà été envoyé : contactez-nous pour annuler."
            return res
        res.update(possible=True, taux=100, palier="gratuit", message="Annulation gratuite.")
        return res

    if cmd.mode_livraison == EXPRESS:
        base = cmd.date_creation or maintenant
        res["limite_gratuite"] = base + GRATUIT_EXPRESS
        if maintenant <= res["limite_gratuite"] and cmd.statut != Commande.EN_PREPARATION:
            res.update(possible=True, taux=100, palier="gratuit",
                       message="Annulation gratuite : remboursement intégral.")
        else:
            res.update(possible=True, taux=100 - RETENUE, retenue=RETENUE, palier="retenue",
                       message=f"Le tri et l'emballage sont en cours : {RETENUE} % sont retenus pour frais "
                               "de préparation jusqu'au départ du livreur.")
        return res

    debut = debut_creneau(cmd.date_livraison, cmd.creneau)
    if not debut:
        res.update(possible=True, taux=100, palier="gratuit", message="Annulation gratuite.")
        return res
    res["limite_gratuite"] = debut - GRATUIT_PROGRAMMEE
    res["limite"] = debut - LIMITE_PROGRAMMEE
    reste = debut - maintenant
    if reste > GRATUIT_PROGRAMMEE and cmd.statut != Commande.EN_PREPARATION:
        res.update(possible=True, taux=100, palier="gratuit",
                   message="Commande non encore préparée : annulation gratuite, remboursement intégral.")
    elif reste > LIMITE_PROGRAMMEE:
        res.update(possible=True, taux=100 - RETENUE, retenue=RETENUE, palier="retenue",
                   message=f"Récolte, tri et conditionnement en cours : {RETENUE} % sont retenus pour "
                           "frais engagés.")
    else:
        res["message"] = ("Moins de 3 h avant le créneau : le colis est prêt ou confié au livreur, "
                          "l'annulation n'est plus possible.")
    return res


def montant_rembourse(cmd, taux):
    """Remboursement = part remboursable des paiements déjà confirmés."""
    facture = getattr(cmd, "facture", None) if hasattr(cmd, "facture") else None
    paye = facture.montant_paye if facture else Decimal("0")
    return (paye * Decimal(taux) / Decimal(100)).quantize(Decimal("1"))
