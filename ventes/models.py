from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import DecimalField, F, Sum, Value
from django.db.models.functions import Coalesce
from django.urls import reverse
from django.utils import timezone

ZERO = Value(Decimal("0"), output_field=DecimalField(max_digits=18, decimal_places=2))


# Icône choisie automatiquement d'après le nom de la catégorie (mots-clés sans accents).
# L'ordre compte : « légumineuses » doit être testé avant « légumes ».
ICONES_AUTO = [
    (("legumineuse", "oleagineu", "arachide", "haricot", "niebe", "soja", "sesame", "noix de"), "bi-circle-square"),
    (("cereale", "riz", "mais", "ble", "fonio", "mil", "sorgho", "grain"), "bi-flower1"),
    (("legume", "maraich", "salade", "tomate", "oignon"), "bi-flower2"),
    (("fruit", "mangue", "banane", "agrume", "orange", "ananas"), "bi-apple"),
    (("tubercule", "manioc", "igname", "patate", "pomme de terre", "racine"), "bi-egg-fried"),
    (("elevage", "oeuf", "lait", "laitier", "viande", "volaille", "poulet", "betail", "animal"), "bi-egg"),
    (("poisson", "peche", "halieut"), "bi-water"),
    (("miel", "apicul"), "bi-hexagon"),
    (("huile", "transform", "jus", "boisson", "farine", "beurre"), "bi-droplet"),
    (("epice", "condiment", "piment"), "bi-fire"),
    (("semence", "intrant", "engrais", "plant", "pepiniere", "compost", "phyto"), "bi-tree"),
    (("canne", "sucre", "cafe", "cacao", "coton", "tabac", "hevea", "cajou", "rente"), "bi-flower3"),
    (("materiel", "outil", "equipement", "machine"), "bi-tools"),
    (("bio", "naturel"), "bi-leaf"),
]


def _normaliser(txt):
    import unicodedata
    txt = (txt or "").lower().replace("œ", "oe")
    return "".join(c for c in unicodedata.normalize("NFKD", txt) if not unicodedata.combining(c))


def icone_auto(nom, description=""):
    """Cherche d'abord dans le nom, puis dans la description (mots commençant par le mot-clé)."""
    import re
    for texte in (_normaliser(nom), _normaliser(description)):
        for mots, icone in ICONES_AUTO:
            if any(re.search(rf"\b{re.escape(m)}", texte) for m in mots):
                return icone
    return "bi-basket"


# Illustration (emoji) affichée quand un produit n'a pas encore de photo.
# Ordre important : produits transformés et intrants d'abord (« farine de fonio », « semences de riz »).
EMOJIS_PRODUITS = [
    ("semence", "🌱"), ("engrais", "🧪"), ("uree", "🧪"), ("compost", "🪴"), ("gari", "🥣"), ("farine", "🥣"),
    ("huile", "🫗"), ("karite", "🧈"), ("beurre", "🧈"), ("jus", "🧃"),
    ("riz", "🍚"), ("mais", "🌽"), ("fonio", "🌾"), ("mil", "🌾"), ("sorgho", "🌾"), ("ble", "🌾"),
    ("tomate", "🍅"), ("oignon", "🧅"), ("piment", "🌶️"), ("aubergine", "🍆"), ("gombo", "🫛"), ("chou", "🥬"),
    ("carotte", "🥕"), ("salade", "🥗"), ("ail", "🧄"), ("concombre", "🥒"), ("poivron", "🫑"),
    ("mangue", "🥭"), ("ananas", "🍍"), ("banane", "🍌"), ("orange", "🍊"), ("citron", "🍋"), ("avocat", "🥑"),
    ("papaye", "🍈"), ("pasteque", "🍉"), ("noix de coco", "🥥"), ("coco", "🥥"), ("raisin", "🍇"), ("fraise", "🍓"),
    ("manioc", "🍠"), ("patate", "🍠"), ("igname", "🍠"), ("pomme de terre", "🥔"), ("taro", "🥔"),
    ("arachide", "🥜"), ("haricot", "🫘"), ("niebe", "🫘"), ("soja", "🫘"), ("sesame", "🌰"), ("cajou", "🌰"),
    ("oeuf", "🥚"), ("lait", "🥛"), ("poulet", "🐔"), ("volaille", "🐔"), ("viande", "🥩"), ("boeuf", "🐄"),
    ("mouton", "🐑"), ("chevre", "🐐"), ("poisson", "🐟"), ("miel", "🍯"), ("fromage", "🧀"),
    ("cafe", "☕"), ("cacao", "🍫"), ("sucre", "🎋"), ("canne", "🎋"), ("plant", "🌱"),
]
EMOJIS_ICONES = {
    "bi-flower1": "🌾", "bi-flower2": "🥬", "bi-apple": "🍎", "bi-egg-fried": "🍠", "bi-circle-square": "🫘",
    "bi-egg": "🥚", "bi-water": "🐟", "bi-hexagon": "🍯", "bi-droplet": "🫗", "bi-fire": "🌶️",
    "bi-tree": "🌱", "bi-flower3": "🌿", "bi-tools": "🛠️", "bi-leaf": "🍃",
}


