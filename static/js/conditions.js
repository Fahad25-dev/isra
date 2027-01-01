/* Fenêtre des conditions : s'ouvre au clic sur Commander / M'abonner, l'envoi part seulement après acceptation.
   Le bouton cliqué donne le titre et le texte : data-conditions-titre, data-conditions-bouton. */
(() => {
  const el = document.getElementById('modal-conditions');
  if (!el) return;
  const cases = [...el.querySelectorAll('.condition input')], erreur = el.querySelector('.erreur-conditions');
  const ok = document.getElementById('accepter-conditions');
  let bouton = null, accepte = false;
  const maj = () => {
    cases.forEach(c => c.closest('.condition').classList.toggle('cochee', c.checked));
    if (cases.every(c => c.checked)) { erreur.classList.add('d-none'); el.querySelector('.confirmations').classList.remove('a-cocher'); }
  };
  cases.forEach(c => c.addEventListener('change', maj));

  /* À appeler dans « submit » : true si les conditions sont acceptées, sinon bloque l'envoi et ouvre la fenêtre. */
  window.conditionsAcceptees = e => {
    if (accepte) { accepte = false; return true; }
    e.preventDefault();
    bouton = e.submitter;
    document.getElementById('titre-conditions').textContent = bouton?.dataset.conditionsTitre || 'Avant de commander';
    ok.querySelector('span').textContent = bouton?.dataset.conditionsBouton || "J'accepte et je commande";
    cases.forEach(c => { c.checked = false; }); maj();
    erreur.classList.add('d-none'); el.querySelector('.confirmations').classList.remove('a-cocher');
    el.querySelector('.modal-body').scrollTop = 0;
    bootstrap.Modal.getOrCreateInstance(el).show();
    return false;
  };
  ok.addEventListener('click', () => {
    const manque = cases.find(c => !c.checked);
    if (manque) {
      erreur.classList.remove('d-none'); el.querySelector('.confirmations').classList.add('a-cocher');
      manque.focus(); return;
    }
    accepte = true;
    cases[0].form.requestSubmit(bouton);
    accepte = false;                       // envoi refusé par un champ : il faudra accepter à nouveau
    bootstrap.Modal.getOrCreateInstance(el).hide();
  });
})();
