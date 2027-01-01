from django import forms
from django.core.validators import MaxLengthValidator
from django.db.models import Q
from django.forms import inlineformset_factory

from .models import (AchatPartage, Approvisionnement, Categorie, Client, Commande, Facture, Fournisseur,
                     LigneCommande, Paiement, Produit, Promotion)


class StyledModelForm(forms.ModelForm):
    """Ajoute les classes Bootstrap à tous les champs."""
    # Parties du formulaire à l'écran : (titre, explication, champs). Un champ oublié va dans la dernière partie.
    sections = [("Informations", "", [])]

    def groupes(self):
        places = {c for _, _, champs in self.sections for c in champs}
        reste = [n for n in self.fields if n not in places]
        return [{"titre": titre, "aide": aide,
                 "champs": [self[c] for c in champs + (reste if i == len(self.sections) - 1 else []) if c in self.fields]}
                for i, (titre, aide, champs) in enumerate(self.sections)]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            w = field.widget
            if isinstance(w, forms.CheckboxInput):
                w.attrs.setdefault("class", "form-check-input")
            elif isinstance(w, (forms.Select, forms.SelectMultiple)):
                w.attrs.setdefault("class", "form-select")
            else:
                w.attrs.setdefault("class", "form-control")
            if isinstance(w, forms.DateInput):
                w.input_type = "date"
                w.format = "%Y-%m-%d"
            if isinstance(w, forms.Textarea):
                w.attrs.setdefault("rows", 3)


class CategorieForm(StyledModelForm):
    sections = [("La catégorie", "Le nom affiché sur le site.", ["nom", "description"]),
                ("Couleur", "Utilisée dans les graphiques.", ["couleur"])]

    class Meta:
        model = Categorie
        fields = ["nom", "description", "couleur"]
        widgets = {"couleur": forms.TextInput(attrs={"type": "color", "class": "form-control form-control-color"})}


class ProduitForm(StyledModelForm):
    sections = [("Le produit", "Ce que le client voit en premier.", ["nom", "categorie", "unite"]),
                ("Prix et commande", "Prix par unité et quantité minimum.", ["prix_achat", "prix_vente", "quantite_min"]),
                ("Stock", "Une alerte s'affiche sous le seuil.", ["stock_initial", "seuil_alerte"]),
                ("Présentation", "Photo, description et visibilité.", ["image", "description", "actif"])]

    class Meta:
        model = Produit
        fields = ["nom", "categorie", "unite", "prix_achat", "prix_vente", "quantite_min", "stock_initial",
                  "seuil_alerte", "image", "description", "actif"]

    def clean_quantite_min(self):
        q = self.cleaned_data["quantite_min"]
        if q is None or q <= 0:
            raise forms.ValidationError("La quantité minimum doit être supérieure à 0.")
        return q


class ClientForm(StyledModelForm):
    sections = [("Le client", "Nom et type de client.", ["nom", "type_client"]),
                ("Contact", "Pour le joindre.", ["telephone", "email"]),
                ("Adresse", "Pour la livraison.", ["ville", "adresse"])]

    class Meta:
        model = Client
        fields = ["nom", "type_client", "telephone", "email", "ville", "adresse"]


class FournisseurForm(StyledModelForm):
    sections = [("Le fournisseur", "Nom et personne à contacter.", ["nom", "contact"]),
                ("Contact", "Pour le joindre.", ["telephone", "email"]),
                ("Adresse", "Où se trouve le fournisseur.", ["ville", "adresse"])]

    class Meta:
        model = Fournisseur
        fields = ["nom", "contact", "telephone", "email", "ville", "adresse"]


class CommandeForm(StyledModelForm):
    class Meta:
        model = Commande
        fields = ["client", "date", "statut", "adresse_livraison", "notes"]
        widgets = {"date": forms.DateInput()}