class Categorie(models.Model):
    nom = models.CharField("Nom", max_length=100, unique=True)
    description = models.TextField("Description", blank=True)
    icone = models.CharField("Icône (automatique)", max_length=50, default="bi-basket", editable=False)
    couleur = models.CharField("Couleur (graphiques)", max_length=7, default="#2e9e4f")
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["nom"]
        verbose_name = "Catégorie"

    def __str__(self):
        return self.nom

    def save(self, *args, **kwargs):
        self.icone = icone_auto(self.nom, self.description)
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse("categorie_detail", args=[self.pk])


def reduire_image(chemin, taille_max=900):
    """Réduit une photo envoyée (souvent plusieurs Mo depuis un téléphone) pour des pages légères."""
    try:
        from PIL import Image, ImageOps
        with Image.open(chemin) as img:
            img = ImageOps.exif_transpose(img)
            if max(img.size) <= taille_max and img.format in ("JPEG", "WEBP"):
                return
            fmt = img.format if img.format in ("JPEG", "PNG", "WEBP") else "JPEG"
            img.thumbnail((taille_max, taille_max))
            if fmt == "JPEG" and img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
            img.save(chemin, fmt, quality=82, optimize=True)
    except Exception:
        pass  # une image illisible ne doit pas bloquer l'enregistrement du produit


