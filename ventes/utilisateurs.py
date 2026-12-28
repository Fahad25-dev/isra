"""Gestion des comptes utilisateurs (réservée aux administrateurs)."""
from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model, update_session_auth_hash
from django.contrib.auth.mixins import AccessMixin
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.views import redirect_to_login
from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.crypto import get_random_string
from django.views.decorators.http import require_POST

from .models import Client, Notification
from .views import paginer

User = get_user_model()

ADMIN, GESTIONNAIRE, CLIENT = "admin", "gestionnaire", "client"
ROLES = [(ADMIN, "Administrateur"), (GESTIONNAIRE, "Gestionnaire"), (CLIENT, "Client")]
ROLE_INFO = {
    ADMIN: ("Administrateur", "bi-shield-lock", "danger", "Accès complet, y compris la gestion des utilisateurs."),
    GESTIONNAIRE: ("Gestionnaire", "bi-person-gear", "primary", "Gère commandes, produits, stock, factures. Pas les comptes."),
    CLIENT: ("Client", "bi-person", "success", "Accès au site client : boutique, commandes, paiements."),
}


def role_de(u):
    return ADMIN if u.is_superuser else GESTIONNAIRE if u.is_staff else CLIENT


def appliquer_role(u, role):
    u.is_superuser = role == ADMIN
    u.is_staff = role in (ADMIN, GESTIONNAIRE)


def nb_admins_actifs(sauf=None):
    qs = User.objects.filter(is_superuser=True, is_active=True)
    return qs.exclude(pk=sauf.pk).count() if sauf else qs.count()


def admin_requis(vue):
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path())
        if not request.user.is_superuser:
            messages.error(request, "La gestion des utilisateurs est réservée aux administrateurs.")
            return redirect("dashboard" if request.user.is_staff else "espace_client")
        return vue(request, *args, **kwargs)
    wrapper.__name__ = vue.__name__
    return wrapper


# --------------------------------------------------------------------------- formulaires
def _styler(form):
    for f in form.fields.values():
        w = f.widget
        if isinstance(w, (forms.CheckboxInput, forms.RadioSelect)):
            w.attrs.setdefault("class", "form-check-input")
        else:
            w.attrs.setdefault("class", "form-select" if isinstance(w, forms.Select) else "form-control")


class UtilisateurForm(forms.Form):
    nom = forms.CharField(label="Nom complet", max_length=150)
    email = forms.EmailField(label="Email (identifiant de connexion)")
    role = forms.ChoiceField(label="Rôle", choices=ROLES, widget=forms.RadioSelect, initial=GESTIONNAIRE)
    telephone = forms.CharField(label="Téléphone", max_length=30, required=False)
    ville = forms.CharField(label="Ville", max_length=100, required=False)
    type_client = forms.ChoiceField(label="Type de client", choices=Client.TYPES, required=False)
    actif = forms.BooleanField(label="Compte actif (peut se connecter)", required=False, initial=True)
    mot_de_passe = forms.CharField(label="Mot de passe", widget=forms.PasswordInput(render_value=True), required=False,
                                   help_text="Au moins 8 caractères. Laissez vide pour en générer un automatiquement.")

    def __init__(self, *args, instance=None, editeur=None, **kwargs):
        self.instance, self.editeur = instance, editeur
        super().__init__(*args, **kwargs)
        if instance:
            del self.fields["mot_de_passe"]   # changé depuis l'action dédiée
        _styler(self)

    def clean_email(self):
        email = self.cleaned_data["email"].lower()
        qs = User.objects.filter(Q(email__iexact=email) | Q(username__iexact=email))
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise forms.ValidationError("Un compte existe déjà avec cet email.")
        return email

    def clean_mot_de_passe(self):
        mdp = self.cleaned_data.get("mot_de_passe")
        if mdp:
            validate_password(mdp)
        return mdp

    def clean(self):
        d = super().clean()
        u = self.instance
        if u and self.editeur and u.pk == self.editeur.pk:
            if d.get("role") != ADMIN:
                self.add_error("role", "Vous ne pouvez pas retirer votre propre rôle d'administrateur.")
            if not d.get("actif"):
                self.add_error("actif", "Vous ne pouvez pas désactiver votre propre compte.")
        if u and u.is_superuser and (d.get("role") != ADMIN or not d.get("actif")) and nb_admins_actifs(sauf=u) == 0:
            self.add_error("role", "Il doit rester au moins un administrateur actif.")
        return d


