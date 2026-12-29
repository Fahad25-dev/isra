import re
from datetime import timedelta
from decimal import Decimal
from smtplib import SMTPException
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import Abonnement, Categorie, Client, LigneAbonnement, Produit


class ModifierAbonnementTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user("cliente", password="test-abonnement")
        self.client_az = Client.objects.create(nom="Cliente", user=user)
        cat = Categorie.objects.create(nom="Légumes")
        self.tomate, self.riz = [
            Produit.objects.create(nom=n, categorie=cat, prix_vente=1000, stock_initial=100, quantite_min=2)
            for n in ("Tomate", "Riz")]
        jour = timezone.localdate() + timedelta(days=1)
        self.ab = Abonnement(client=self.client_az, jour_semaine=jour.weekday(), commune="ratoma", adresse="Kipé",
                             prochaine_livraison=jour + timedelta(days=7))   # livraison de demain déjà traitée
        self.ab.save()
        self.ligne = LigneAbonnement.objects.create(abonnement=self.ab, produit=self.tomate, quantite=3)
        self.client.force_login(user)

    def modifier(self, **donnees):
        return self.client.post(reverse("abonnement_modifier", args=[self.ab.pk]), donnees)

    def quantites(self):
        return dict(self.ab.lignes.values_list("produit__nom", "quantite"))

    def test_ajoute_un_produit(self):
        self.modifier(**{f"ajout_{self.riz.pk}": "5"})
        self.assertEqual(self.quantites(), {"Tomate": Decimal(3), "Riz": Decimal(5)})

    def test_refuse_quantite_invalide(self):
        for v in ("1", "-4", "", "abc", "NaN", "1e15"):
            self.modifier(**{f"ajout_{self.riz.pk}": v})
            self.assertEqual(self.quantites(), {"Tomate": Decimal(3)}, v)

    def test_refuse_produit_inactif_ou_deja_present(self):
        Produit.objects.filter(pk=self.riz.pk).update(actif=False)
        self.modifier(**{f"ajout_{self.riz.pk}": "5", f"ajout_{self.tomate.pk}": "9"})
        self.assertEqual(self.quantites(), {"Tomate": Decimal(3)})

    def test_remplacer_le_seul_produit_ne_resilie_pas(self):
        self.modifier(**{f"q_{self.ligne.pk}": "3", f"retirer_{self.ligne.pk}": "on", f"ajout_{self.riz.pk}": "5"})
        self.ab.refresh_from_db()
        self.assertEqual(self.ab.statut, Abonnement.ACTIF)
        self.assertEqual(self.quantites(), {"Riz": Decimal(5)})

    def test_date_conservee_si_rythme_inchange(self):
        date = self.ab.prochaine_livraison
        self.modifier(**{f"ajout_{self.riz.pk}": "5"})
        self.ab.refresh_from_db()
        self.assertEqual(self.ab.prochaine_livraison, date)
        self.assertEqual(self.ab.commandes.count(), 0)

    def test_abonnement_dun_autre_client(self):
        autre = get_user_model().objects.create_user("autre", password="test-abonnement")
        Client.objects.create(nom="Autre", user=autre)
        self.client.force_login(autre)
        self.assertEqual(self.modifier(**{f"ajout_{self.riz.pk}": "5"}).status_code, 404)

    def test_page_propose_les_produits(self):
        r = self.client.get(reverse("mes_abonnements"))
        self.assertContains(r, 'id="modal-produits"')
        self.assertContains(r, f'name="ajout_{self.riz.pk}" value="2.00" min="2.00"')
        self.assertContains(r, f'data-form="form-abo-{self.ab.pk}"')