class Produit(models.Model):
    UNITES = [
        ("kg", "Kilogramme"), ("tonne", "Tonne"), ("sac", "Sac"), ("litre", "Litre"),
        ("piece", "Pièce"), ("botte", "Botte"), ("caisse", "Caisse"), ("plateau", "Plateau"),
    ]
    nom = models.CharField("Nom", max_length=150)
    categorie = models.ForeignKey(Categorie, on_delete=models.PROTECT, related_name="produits",
                                  verbose_name="Catégorie")
    description = models.TextField("Description", blank=True)
    image = models.ImageField("Image", upload_to="produits/", blank=True)
    unite = models.CharField("Unité", max_length=20, choices=UNITES, default="kg")
    prix_achat = models.DecimalField("Prix d'achat", max_digits=14, decimal_places=2, default=0)
    prix_vente = models.DecimalField("Prix de vente", max_digits=14, decimal_places=2)
    stock_initial = models.DecimalField("Stock initial", max_digits=14, decimal_places=2, default=0)
    seuil_alerte = models.DecimalField("Seuil d'alerte", max_digits=14, decimal_places=2, default=10)
    quantite_min = models.DecimalField(
        "Quantité minimum à commander", max_digits=14, decimal_places=2, default=1,
        help_text="Un client ne pourra pas commander moins que cette quantité (dans l'unité du produit).")
    actif = models.BooleanField("Actif (visible en boutique)", default=True)
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["categorie__nom", "nom"]

    def __str__(self):
        return self.nom

    def save(self, *args, **kwargs):
        nouvelle = self.image and not getattr(self.image, "_committed", True)
        super().save(*args, **kwargs)
        if nouvelle:
            reduire_image(self.image.path)

    def get_absolute_url(self):
        return reverse("produit_detail", args=[self.pk])

    @property
    def quantite_entree(self):
        return self.approvisionnements.aggregate(t=Coalesce(Sum("quantite"), ZERO))["t"]

    @property
    def quantite_vendue(self):
        return self.lignes.exclude(commande__statut=Commande.ANNULEE).aggregate(
            t=Coalesce(Sum("quantite"), ZERO))["t"]

    @property
    def stock(self):
        """Stock dynamique = stock initial + approvisionnements - ventes (hors commandes annulées)."""
        return self.stock_initial + self.quantite_entree - self.quantite_vendue

    @property
    def emoji(self):
        """Illustration choisie d'après le nom du produit, sinon d'après sa catégorie."""
        import re
        nom = _normaliser(self.nom)
        for mot, emoji in EMOJIS_PRODUITS:
            if re.search(rf"\b{re.escape(mot)}", nom):
                return emoji
        return EMOJIS_ICONES.get(self.categorie.icone, "🧺")

    @property
    def marge(self):
        return self.prix_vente - self.prix_achat

    @classmethod
    def avec_stock(cls):
        """Queryset annoté avec le stock calculé (une seule requête)."""
        entrees = Approvisionnement.objects.filter(produit=models.OuterRef("pk")).values("produit") \
            .annotate(t=Sum("quantite")).values("t")
        sorties = LigneCommande.objects.filter(produit=models.OuterRef("pk")) \
            .exclude(commande__statut=Commande.ANNULEE).values("produit") \
            .annotate(t=Sum("quantite")).values("t")
        dec = DecimalField(max_digits=18, decimal_places=2)
        return cls.objects.select_related("categorie").annotate(
            entrees=Coalesce(models.Subquery(entrees, output_field=dec), ZERO),
            sorties=Coalesce(models.Subquery(sorties, output_field=dec), ZERO),
        ).annotate(stock_calc=F("stock_initial") + F("entrees") - F("sorties"))


class Client(models.Model):
    TYPES = [
        ("particulier", "Particulier"), ("grossiste", "Grossiste"), ("detaillant", "Détaillant"),
        ("restaurant", "Restaurant / Hôtel"), ("entreprise", "Entreprise"),
    ]
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                related_name="client", verbose_name="Compte en ligne")
    nom = models.CharField("Nom complet / Raison sociale", max_length=150)
    type_client = models.CharField("Type", max_length=20, choices=TYPES, default="particulier")
    telephone = models.CharField("Téléphone", max_length=30, blank=True)
    email = models.EmailField("Email", blank=True)
    adresse = models.CharField("Adresse", max_length=255, blank=True)
    ville = models.CharField("Ville", max_length=100, blank=True)
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["nom"]

    def __str__(self):
        return self.nom

    def get_absolute_url(self):
        return reverse("client_detail", args=[self.pk])


class Fournisseur(models.Model):
    nom = models.CharField("Nom / Coopérative", max_length=150)
    contact = models.CharField("Personne de contact", max_length=150, blank=True)
    telephone = models.CharField("Téléphone", max_length=30, blank=True)
    email = models.EmailField("Email", blank=True)
    adresse = models.CharField("Adresse", max_length=255, blank=True)
    ville = models.CharField("Ville / Région", max_length=100, blank=True)
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["nom"]

    def __str__(self):
        return self.nom


