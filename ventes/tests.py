import re
from datetime import date, datetime, timedelta
from importlib import import_module
from decimal import Decimal
from smtplib import SMTPException
from unittest.mock import patch

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core import mail
from django.db import connection
from django.test import SimpleTestCase, TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from . import livraison
from .abonnements import generer_commandes_abonnements
from .historique import historique
from .models import (Abonnement, AchatPartage, Categorie, Client, Commande, EvenementAbonnement as Ev, Facture, LigneAbonnement,
                     LigneCommande, Notification, Paiement, Produit, Promotion)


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
        self.assertRedirects(r, reverse("boutique") + "?compte=connexion")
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

    def test_compte_sans_fiche_client(self):
        for staff, cible in ((True, "dashboard"), (False, "boutique")):
            u = get_user_model().objects.create_user(f"sans-{staff}", password=self.MDP, is_staff=staff)
            self.client.force_login(u)
            self.assertRedirects(self.client.get(reverse("mon_profil")), reverse(cible))

    def test_connexion_obligatoire(self):
        self.client.logout()
        self.assertEqual(self.client.get(reverse("mon_profil")).status_code, 302)


class ConnexionTests(TestCase):
    MDP = "test-connexion-1"

    def setUp(self):
        U = get_user_model()
        self.user = U.objects.create_user("awa@test.gn", email="awa@test.gn", password=self.MDP)
        Client.objects.create(nom="Awa", user=self.user)
        U.objects.create_user("chef", password=self.MDP, is_staff=True)

    def connecter(self, ident="awa@test.gn", **donnees):
        self.client.logout()
        return self.client.post(reverse("login"), {"username": ident, "password": self.MDP, **donnees})

    def test_page_ouvre_la_fenetre(self):
        r = self.client.get(reverse("login"), {"next": "/commandes/"})
        self.assertRedirects(r, "/boutique/?compte=connexion&next=%2Fcommandes%2F")
        self.assertContains(self.client.get(r.url), 'id="modal-compte"')
        self.assertRedirects(self.client.get(reverse("login"), {"next": "https://mal.example/"}),
                             "/boutique/?compte=connexion")

    def test_destination(self):
        for ident, donnees, cible in (
                ("awa@test.gn", {}, reverse("mon_profil")),
                ("awa@test.gn", {"page": "/boutique/?q=riz"}, "/boutique/?q=riz"),
                ("awa@test.gn", {"next": "https://mal.example/", "page": "//mal.example"}, reverse("mon_profil")),
                ("chef", {"page": "/boutique/"}, reverse("dashboard")),
                ("chef", {"next": "/commandes/", "page": "/boutique/"}, "/commandes/")):
            self.assertEqual(self.connecter(ident, **donnees).json(), {"ok": True, "redirect": cible})

    def test_mauvais_mot_de_passe(self):
        r = self.connecter(password="faux")
        self.assertEqual((r.status_code, r.json()["ok"]), (400, False))

    def test_message_et_deja_connecte(self):
        self.connecter()
        self.assertContains(self.client.get(reverse("boutique")), "Bonjour Awa, vous êtes connecté(e).")
        self.assertRedirects(self.client.get(reverse("login")), reverse("mon_profil"))