class MotDePasseForm(forms.Form):
    mot_de_passe = forms.CharField(label="Nouveau mot de passe", widget=forms.PasswordInput, required=False,
                                   help_text="Laissez vide pour en générer un automatiquement.")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _styler(self)

    def clean_mot_de_passe(self):
        mdp = self.cleaned_data.get("mot_de_passe")
        if mdp:
            validate_password(mdp)
        return mdp


def _profil_client(u, d):
    """Crée ou met à jour la fiche client reliée au compte."""
    client = Client.objects.filter(user=u).first() or Client.objects.filter(user__isnull=True, email__iexact=u.email).first()
    if not client:
        client = Client(user=u)
    client.user = u
    client.nom = d["nom"]
    client.email = u.email
    if d.get("telephone"):
        client.telephone = d["telephone"]
    if d.get("ville"):
        client.ville = d["ville"]
    if d.get("type_client"):
        client.type_client = d["type_client"]
    client.save()
    return client


# --------------------------------------------------------------------------- vues
@admin_requis
def utilisateur_list(request):
    qs = User.objects.select_related("client").order_by("-is_superuser", "-is_staff", "first_name", "username")
    q, role, statut = request.GET.get("q", "").strip(), request.GET.get("role", ""), request.GET.get("statut", "")
    if q:
        qs = qs.filter(Q(first_name__icontains=q) | Q(last_name__icontains=q) | Q(email__icontains=q)
                       | Q(username__icontains=q) | Q(client__telephone__icontains=q))
    if role == ADMIN:
        qs = qs.filter(is_superuser=True)
    elif role == GESTIONNAIRE:
        qs = qs.filter(is_staff=True, is_superuser=False)
    elif role == CLIENT:
        qs = qs.filter(is_staff=False)
    if statut in ("actif", "inactif"):
        qs = qs.filter(is_active=statut == "actif")
    stats = User.objects.aggregate(
        total=Count("id"), admins=Count("id", filter=Q(is_superuser=True)),
        gestionnaires=Count("id", filter=Q(is_staff=True, is_superuser=False)),
        clients=Count("id", filter=Q(is_staff=False)), inactifs=Count("id", filter=Q(is_active=False)))
    page = paginer(request, qs, 15)
    for u in page:
        u.role = role_de(u)
        u.role_info = ROLE_INFO[u.role]
    return render(request, "ventes/utilisateur_list.html", {
        "page": page, "q": q, "role": role, "statut": statut, "roles": ROLES, "stats": stats})


def _afficher_mdp(request, u, mdp):
    request.session["mdp_affiche"] = {"id": u.pk, "mdp": mdp}


@admin_requis
def utilisateur_create(request):
    form = UtilisateurForm(request.POST or None, editeur=request.user,
                           initial={"role": request.GET.get("role", GESTIONNAIRE), "actif": True})
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        mdp = d.get("mot_de_passe") or get_random_string(10, "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789")
        with transaction.atomic():
            u = User(username=d["email"], email=d["email"], first_name=d["nom"][:150], is_active=d["actif"])
            appliquer_role(u, d["role"])
            u.set_password(mdp)
            u.save()
            if d["role"] == CLIENT:
                _profil_client(u, d)
        if not d.get("mot_de_passe"):
            _afficher_mdp(request, u, mdp)
        messages.success(request, f"Compte de {u.first_name} créé ({ROLE_INFO[d['role']][0].lower()}).")
        return redirect("utilisateur_update", u.pk)
    return render(request, "ventes/utilisateur_form.html", {"form": form, "role_info": ROLE_INFO})