class Commande(models.Model):
    EN_ATTENTE, CONFIRMEE, EN_LIVRAISON, LIVREE, ANNULEE = (
        "en_attente", "confirmee", "en_livraison", "livree", "annulee")
    STATUTS = [
        (EN_ATTENTE, "En attente"), (CONFIRMEE, "Confirmée"), (EN_LIVRAISON, "En livraison"),
        (LIVREE, "Livrée"), (ANNULEE, "Annulée"),
    ]
    numero = models.CharField("N° commande", max_length=30, unique=True, blank=True, null=True)
    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="commandes")
    date = models.DateField("Date", default=timezone.localdate)
    statut = models.CharField("Statut", max_length=20, choices=STATUTS, default=EN_ATTENTE)
    adresse_livraison = models.CharField("Adresse de livraison", max_length=255, blank=True)
    notes = models.TextField("Notes", blank=True)
    en_ligne = models.BooleanField("Passée en ligne par le client", default=False)
    date_creation = models.DateTimeField(auto_now_add=True, null=True)

    class Meta:
        ordering = ["-date", "-id"]
        indexes = [models.Index(fields=["statut"]), models.Index(fields=["-date", "-id"])]

    def __str__(self):
        return self.numero or f"Commande #{self.pk}"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if not self.numero:
            self.numero = f"CMD-{self.date:%Y}-{self.pk:05d}"
            super().save(update_fields=["numero"])

    def get_absolute_url(self):
        return reverse("commande_detail", args=[self.pk])

    @property
    def total(self):
        return sum((l.montant for l in self.lignes.all()), Decimal("0"))


class LigneCommande(models.Model):
    commande = models.ForeignKey(Commande, on_delete=models.CASCADE, related_name="lignes")
    produit = models.ForeignKey(Produit, on_delete=models.PROTECT, related_name="lignes")
    quantite = models.DecimalField("Quantité", max_digits=14, decimal_places=2)
    prix_unitaire = models.DecimalField("Prix unitaire", max_digits=14, decimal_places=2)

    @property
    def montant(self):
        return (Decimal(self.quantite or 0) * Decimal(self.prix_unitaire or 0)).quantize(Decimal("0.01"))


class Facture(models.Model):
    IMPAYEE, PARTIELLE, PAYEE = "impayee", "partielle", "payee"
    STATUTS = [(IMPAYEE, "Impayée"), (PARTIELLE, "Partiellement payée"), (PAYEE, "Payée")]
    numero = models.CharField("N° facture", max_length=30, unique=True, blank=True, null=True)
    commande = models.OneToOneField(Commande, on_delete=models.PROTECT, related_name="facture")
    date_emission = models.DateField("Date d'émission", default=timezone.localdate)
    date_echeance = models.DateField("Date d'échéance", null=True, blank=True)
    statut = models.CharField("Statut", max_length=20, choices=STATUTS, default=IMPAYEE)

    class Meta:
        ordering = ["-date_emission", "-id"]
        indexes = [models.Index(fields=["statut"])]

    def __str__(self):
        return self.numero or f"Facture #{self.pk}"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if not self.numero:
            self.numero = f"FAC-{self.date_emission:%Y}-{self.pk:05d}"
            super().save(update_fields=["numero"])

    def get_absolute_url(self):
        return reverse("facture_detail", args=[self.pk])

    @property
    def montant_total(self):
        return self.commande.total

    def _somme_paiements(self, statut):
        # .all() profite du prefetch_related("paiements") : aucune requête en plus dans les listes
        return sum((p.montant for p in self.paiements.all() if p.statut == statut), Decimal("0"))

    @property
    def montant_paye(self):
        return self._somme_paiements(Paiement.CONFIRME)

    @property
    def montant_en_verification(self):
        return self._somme_paiements(Paiement.EN_VERIFICATION)

    @property
    def reste_a_payer(self):
        return self.montant_total - self.montant_paye

    def maj_statut(self):
        if hasattr(self, "_prefetched_objects_cache"):
            self._prefetched_objects_cache.pop("paiements", None)  # repartir des paiements à jour
        paye, total = self.montant_paye, self.montant_total
        statut = self.PAYEE if paye >= total and total > 0 else (self.PARTIELLE if paye > 0 else self.IMPAYEE)
        if statut != self.statut:
            self.statut = statut
            self.save(update_fields=["statut"])