class EmailsAdminTests(TestCase):
    def setUp(self):
        U = get_user_model()
        self.chef = U.objects.create_user("chef", email="chef@test.gn", password="x", is_staff=True)
        U.objects.create_user("ancien", email="ancien@test.gn", password="x", is_staff=True, is_active=False)
        user = U.objects.create_user("awa", password="x")
        self.awa = Client.objects.create(nom="Awa", user=user, email="awa@test.gn", telephone="+224 600")
        cat = Categorie.objects.create(nom="Légumes")
        self.riz, self.mil = [Produit.objects.create(nom=n, categorie=cat, prix_vente=1000, stock_initial=100,
                                                     quantite_min=1) for n in ("Riz", "Mil")]
        self.jour = timezone.localdate() + timedelta(days=5)
        self.ab = Abonnement.objects.create(client=self.awa, jour_semaine=self.jour.weekday(), commune="ratoma",
                                            adresse="Kipé", prochaine_livraison=self.jour)
        self.ligne = LigneAbonnement.objects.create(abonnement=self.ab, produit=self.riz, quantite=3)
        self.client.force_login(user)

    def emails(self, nom, args=(), **donnees):
        """Envoie le formulaire et retourne les emails partis."""
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse(nom, args=args), donnees)
        return [m for m in mail.outbox if m.to != ["awa@test.gn"]]

    def action(self, action):
        return self.emails("abonnement_action", [self.ab.pk, action])

    def panier(self):
        s = self.client.session
        s["panier"] = {str(self.riz.pk): "4"}
        s.save()

    LIVRAISON = {"commune": "ratoma", "adresse_livraison": "Kipé", "creneau": "matin", "mode_livraison": "programmee",
                 "confirme_conakry": "on", "accepte_cgv": "on"}

    def test_actions_sur_abonnement(self):
        for action, titre in (("sauter", "Livraison d'abonnement sautée"), ("pause", "Abonnement mis en pause"),
                              ("reprendre", "Abonnement repris"), ("resilier", "Abonnement résilié")):
            [m] = self.action(action)
            self.assertEqual((m.subject, m.to, m.reply_to), (f"[Azirate] {titre}", ["chef@test.gn"], ["awa@test.gn"]))
            self.assertIn("Awa", m.body)
            self.assertTrue(Notification.objects.filter(destinataire=self.chef, titre=titre).exists())

    def test_modification(self):
        self.assertEqual(self.emails("abonnement_modifier", [self.ab.pk], adresse="Kipé"), [])      # rien n'a changé
        [m] = self.emails("abonnement_modifier", [self.ab.pk], **{"adresse": "Nongo", f"q_{self.ligne.pk}": "5",
                                                                  f"ajout_{self.mil.pk}": "2"})
        self.assertEqual(m.subject, "[Azirate] Abonnement modifié")
        for texte in ("Adresse : Kipé → Nongo", "Riz : 3 kg → 5 kg", "Mil : ajouté → 2 kg"):
            self.assertIn(texte, m.body)

    def test_retirer_tout_resilie(self):
        [m] = self.emails("abonnement_modifier", [self.ab.pk], **{f"q_{self.ligne.pk}": "0"})
        self.assertEqual(m.subject, "[Azirate] Abonnement résilié")

    def test_commande_paiement_annulation(self):
        self.panier()
        jour = (timezone.localdate() + timedelta(days=3)).isoformat()
        [m] = self.emails("commander", date_livraison=jour, **self.LIVRAISON)
        cmd = Commande.objects.get()
        self.assertEqual(m.subject, f"[Azirate] Nouvelle commande {cmd.numero}")
        self.assertIn("Riz : 4 kg", m.body)
        self.assertIn(reverse("commande_detail", args=[cmd.pk]), m.body)
        [m] = self.emails("client_payer", [cmd.pk], mode="orange_money", reference="OM1")
        self.assertIn("Paiement reçu", m.subject)
        [m] = self.emails("client_annuler", [cmd.pk], motif="x" * 400, accepte_retenue="on")
        self.assertIn("annulée par le client", m.subject)

    def test_nouvel_abonnement(self):
        self.panier()
        envois = self.emails("abonnement_creer", frequence="mensuel", jour_mois=str((self.jour + timedelta(days=5)).day % 28 + 1),
                             **self.LIVRAISON)
        self.assertEqual(envois[0].subject, "[Azirate] Nouvel abonnement")

    def test_commande_generee_ou_impossible(self):
        for stock, sujet in ((100, "Commande d'abonnement CMD"), (0, "Livraison d'abonnement impossible")):
            mail.outbox.clear()
            Produit.objects.update(stock_initial=stock)
            self.ab.refresh_from_db()
            with self.captureOnCommitCallbacks(execute=True):
                generer_commandes_abonnements(self.ab.prochaine_livraison - timedelta(days=2))
            self.assertTrue(any(sujet in m.subject for m in mail.outbox if m.to != ["awa@test.gn"]))

    def test_panne_ne_bloque_pas_le_client(self):
        with patch("django.core.mail.EmailMessage.send", side_effect=OSError), self.assertLogs("ventes.courriels"):
            self.action("pause")
        self.ab.refresh_from_db()
        self.assertEqual(self.ab.statut, Abonnement.PAUSE)

    def test_sans_email_admin_utilise_l_adresse_du_site(self):
        get_user_model().objects.filter(is_staff=True).update(email="")
        with self.settings(EMAIL_HOST_USER="site@test.gn"):
            self.assertEqual(self.action("pause")[0].to, ["site@test.gn"])


class HistoriqueAbonnementTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user("awa", password="x")
        self.awa = Client.objects.create(nom="Awa", user=user)
        self.riz = Produit.objects.create(nom="Riz", categorie=Categorie.objects.create(nom="Céréales"),
                                          prix_vente=1000, stock_initial=100)
        self.ab = self.abonnement(self.awa)
        self.client.force_login(user)

    def abonnement(self, client):
        ab = Abonnement.objects.create(client=client, frequence="mensuel", jour_mois=10, commune="ratoma", adresse="Kipé",
                                       prochaine_livraison=timezone.localdate() + timedelta(days=9))
        LigneAbonnement.objects.create(abonnement=ab, produit=self.riz, quantite=2)
        Abonnement.objects.filter(pk=ab.pk).update(date_creation=self.a(2026, 1, 5))
        ab.refresh_from_db()
        return ab

    def a(self, *jour):
        return timezone.make_aware(datetime(*jour, 12))

    def commande(self, jour, paye=False, statut=Commande.CONFIRMEE):
        c = Commande.objects.create(client=self.awa, abonnement=self.ab, statut=statut, date_livraison=jour)
        LigneCommande.objects.create(commande=c, produit=self.riz, quantite=2, prix_unitaire=1000)
        f = Facture.objects.create(commande=c)
        if paye:
            Paiement.objects.create(facture=f, montant=2000, mode="orange_money", statut=Paiement.CONFIRME)
        return c

    def mois(self):
        return {m["mois"]: (m["resume"], [l["titre"] for l in m["lignes"]]) for m in historique(self.ab)}

    def test_classement_par_mois(self):
        self.commande(date(2026, 1, 10), paye=True)
        c = self.commande(date(2026, 2, 10))
        self.ab.evenements.create(type=Ev.SAUT, date=self.a(2026, 2, 20), date_livraison=date(2026, 3, 10))
        self.ab.evenements.create(type=Ev.PAUSE, date=self.a(2026, 4, 2))
        self.ab.evenements.create(type=Ev.REPRISE, date=self.a(2026, 6, 3))
        m = self.mois()
        self.assertEqual(list(m), [date(2026, n, 1) for n in (6, 5, 4, 3, 2, 1)])
        self.assertEqual(m[date(2026, 1, 1)][0], [("1 payée", "success")])
        self.assertEqual(m[date(2026, 2, 1)], ([("1 à payer", "danger")], [f"Commande {c.numero}"]))
        self.assertEqual(m[date(2026, 3, 1)], ([("1 sautée", "warning")], ["Livraison sautée"]))     # mois de la livraison
        self.assertEqual(m[date(2026, 5, 1)], ([("En pause", "secondary")], ["En pause tout le mois"]))
        self.assertEqual(m[date(2026, 6, 1)][1], ["Repris"])

    def test_pause_en_cours_et_fin_d_annee(self):
        self.ab.evenements.create(type=Ev.PAUSE, date=self.a(2026, 11, 2))
        with patch("ventes.historique.timezone.localdate", side_effect=lambda d=None: d.date() if d else date(2027, 2, 1)):
            m = self.mois()
        self.assertEqual(list(m)[:4], [date(2027, 2, 1), date(2027, 1, 1), date(2026, 12, 1), date(2026, 11, 1)])

    def test_actions_enregistrees_une_seule_fois(self):
        for action in ("sauter", "pause", "pause", "sauter", "reprendre", "reprendre", "resilier", "resilier"):
            self.client.post(reverse("abonnement_action", args=[self.ab.pk, action]))
        self.assertEqual(list(self.ab.evenements.values_list("type", flat=True)),
                         [Ev.SAUT, Ev.PAUSE, Ev.REPRISE, Ev.RESILIATION])

    def test_modification_enregistree(self):
        self.client.post(reverse("abonnement_modifier", args=[self.ab.pk]), {"adresse": "Nongo"})
        self.assertEqual(self.ab.evenements.get().detail, "Adresse : Kipé → Nongo")

    def test_page_factures_et_abonnement_resilie(self):
        c = self.commande(date(2026, 2, 10))
        self.commande(date(2026, 3, 10), paye=True)
        autre = self.abonnement(Client.objects.create(nom="Autre"))
        for statut in (Abonnement.ACTIF, Abonnement.RESILIE):
            Abonnement.objects.filter(pk=self.ab.pk).update(statut=statut)
            r = self.client.get(reverse("mes_abonnements"))
            for texte in ("Février 2026", "Mars 2026", c.facture.numero, reverse("client_payer", args=[c.pk]), "payée le"):
                self.assertContains(r, texte)
            self.assertNotContains(r, f"histo-{autre.pk}")

    def test_nombre_de_requetes_constant(self):
        url = reverse("mes_abonnements")
        self.client.get(url)
        self.commande(date(2026, 1, 10), paye=True)
        with CaptureQueriesContext(connection) as une:
            self.client.get(url)
        for n in range(2, 7):
            self.commande(date(2026, n, 10), paye=True)
        with self.assertNumQueries(len(une)):
            self.client.get(url)

    def test_reprise_des_anciennes_notifications(self):
        U = get_user_model()
        for n in "ab":
            U.objects.create_user(n, password="x", is_staff=True)
        texte = f"Awa · abonnement #{self.ab.pk} (x) · "
        Notification.aux_admins("Livraison d'abonnement sautée", texte + "livraison du 10/03/2026 sautée, la suivante est le 10/04/2026")
        Notification.aux_admins("Abonnement mis en pause", texte + "aucune")
        Notification.aux_admins("Abonnement mis en pause", "Awa · abonnement #999999 (x) · supprimé")
        import_module("ventes.migrations.0009_reprise_historique").reprendre(apps, None)
        self.assertEqual(list(self.ab.evenements.values_list("type", "date_livraison")),
                         [(Ev.SAUT, date(2026, 3, 10)), (Ev.PAUSE, None)])


