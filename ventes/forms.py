from django import forms
from django.forms import inlineformset_factory

from .models import (Approvisionnement, Categorie, Client, Commande, Facture, Fournisseur,
                     LigneCommande, Paiement, Produit, Promotion)


class StyledModelForm(forms.ModelForm):
    """Ajoute les classes Bootstrap à tous les champs."""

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
    class Meta:
        model = Categorie
        fields = ["nom", "description", "couleur"]
        widgets = {"couleur": forms.TextInput(attrs={"type": "color", "class": "form-control form-control-color"})}


class ProduitForm(StyledModelForm):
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
    class Meta:
        model = Client
        fields = ["nom", "type_client", "telephone", "email", "ville", "adresse"]


class FournisseurForm(StyledModelForm):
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
        if produit and qte is not None and not data.get("DELETE") and qte < produit.quantite_min:
            self.add_error("quantite", f"Minimum {produit.quantite_min.normalize():f} {produit.unite} pour ce produit.")
        return data


LigneFormSet = inlineformset_factory(
    Commande, LigneCommande, form=LigneCommandeForm, extra=0, can_delete=True, min_num=1, validate_min=True,
)


class FactureForm(StyledModelForm):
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
    class Meta:
        model = Paiement
        fields = ["facture", "date", "montant", "mode", "reference", "statut"]
        widgets = {"date": forms.DateInput()}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["facture"].queryset = Facture.objects.select_related("commande__client")


class ApprovisionnementForm(StyledModelForm):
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