class LigneCommandeForm(StyledModelForm):
    class Meta:
        model = LigneCommande
        fields = ["produit", "quantite", "prix_unitaire"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["produit"].queryset = Produit.objects.select_related("categorie").filter(actif=True) \
            | Produit.objects.filter(pk=getattr(self.instance, "produit_id", None))
        self.fields["prix_unitaire"].required = False

    def clean(self):
        data = super().clean()
        produit, qte = data.get("produit"), data.get("quantite")
        if produit and not data.get("prix_unitaire"):
            data["prix_unitaire"] = produit.prix_vente
        if produit and qte is not None and not data.get("DELETE") and qte < produit.quantite_min \
                and not self._part_d_un_achat_partage():
            self.add_error("quantite", f"Minimum {produit.quantite_min.normalize():f} {produit.unite} pour ce produit.")
        return data

    def _part_d_un_achat_partage(self):
        """Une ligne issue d'un achat partagé est forcément sous le minimum : elle reste modifiable."""
        return bool(self.instance.pk and "produit" not in self.changed_data
                    and AchatPartage.de_la_commande(self.instance.commande))


LigneFormSet = inlineformset_factory(
    Commande, LigneCommande, form=LigneCommandeForm, extra=0, can_delete=True, min_num=1, validate_min=True,
)


class FactureForm(StyledModelForm):
    sections = [("Commande", "La commande à facturer.", ["commande"]),
                ("Dates", "Émission et échéance.", ["date_emission", "date_echeance"])]

    class Meta:
        model = Facture
        fields = ["commande", "date_emission", "date_echeance"]
        widgets = {"date_emission": forms.DateInput(), "date_echeance": forms.DateInput()}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        qs = Commande.objects.select_related("client").exclude(statut=Commande.ANNULEE)
        if self.instance.pk:
            qs = qs.filter(pk=self.instance.commande_id) | Commande.objects.filter(facture__isnull=True)
        else:
            qs = qs.filter(facture__isnull=True)
        self.fields["commande"].queryset = qs


class PaiementForm(StyledModelForm):
    sections = [("Facture", "La facture payée.", ["facture", "date"]),
                ("Paiement", "Montant reçu et mode.", ["montant", "mode", "reference", "statut"])]

    class Meta:
        model = Paiement
        fields = ["facture", "date", "montant", "mode", "reference", "statut"]
        widgets = {"date": forms.DateInput()}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["facture"].queryset = Facture.objects.select_related("commande__client")


class ApprovisionnementForm(StyledModelForm):
    sections = [("Origine", "Qui livre, quel produit et quand.", ["produit", "fournisseur", "date"]),
                ("Quantité et prix", "Ajoutés au stock.", ["quantite", "prix_unitaire", "reference"])]

    class Meta:
        model = Approvisionnement
        fields = ["fournisseur", "produit", "date", "quantite", "prix_unitaire", "reference"]
        widgets = {"date": forms.DateInput()}


# ----------------------------------------------------------------------------- espace client
class InscriptionForm(forms.Form):
    nom = forms.CharField(label="Nom complet ou raison sociale", max_length=150)
    type_client = forms.ChoiceField(label="Vous êtes", choices=Client.TYPES)
    telephone = forms.CharField(label="Téléphone", max_length=30)
    email = forms.EmailField(label="Email")
    ville = forms.CharField(label="Ville", max_length=100)
    adresse = forms.CharField(label="Adresse de livraison", max_length=255, required=False)
    mot_de_passe = forms.CharField(label="Mot de passe", widget=forms.PasswordInput, min_length=8)
    confirmation = forms.CharField(label="Confirmer le mot de passe", widget=forms.PasswordInput)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for f in self.fields.values():
            f.widget.attrs.setdefault("class", "form-select" if isinstance(f.widget, forms.Select) else "form-control")

    def clean_email(self):
        from django.contrib.auth import get_user_model
        email = self.cleaned_data["email"].lower()
        U = get_user_model()
        if U.objects.filter(email__iexact=email).exists() or U.objects.filter(username__iexact=email).exists():
            raise forms.ValidationError("Un compte existe déjà avec cet email.")
        return email

    def clean(self):
        data = super().clean()
        if data.get("mot_de_passe") and data.get("mot_de_passe") != data.get("confirmation"):
            self.add_error("confirmation", "Les deux mots de passe ne correspondent pas.")
        if data.get("mot_de_passe"):
            from django.contrib.auth.password_validation import validate_password
            try:
                validate_password(data["mot_de_passe"])
            except forms.ValidationError as e:
                self.add_error("mot_de_passe", e)
        return data


class ProfilForm(InscriptionForm):
    """Page « Profil » : les informations de l'inscription, sans le mot de passe (formulaire à part)."""
    mot_de_passe = None
    confirmation = None
    mot_de_passe_actuel = forms.CharField(
        label="Mot de passe actuel", required=False, strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
        help_text="Demandé seulement si vous changez votre email, car il sert à vous connecter.")

    def __init__(self, *args, user, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)
        self.fields["email"].max_length = 150      # l'email sert d'identifiant (150 caractères au plus)
        self.fields["email"].validators.append(MaxLengthValidator(150))

    def clean_email(self):
        from django.contrib.auth import get_user_model
        email = self.cleaned_data["email"].lower()
        if get_user_model().objects.filter(Q(email__iexact=email) | Q(username__iexact=email)) \
                .exclude(pk=self.user.pk).exists():
            raise forms.ValidationError("Un compte existe déjà avec cet email.")
        return email

    def clean(self):
        data = super().clean()
        email = data.get("email")
        if email and email != self.user.email.lower() and not self.user.check_password(data.get("mot_de_passe_actuel")):
            self.add_error("mot_de_passe_actuel", "Saisissez votre mot de passe actuel pour changer l'email.")
        return data


class PaiementClientForm(forms.Form):
    MODES = [("orange_money", "Orange Money"), ("mtn_momo", "MTN Mobile Money"),
             ("virement", "Virement bancaire"), ("especes", "Espèces à la livraison")]
    mode = forms.ChoiceField(label="Mode de paiement", choices=MODES, widget=forms.RadioSelect)
    reference = forms.CharField(label="Référence de la transaction", max_length=100, required=False,
                                help_text="Le code reçu par SMS après votre transfert Mobile Money ou virement.")

    def clean(self):
        data = super().clean()
        if data.get("mode") in ("orange_money", "mtn_momo", "virement") and not data.get("reference"):
            self.add_error("reference", "Indiquez la référence de votre transaction.")
        return data


class DateHeureInput(forms.DateTimeInput):
    input_type = "datetime-local"

    def __init__(self, **kwargs):
        super().__init__(format="%Y-%m-%dT%H:%M", **kwargs)


class PromotionForm(StyledModelForm):
    class Meta:
        model = Promotion
        fields = ["nom", "description", "remise", "date_debut", "date_fin", "produits", "actif"]
        widgets = {"date_debut": DateHeureInput(), "date_fin": DateHeureInput(),
                   "produits": forms.CheckboxSelectMultiple()}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["produits"].queryset = Produit.objects.filter(actif=True).select_related("categorie") \
            .order_by("categorie__nom", "nom")
        self.fields["produits"].widget.attrs.pop("class", None)
        self.fields["remise"].widget.attrs.update(min=1, max=90, step="0.5")
        self.fields["nom"].widget.attrs["placeholder"] = "Ex. : Fête des récoltes"
        self.fields["description"].widget.attrs["placeholder"] = "Ex. : -20 % sur les céréales toute la semaine"

    def clean_remise(self):
        r = self.cleaned_data["remise"]
        if r is not None and not (0 < r <= 90):
            raise forms.ValidationError("La remise doit être comprise entre 1 et 90 %.")
        return r

    def clean(self):
        data = super().clean()
        debut, fin = data.get("date_debut"), data.get("date_fin")
        if debut and fin and fin <= debut:
            self.add_error("date_fin", "La fin doit être après le début.")
        return data