class EmailsClientTests(TestCase):
    def setUp(self):
        U = get_user_model()
        self.user = U.objects.create_user("awa", password="x")
        self.awa = Client.objects.create(nom="Awa", user=self.user, email="awa@test.gn")
        cat = Categorie.objects.create(nom="Céréales")
        self.riz, self.mil = [Produit.objects.create(nom=n, categorie=cat, prix_vente=1000, stock_initial=100)
                              for n in ("Riz", "Mil")]
        self.client.force_login(U.objects.create_user("chef", password="x", is_staff=True))
        self.cmd = Commande.objects.create(client=self.awa, statut=Commande.CONFIRMEE, adresse_livraison="Kipé")
        self.ligne = LigneCommande.objects.create(commande=self.cmd, produit=self.riz, quantite=2, prix_unitaire=1000)

    def emails(self, nom, *args, **donnees):
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse(nom, args=args), donnees)
        self.assertTrue(all(m.to == ["awa@test.gn"] for m in mail.outbox))
        return [m.subject.removeprefix("[Azirate] ") for m in mail.outbox]

    def formulaire(self, ligne=None, quantite="2", **donnees):
        return {"client": self.awa.pk, "date": self.cmd.date.isoformat(), "statut": Commande.CONFIRMEE,
                "adresse_livraison": "Kipé", "notes": "", "lignes-TOTAL_FORMS": "1",
                "lignes-INITIAL_FORMS": "1" if ligne else "0", "lignes-MIN_NUM_FORMS": "1", "lignes-MAX_NUM_FORMS": "1000",
                "lignes-0-id": ligne.pk if ligne else "", "lignes-0-produit": self.riz.pk, "lignes-0-quantite": quantite,
                "lignes-0-prix_unitaire": "1000", **donnees}

    def test_modifier_une_commande_garde_le_client_choisi(self):
        page = self.client.get(reverse("commande_update", args=[self.cmd.pk]))
        self.assertEqual(page.context["form"]["client"].value(), self.cmd.client_id)
        page = self.client.get(reverse("commande_create"), {"client": self.cmd.client_id})
        self.assertEqual(str(page.context["form"]["client"].value()), str(self.cmd.client_id))

    def test_changements_de_statut(self):
        n = self.cmd.numero
        for statut, titre in (("en_preparation", f"Votre commande {n} est en préparation"),
                              ("en_livraison", f"Votre commande {n} est en route"), ("livree", f"Votre commande {n} a été livrée"),
                              ("livree", None), ("annulee", f"Votre commande {n} a été annulée")):
            self.assertEqual(self.emails("commande_statut", self.cmd.pk, statut=statut), [titre] if titre else [])
        self.assertEqual(self.emails("commande_rembourse", self.cmd.pk), [f"Remboursement effectué – {n}"])
        self.assertEqual(self.emails("commande_rembourse", self.cmd.pk), [])
        self.assertEqual(self.user.notifications.count(), 5)

    def test_creation_et_modification(self):
        [titre] = self.emails("commande_create", **self.formulaire())
        self.assertRegex(titre, r"^Nouvelle commande CMD-")
        self.assertEqual(self.emails("commande_update", self.cmd.pk, **self.formulaire(self.ligne)), [])     # rien n'a changé
        self.assertEqual(self.emails("commande_update", self.cmd.pk, **self.formulaire(self.ligne, "5", adresse_livraison="Nongo")),
                         [f"Votre commande {self.cmd.numero} a été modifiée"])
        for texte in ("Bonjour Awa,", "Riz : 2 kg à 1 000 GNF → 5 kg à 1 000 GNF", "Adresse de livraison : Kipé → Nongo",
                      "Total : 2 000 GNF → 5 000 GNF", reverse("client_commande", args=[self.cmd.pk])):
            self.assertIn(texte, mail.outbox[0].body)

    def test_statut_change_dans_le_formulaire(self):
        """Même effet que le bouton de statut : facture créée, puis remboursement prévu à l'annulation."""
        self.assertEqual(self.emails("commande_update", self.cmd.pk, **self.formulaire(self.ligne, statut="en_preparation")),
                         [f"Votre commande {self.cmd.numero} est en préparation"])
        facture = Facture.objects.get(commande=self.cmd)
        Paiement.objects.create(facture=facture, montant=2000)
        self.assertEqual(self.emails("commande_update", self.cmd.pk, **self.formulaire(self.ligne, statut="annulee")),
                         [f"Votre commande {self.cmd.numero} a été annulée"])
        self.cmd.refresh_from_db()
        self.assertEqual((self.cmd.statut, self.cmd.montant_a_rembourser), ("annulee", 2000))

    def test_facture_et_paiements(self):
        [titre] = self.emails("commande_facturer", self.cmd.pk)
        f = Facture.objects.get()
        self.assertEqual(titre, f"Facture {f.numero} disponible")
        n, base = self.cmd.numero, {"facture": f.pk, "date": "2026-12-30", "mode": "especes", "reference": ""}
        self.assertEqual(self.emails("paiement_create", **base, montant="500", statut="confirme"), [f"Paiement enregistré – {n}"])
        self.assertIn("Reste à payer : 1 500 GNF", mail.outbox[0].body)
        p = Paiement.objects.get()
        self.assertEqual(self.emails("paiement_update", p.pk, **base | {"reference": "R1"}, montant="500", statut="confirme"), [])
        self.assertEqual(self.emails("paiement_update", p.pk, **base, montant="2000", statut="confirme"), [f"Paiement enregistré – {n}"])
        self.assertIn("entièrement payée", mail.outbox[0].body)
        self.assertEqual(self.emails("paiement_delete", p.pk), [f"Paiement retiré – {n}"])
        self.assertEqual(self.emails("commande_delete", self.cmd.pk), [])           # refusé : la commande a une facture
        self.assertEqual(self.emails("facture_delete", f.pk), [f"Facture {f.numero} supprimée"])
        self.assertEqual(self.emails("commande_delete", self.cmd.pk), [f"Votre commande {n} a été supprimée"])

    def test_abonnement_gere_par_le_personnel(self):
        ab = Abonnement.objects.create(client=self.awa, commune="ratoma", adresse="Kipé",
                                       prochaine_livraison=timezone.localdate() + timedelta(days=9))
        for action, titre in (("pause", "mis en pause"), ("reprendre", "repris"), ("resilier", "résilié")):
            self.assertEqual(self.emails("abonnement_gerer", ab.pk, action), [f"Votre abonnement a été {titre}"])

    def test_client_sans_compte_ou_sans_email(self):
        Client.objects.filter(pk=self.awa.pk).update(user=None)
        self.assertEqual(len(self.emails("commande_statut", self.cmd.pk, statut="en_preparation")), 1)
        self.assertNotIn("http", mail.outbox[0].body)
        Client.objects.filter(pk=self.awa.pk).update(email="")
        self.assertEqual(self.emails("commande_statut", self.cmd.pk, statut="livree"), [])