class MonProfilTests(TestCase):
    MDP = "test-profil-1"

    def setUp(self):
        U = get_user_model()
        self.user = U.objects.create_user("awa@test.gn", email="awa@test.gn", password=self.MDP, first_name="Awa")
        self.fiche = Client.objects.create(nom="Awa", user=self.user, email="awa@test.gn", ville="Conakry")
        U.objects.create_user("pris@test.gn", email="pris@test.gn", password=self.MDP)
        self.client.force_login(self.user)

    def enregistrer(self, **donnees):
        base = {"nom": "Awa Bah", "type_client": "restaurant", "telephone": "+224 600",
                "email": "awa@test.gn", "ville": "Kindia", "adresse": "Centre"}
        r = self.client.post(reverse("mon_profil"), {**base, **donnees})
        self.user.refresh_from_db()
        self.fiche.refresh_from_db()
        return r

    def test_met_a_jour_les_informations(self):
        self.assertRedirects(self.enregistrer(), reverse("mon_profil"))
        c = self.fiche
        self.assertEqual((c.nom, c.type_client, c.telephone, c.ville, c.adresse),
                         ("Awa Bah", "restaurant", "+224 600", "Kindia", "Centre"))
        self.assertEqual(self.user.first_name, "Awa Bah")

    def test_changer_email_demande_le_mot_de_passe(self):
        self.assertEqual(self.enregistrer(email="new@test.gn").status_code, 200)
        self.assertEqual(self.enregistrer(email="new@test.gn", mot_de_passe_actuel="faux").status_code, 200)
        self.assertEqual((self.user.email, self.fiche.nom), ("awa@test.gn", "Awa"))
        self.enregistrer(email="New@test.gn", mot_de_passe_actuel=self.MDP)
        self.assertEqual((self.user.username, self.user.email, self.fiche.email), ("new@test.gn",) * 3)
        self.client.logout()
        self.assertTrue(self.client.login(username="new@test.gn", password=self.MDP))

    def test_refuse_email_deja_pris(self):
        r = self.enregistrer(email="PRIS@test.gn", mot_de_passe_actuel=self.MDP)
        self.assertContains(r, "Un compte existe déjà avec cet email.")
        self.assertEqual(self.user.email, "awa@test.gn")

    def test_identifiant_sans_arobase_conserve(self):
        get_user_model().objects.filter(pk=self.user.pk).update(username="awa")
        self.enregistrer(email="new@test.gn", mot_de_passe_actuel=self.MDP)
        self.assertEqual((self.user.username, self.user.email), ("awa", "new@test.gn"))

    def test_champs_interdits_ignores(self):
        self.enregistrer(is_staff="on", is_superuser="on")
        self.assertFalse(self.user.is_staff or self.user.is_superuser)

    def demander_lien(self):
        r = self.client.post(reverse("mot_de_passe_lien"), follow=True)
        lien = re.search(r"http://testserver(/\S+)", mail.outbox[-1].body).group(1) if mail.outbox else None
        return r, lien

    def choisir(self, lien, mdp="Kindia-2027x"):
        page = self.client.get(lien, follow=True)
        self.assertTrue(page.context["validlink"])
        return self.client.post(page.redirect_chain[-1][0], {"new_password1": mdp, "new_password2": mdp}, follow=True)

    def test_lien_mot_de_passe_client_connecte(self):
        r, lien = self.demander_lien()
        self.assertContains(r, "Un lien a été envoyé à awa@test.gn")
        self.assertEqual(mail.outbox[0].to, ["awa@test.gn"])
        self.assertRedirects(self.choisir(lien), reverse("mon_profil"))       # toujours connecté
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("Kindia-2027x"))
        self.assertContains(self.client.get(lien, follow=True), "plus valable")   # une seule utilisation

    def test_lien_mot_de_passe_autre_appareil(self):
        _r, lien = self.demander_lien()
        self.client = self.client_class()
        r = self.choisir(lien)
        self.assertRedirects(r, reverse("login"))
        self.assertContains(r, "Votre mot de passe a été changé")

    def test_lien_expire_ou_faux(self):
        _r, lien = self.demander_lien()
        with self.settings(PASSWORD_RESET_TIMEOUT=-1):
            self.assertContains(self.client.get(lien, follow=True), "plus valable")
        self.assertContains(self.client.get(lien[:-3] + "xx/", follow=True), "plus valable")

    def test_mot_de_passe_trop_faible_refuse(self):
        _r, lien = self.demander_lien()
        self.assertEqual(self.choisir(lien, "12345678").redirect_chain, [])
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(self.MDP))

    def test_un_seul_envoi_par_minute(self):
        self.demander_lien()
        self.assertContains(self.demander_lien()[0], "Patientez une minute")
        self.assertEqual(len(mail.outbox), 1)

    def test_panne_email_signalee(self):
        with patch("ventes.mot_de_passe.send_mail", side_effect=SMTPException), self.assertLogs("ventes.mot_de_passe"):
            r, _lien = self.demander_lien()
        self.assertContains(r, "pas pu être envoyé")

    def test_lien_demande_connexion_email_et_post(self):
        self.assertEqual(self.client.get(reverse("mot_de_passe_lien")).status_code, 405)
        get_user_model().objects.filter(pk=self.user.pk).update(email="")
        self.demander_lien()
        self.client.logout()
        self.demander_lien()
        self.assertEqual(mail.outbox, [])

    def test_profil_remplace_mon_espace(self):
        r = self.client.get("/mon-compte/", follow=True)
        self.assertRedirects(r, reverse("mon_profil"))
        self.assertContains(r, "Mes informations")
        self.assertNotContains(r, "Mon espace")

    def test_arrivee_sur_le_profil_apres_connexion(self):
        self.client.logout()
        d = {"username": "awa@test.gn", "password": self.MDP}
        self.assertEqual(self.client.post(reverse("connexion_client"), d).json()["redirect"], reverse("mon_profil"))
        self.client.logout()
        r = self.client.post(reverse("login"), d, follow=True)
        self.assertRedirects(r, reverse("mon_profil"))

    def test_compte_sans_fiche_client(self):
        for staff, cible in ((True, "dashboard"), (False, "boutique")):
            u = get_user_model().objects.create_user(f"sans-{staff}", password=self.MDP, is_staff=staff)
            self.client.force_login(u)
            self.assertRedirects(self.client.get(reverse("mon_profil")), reverse(cible))

    def test_connexion_obligatoire(self):
        self.client.logout()
        self.assertEqual(self.client.get(reverse("mon_profil")).status_code, 302)
