from django import forms
from django.forms import inlineformset_factory

from .models import (Approvisionnement, Categorie, Client, Commande, Facture, Fournisseur,
                     LigneCommande, Paiement, Produit)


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
        fields = ["nom", "categorie", "unite", "prix_achat", "prix_vente", "stock_initial",
                  "seuil_alerte", "image", "description", "actif"]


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
        if data.get("produit") and not data.get("prix_unitaire"):
            data["prix_unitaire"] = data["produit"].prix_vente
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
        fields = ["facture", "date", "montant", "mode", "reference"]
        widgets = {"date": forms.DateInput()}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["facture"].queryset = Facture.objects.select_related("commande__client")


class ApprovisionnementForm(StyledModelForm):
    class Meta:
        model = Approvisionnement
        fields = ["fournisseur", "produit", "date", "quantite", "prix_unitaire", "reference"]
        widgets = {"date": forms.DateInput()}