class AchatPartageTests(TestCase):
    LIVRAISON = {"commune": "ratoma", "creneau": "matin", "adresse_livraison": "Kipé", "confirme_conakry": "on",
                 "accepte_cgv": "on"}

    def setUp(self):
        creer = get_user_model().objects.create_user
        self.comptes = {}
        for nom in ("Awa", "Binta", "Celou"):
            u = creer(nom.lower(), email=f"{nom.lower()}@exemple.test", password="test-partage")
            self.comptes[nom] = Client.objects.create(nom=f"{nom}-secret", user=u, telephone=f"62{len(nom)}-{nom}")
        self.chef = creer("chef", email="chef@exemple.test", password="test-partage", is_staff=True)
        self.riz = Produit.objects.create(nom="Riz", categorie=Categorie.objects.create(nom="Céréales"), prix_vente=1000,
                                          stock_initial=100, quantite_min=20)

    def lancer(self, nom="Awa", quantite="8", **extra):
        self.client.force_login(self.comptes[nom].user)
        return self.client.post(reverse("partage_creer", args=[self.riz.pk]), {**self.LIVRAISON, "quantite": quantite, **extra})

    def accepter(self, nom="Binta", **extra):
        self.client.force_login(self.comptes[nom].user)
        return self.client.post(reverse("partage_accepter", args=[AchatPartage.objects.get().pk]), {**self.LIVRAISON, **extra})

    def test_conditions_dans_la_fenetre_et_obligatoires(self):
        awa = self.comptes["Awa"]
        self.client.force_login(awa.user)
        page = self.client.get(reverse("partage_creer", args=[self.riz.pk]))
        self.assertContains(page, 'name="accepte_cgv" form="form-partage"', count=1)
        demain = (timezone.localdate() + timedelta(days=1)).isoformat()
        for url in ("commander", "abonnement_creer"):
            self.client.post(reverse("panier_ajouter", args=[self.riz.pk]), {"quantite": "20"})
            page = self.client.get(reverse("panier"))
            for champ in ("confirme_conakry", "accepte_cgv"):
                self.assertContains(page, f'name="{champ}" form="form-panier"', count=1)
            envoi = {**self.LIVRAISON, f"q_{self.riz.pk}": "20", "date_livraison": demain,
                     "mode_livraison": "programmee", "frequence": "hebdo"}
            self.client.post(reverse(url), {**envoi, "accepte_cgv": ""})
            self.assertEqual((awa.commandes.count(), awa.abonnements.count()), (int(url != "commander"), 0))
            self.client.post(reverse(url), envoi)
        self.assertEqual(awa.abonnements.count(), 1)

    def test_parcours_complet_chacun_sa_part(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.assertRedirects(self.lancer(), reverse("mes_partages"))
        self.assertEqual(Commande.objects.count(), 0)
        self.assertEqual({n: c.user.notifications.count() for n, c in self.comptes.items()}, {"Awa": 0, "Binta": 1, "Celou": 1})
        with self.captureOnCommitCallbacks(execute=True):
            self.accepter()
        self.assertEqual(mail.outbox, [])            # cloche seulement, pour les clients comme pour les admins
        self.assertEqual(self.chef.notifications.count(), 2)
        a = AchatPartage.objects.get()
        self.assertEqual((a.statut, a.partenaire), (AchatPartage.COMPLET, self.comptes["Binta"]))
        self.assertEqual((a.commande_initiateur.client, a.commande_initiateur.total), (self.comptes["Awa"], Decimal(8000)))
        self.assertEqual((a.commande_partenaire.client, a.commande_partenaire.total), (self.comptes["Binta"], Decimal(12000)))
        self.assertTrue(self.comptes["Awa"].user.notifications.filter(titre__contains="accepté").exists())
        self.client.post(reverse("client_payer", args=[a.commande_partenaire_id]), {"mode": "especes"})
        self.assertEqual(Facture.objects.get(commande=a.commande_partenaire).statut, Facture.PAYEE)
        self.assertEqual(Facture.objects.get(commande=a.commande_initiateur).statut, Facture.IMPAYEE)

    def test_anonymat_entre_clients_mais_pas_pour_l_admin(self):
        self.lancer()
        a = AchatPartage.objects.get()
        self.client.force_login(self.comptes["Binta"].user)
        for url in (reverse("mes_partages"), reverse("partage_accepter", args=[a.pk]), reverse("partage_creer", args=[self.riz.pk])):
            self.assertNotContains(self.client.get(url), "Awa")
        self.accepter()
        a.refresh_from_db()
        for moi, autre, cmd in (("Awa", "Binta", a.commande_initiateur), ("Binta", "Awa", a.commande_partenaire)):
            self.client.cookies.clear()            # autre navigateur : sans le message affiché au client précédent
            self.client.force_login(self.comptes[moi].user)
            autre_cmd = a.commande_partenaire if cmd == a.commande_initiateur else a.commande_initiateur
            for url in (reverse("mes_partages"), reverse("client_commande", args=[cmd.pk]), reverse("notifications")):
                page = self.client.get(url)
                self.assertNotContains(page, autre)
                self.assertNotContains(page, autre_cmd.numero)
            self.assertEqual(self.client.get(reverse("client_commande", args=[autre_cmd.pk])).status_code, 404)
        self.client.force_login(self.chef)
        page = self.client.get(reverse("partage_list"))
        self.assertContains(page, "Awa-secret")
        self.assertContains(page, "Binta-secret")
        self.assertContains(self.client.get(reverse("commande_detail", args=[a.commande_initiateur_id])), "Binta-secret")

    def test_un_seul_partenaire(self):
        self.lancer()
        self.accepter("Awa")                       # pas avec soi-même
        self.assertEqual(Commande.objects.count(), 0)
        self.accepter("Binta")
        self.accepter("Celou")
        self.assertEqual(Commande.objects.count(), 2)
        self.assertEqual(AchatPartage.objects.get().partenaire, self.comptes["Binta"])

    def test_quantites_et_livraison_refusees(self):
        for q in ("0", "-1", "20", "25", "", "abc", "NaN", "Infinity"):
            self.assertEqual(self.lancer(quantite=q).status_code, 200, q)
        self.lancer(commune="")
        self.lancer(accepte_cgv="")
        self.assertEqual(AchatPartage.objects.count(), 0)

    def test_une_demande_par_produit_et_limite_par_jour(self):
        self.lancer()
        self.lancer()
        self.assertEqual(AchatPartage.objects.count(), 1)
        for _ in range(4):
            self.client.post(reverse("partage_annuler", args=[AchatPartage.objects.first().pk]))
            self.lancer()
        self.assertEqual(AchatPartage.objects.count(), AchatPartage.MAX_DEMANDES)

    def test_stock_insuffisant_a_l_acceptation(self):
        self.lancer()
        Produit.objects.filter(pk=self.riz.pk).update(stock_initial=15)
        self.accepter()
        self.assertEqual(AchatPartage.objects.get().statut, AchatPartage.OUVERT)
        self.assertEqual(Commande.objects.count(), 0)

    def test_expiration(self):
        self.lancer()
        AchatPartage.objects.update(date_expiration=timezone.now() - timedelta(minutes=1))
        self.accepter()
        self.assertEqual(AchatPartage.objects.get().statut, AchatPartage.EXPIRE)
        self.assertEqual(Commande.objects.count(), 0)
        self.assertEqual(self.comptes["Awa"].user.notifications.filter(titre__contains="expiré").count(), 1)

    def test_retrait_et_droits(self):
        self.lancer()
        pk = AchatPartage.objects.get().pk
        self.client.force_login(self.comptes["Binta"].user)
        self.assertEqual(self.client.post(reverse("partage_annuler", args=[pk])).status_code, 404)
        self.client.post(reverse("partage_gerer_annuler", args=[pk]))
        self.assertRedirects(self.client.get(reverse("partage_list")), reverse("mon_profil"))
        self.assertEqual(AchatPartage.objects.get().statut, AchatPartage.OUVERT)
        self.client.force_login(self.chef)
        self.client.post(reverse("partage_gerer_annuler", args=[pk]))
        self.assertEqual(AchatPartage.objects.get().statut, AchatPartage.ANNULE)
        self.accepter()
        self.assertEqual(Commande.objects.count(), 0)

    def test_annulation_d_une_part_garde_l_autre_et_previent_l_admin(self):
        self.lancer()
        self.accepter()
        a = AchatPartage.objects.get()
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("client_annuler", args=[a.commande_partenaire_id]))
        a.commande_partenaire.refresh_from_db()
        a.commande_initiateur.refresh_from_db()
        self.assertEqual(a.commande_partenaire.statut, Commande.ANNULEE)
        self.assertEqual(a.commande_initiateur.statut, Commande.CONFIRMEE)
        self.assertIn("Awa-secret", next(m.body for m in mail.outbox if m.to == ["chef@exemple.test"]))

    def test_admin_peut_modifier_une_commande_sous_le_minimum(self):
        self.lancer()
        self.accepter()
        cmd = AchatPartage.objects.get().commande_initiateur
        ligne = cmd.lignes.get()
        self.client.force_login(self.chef)
        self.client.post(reverse("commande_update", args=[cmd.pk]), {
            "client": cmd.client_id, "date": cmd.date.isoformat(), "statut": cmd.statut, "adresse_livraison": "Lambanyi",
            "notes": "", "lignes-TOTAL_FORMS": 1, "lignes-INITIAL_FORMS": 1, "lignes-MIN_NUM_FORMS": 1,
            "lignes-MAX_NUM_FORMS": 1000, "lignes-0-id": ligne.pk, "lignes-0-commande": cmd.pk,
            "lignes-0-produit": self.riz.pk, "lignes-0-quantite": "8", "lignes-0-prix_unitaire": "1000"})
        cmd.refresh_from_db()
        self.assertEqual(cmd.adresse_livraison, "Lambanyi")

    def test_part_a_prendre_affichee_sur_le_produit(self):
        url = reverse("boutique")
        self.assertNotContains(self.client.get(url), "Achat partagé en cours")
        self.lancer()
        accepter = reverse("partage_accepter", args=[AchatPartage.objects.get().pk])
        mienne = self.client.get(url)
        self.assertContains(mienne, "Votre demande est en cours")
        self.assertNotContains(mienne, accepter)
        self.client.logout()
        for page in (self.client.get(url), self.client.get(url, {"offre": "partage"})):
            self.assertContains(page, "Achat partagé en cours")
            self.assertContains(page, accepter)
            self.assertNotContains(page, "Awa")
        self.accepter()
        self.assertNotContains(self.client.get(url), "Achat partagé en cours")

    def test_delais_d_annulation_ouverts_une_fois_apres_paiement(self):
        self.lancer()
        self.accepter()
        pk = AchatPartage.objects.get().commande_partenaire_id
        recu = reverse("client_commande", args=[pk])
        self.assertNotContains(self.client.get(recu), "J'ai compris")
        page = self.client.post(reverse("client_payer", args=[pk]), {"mode": "especes"}, follow=True)
        self.assertContains(page, "J'ai compris")
        self.assertContains(page, "getElementById('modal-annulation')).show()")
        self.assertNotContains(self.client.get(recu), "J'ai compris")