class Paiement(models.Model):
    MODES = [
        ("especes", "Espèces"), ("orange_money", "Orange Money"), ("mtn_momo", "MTN Mobile Money"),
        ("virement", "Virement bancaire"), ("cheque", "Chèque"),
    ]
    EN_VERIFICATION, CONFIRME, REJETE = "en_verification", "confirme", "rejete"
    STATUTS = [(EN_VERIFICATION, "En vérification"), (CONFIRME, "Confirmé"), (REJETE, "Rejeté")]
    facture = models.ForeignKey(Facture, on_delete=models.CASCADE, related_name="paiements")
    date = models.DateField("Date", default=timezone.localdate)
    montant = models.DecimalField("Montant", max_digits=14, decimal_places=2)
    mode = models.CharField("Mode de paiement", max_length=20, choices=MODES, default="especes")
    reference = models.CharField("Référence", max_length=100, blank=True)
    statut = models.CharField("Statut", max_length=20, choices=STATUTS, default=CONFIRME)
    par_client = models.BooleanField("Déclaré par le client", default=False)

    class Meta:
        ordering = ["-date", "-id"]

    def __str__(self):
        return f"{self.facture} – {self.montant}"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        self.facture.maj_statut()

    def delete(self, *args, **kwargs):
        facture = self.facture
        res = super().delete(*args, **kwargs)
        facture.maj_statut()
        return res


class Approvisionnement(models.Model):
    fournisseur = models.ForeignKey(Fournisseur, on_delete=models.PROTECT, related_name="approvisionnements")
    produit = models.ForeignKey(Produit, on_delete=models.PROTECT, related_name="approvisionnements")
    date = models.DateField("Date", default=timezone.localdate)
    quantite = models.DecimalField("Quantité", max_digits=14, decimal_places=2)
    prix_unitaire = models.DecimalField("Prix unitaire d'achat", max_digits=14, decimal_places=2)
    reference = models.CharField("Référence / Bon", max_length=100, blank=True)

    class Meta:
        ordering = ["-date", "-id"]
        verbose_name = "Approvisionnement"

    def __str__(self):
        return f"{self.produit} +{self.quantite}"

    @property
    def montant(self):
        return (self.quantite * self.prix_unitaire).quantize(Decimal("0.01"))


class Notification(models.Model):
    """Message affiché dans la cloche de l'interface (admin ou client)."""
    TYPES = [("commande", "Commande"), ("validation", "Validation"), ("paiement", "Paiement"),
             ("refus", "Refus"), ("info", "Information")]
    destinataire = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications")
    type = models.CharField(max_length=20, choices=TYPES, default="info")
    titre = models.CharField(max_length=150)
    message = models.CharField(max_length=255, blank=True)
    lien = models.CharField(max_length=255, blank=True)
    lue = models.BooleanField(default=False)
    date = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date", "-id"]
        indexes = [models.Index(fields=["destinataire", "lue"]), models.Index(fields=["destinataire", "-date"])]

    def __str__(self):
        return self.titre

    ICONES = {"commande": ("bi-cart-check", "#fef3c7", "#b45309"), "validation": ("bi-check2-circle", "#dcfce7", "#15803d"),
              "paiement": ("bi-wallet2", "#e0f2fe", "#0369a1"), "refus": ("bi-x-circle", "#fee2e2", "#b91c1c"),
              "info": ("bi-info-circle", "#f1f5f9", "#475569")}

    @property
    def style(self):
        return self.ICONES.get(self.type, self.ICONES["info"])

    @classmethod
    def aux_admins(cls, titre, message="", lien="", type="info"):
        from django.contrib.auth import get_user_model
        admins = get_user_model().objects.filter(is_staff=True, is_active=True)
        cls.objects.bulk_create([cls(destinataire=u, titre=titre, message=message, lien=lien, type=type) for u in admins])

    @classmethod
    def au_client(cls, client, titre, message="", lien="", type="info"):
        if client and client.user_id:
            cls.objects.create(destinataire_id=client.user_id, titre=titre, message=message, lien=lien, type=type)