@admin_requis
def utilisateur_update(request, pk):
    u = get_object_or_404(User.objects.select_related("client"), pk=pk)
    client = getattr(u, "client", None) if hasattr(u, "client") else None
    initial = {"nom": u.get_full_name() or u.first_name or u.username, "email": u.email or u.username,
               "role": role_de(u), "actif": u.is_active,
               "telephone": client.telephone if client else "", "ville": client.ville if client else "",
               "type_client": client.type_client if client else "particulier"}
    form = UtilisateurForm(request.POST or None, instance=u, editeur=request.user, initial=initial)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        with transaction.atomic():
            ancien_login = u.username
            u.email, u.first_name, u.last_name, u.is_active = d["email"], d["nom"][:150], "", d["actif"]
            if ancien_login == (initial["email"] or "").lower() or "@" in ancien_login:
                u.username = d["email"]       # l'identifiant suit l'email (sauf identifiant historique comme « admin »)
            appliquer_role(u, d["role"])
            u.save()
            if d["role"] == CLIENT or client:
                _profil_client(u, d)
        messages.success(request, "Compte mis à jour.")
        return redirect("utilisateur_update", u.pk)
    mdp = request.session.pop("mdp_affiche", None)
    mdp = mdp["mdp"] if mdp and mdp.get("id") == u.pk else None
    nb_cmd = client.commandes.count() if client else 0
    return render(request, "ventes/utilisateur_form.html", {
        "form": form, "objet": u, "client": client, "nb_commandes": nb_cmd, "role_info": ROLE_INFO,
        "role_actuel": ROLE_INFO[role_de(u)], "mdp_genere": mdp, "form_mdp": MotDePasseForm(),
        "moi": u.pk == request.user.pk})


@admin_requis
@require_POST
def utilisateur_mot_de_passe(request, pk):
    u = get_object_or_404(User, pk=pk)
    form = MotDePasseForm(request.POST)
    if not form.is_valid():
        for e in form.errors.get("mot_de_passe", []):
            messages.error(request, e)
        return redirect("utilisateur_update", pk)
    mdp = form.cleaned_data.get("mot_de_passe")
    genere = not mdp
    mdp = mdp or get_random_string(10, "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789")
    u.set_password(mdp)
    u.save(update_fields=["password"])
    if u.pk == request.user.pk:
        update_session_auth_hash(request, u)   # reste connecté après avoir changé son propre mot de passe
    if genere:
        _afficher_mdp(request, u, mdp)
    Notification.objects.create(destinataire=u, type="info", titre="Mot de passe modifié",
                                message="Votre mot de passe a été réinitialisé par un administrateur.")
    messages.success(request, "Mot de passe modifié.")
    return redirect("utilisateur_update", pk)


@admin_requis
@require_POST
def utilisateur_activer(request, pk):
    u = get_object_or_404(User, pk=pk)
    if u.pk == request.user.pk:
        messages.error(request, "Vous ne pouvez pas désactiver votre propre compte.")
    elif u.is_active and u.is_superuser and nb_admins_actifs(sauf=u) == 0:
        messages.error(request, "Il doit rester au moins un administrateur actif.")
    else:
        u.is_active = not u.is_active
        u.save(update_fields=["is_active"])
        messages.success(request, f"Compte de {u.get_full_name() or u.username} {'activé' if u.is_active else 'désactivé'}.")
    return redirect(request.POST.get("suivant") or "utilisateur_list")


@admin_requis
def utilisateur_delete(request, pk):
    u = get_object_or_404(User.objects.select_related("client"), pk=pk)
    client = getattr(u, "client", None) if hasattr(u, "client") else None
    if u.pk == request.user.pk:
        messages.error(request, "Vous ne pouvez pas supprimer votre propre compte.")
        return redirect("utilisateur_list")
    if u.is_superuser and nb_admins_actifs(sauf=u) == 0:
        messages.error(request, "Impossible : c'est le dernier administrateur actif.")
        return redirect("utilisateur_list")
    if request.method == "POST":
        nom = u.get_full_name() or u.username
        u.delete()   # la fiche client et ses commandes sont conservées (lien remis à vide)
        messages.success(request, f"Compte de {nom} supprimé.")
        return redirect("utilisateur_list")
    return render(request, "ventes/utilisateur_delete.html", {
        "objet": u, "client": client, "nb_commandes": client.commandes.count() if client else 0})