class AdresseTests(SimpleTestCase):
    def test_composer_puis_decouper(self):
        for parts in (("Kipé", "rue RO-25", "face à la mosquée"), ("Kipé", "", "marché"), ("Kipé", "villa 12", ""),
                      ("Kipé", "", ""), ("Cité douane", "", ""), ("Cité douane", "villa 3", "")):
            self.assertEqual(tuple(livraison.decouper_adresse(livraison.composer_adresse(*parts), "ratoma").values()), parts)
        self.assertEqual(livraison.composer_adresse("", "rue 1", "marché"), "")
        self.assertLessEqual(len(livraison.composer_adresse("a" * 300, "b" * 300, "c" * 300)), 255)

    def test_anciennes_adresses_libres(self):
        for texte, attendu in (("sonfonia", ("Sonfonia", "", "")), ("Kipé, rue 12", ("Kipé", "rue 12", "")),
                               ("En face du marché, porte bleue", ("", "En face du marché, porte bleue", "")), ("", ("", "", ""))):
            self.assertEqual(tuple(livraison.decouper_adresse(texte, "ratoma").values()), attendu)

    def test_lire_le_formulaire(self):
        self.assertEqual(livraison.lire_adresse({"quartier": "autre", "quartier_autre": "Cité douane", "rue": "", "repere": "pont"}, "adresse"),
                         "Cité douane · Repère : pont")
        self.assertEqual(livraison.lire_adresse({"quartier": "", "rue": "x"}, "adresse"), "")
        self.assertEqual(livraison.lire_adresse({"adresse": " Kipé "}, "adresse"), "Kipé")
        self.assertEqual(set(livraison.QUARTIERS), set(dict(livraison.COMMUNES)))


class BoutiqueTests(TestCase):
    def setUp(self):
        cat = Categorie.objects.create(nom="Céréales")
        self.riz, self.mil, self.ble = [Produit.objects.create(nom=n, categorie=cat, prix_vente=p, stock_initial=50)
                                        for n, p in (("Riz", 900), ("Mil", 1000), ("Ble", 500))]
        now = timezone.now()
        promo = Promotion.objects.create(nom="Solde", remise=80, date_debut=now - timedelta(days=1), date_fin=now + timedelta(days=1))
        promo.produits.add(self.mil)            # 1000 -> 200

    def noms(self, **params):
        return [p.nom for p in self.client.get(reverse("boutique"), params).context["page"]]

    def test_tris_et_offres(self):
        self.assertEqual(self.noms(tri="prix"), ["Mil", "Ble", "Riz"])
        self.assertEqual(self.noms(tri="-prix"), ["Riz", "Ble", "Mil"])
        self.assertEqual(self.noms(offre="promo"), ["Mil"])
        self.assertEqual(self.noms(offre="partage"), [])
        cmd = Commande.objects.create(client=Client.objects.create(nom="A"))
        LigneCommande.objects.create(commande=cmd, produit=self.riz, quantite=1, prix_unitaire=1)
        self.assertEqual(self.noms(tri="ventes"), ["Riz", "Ble", "Mil"])

    def test_parametres_inconnus(self):
        for params in ({"categorie": "abc"}, {"categorie": "999999"}, {"tri": "x"}, {"offre": "x"}):
            self.assertEqual(self.client.get(reverse("boutique"), params).status_code, 200, params)


class RayonEmojiTests(TestCase):
    def test_image_du_rayon_d_apres_son_nom(self):
        for nom, attendu in (("Alimentation Animale", "🐄"), ("Céréales", "🌾"), ("Légumes", "🥬"),
                             ("Légumineuses & oléagineux", "🫘"), ("Produits d'élevage", "🥚"), ("Divers", "🧺")):
            self.assertEqual(Categorie.objects.create(nom=nom).emoji, attendu, nom)
        self.assertEqual(self.client.get("/boutique/").status_code, 200)
