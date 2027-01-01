/* Adresse de livraison : la commune choisie ouvre ses quartiers, puis la rue et le repère. */
(() => {
  const champ = (bloc, nom) => bloc.querySelector(`[name=${nom}]`);
  document.querySelectorAll('.bloc-adresse').forEach(bloc => {
    const quartiers = JSON.parse(bloc.dataset.quartiers), commune = champ(bloc, 'commune'), quartier = champ(bloc, 'quartier');
    const majAutre = () => bloc.querySelector('.champ-autre').classList.toggle('d-none', quartier.value !== 'autre');
    commune.addEventListener('change', () => {
      const liste = quartiers[commune.value];
      bloc.querySelector('.details-adresse').classList.toggle('d-none', !liste);
      quartier.replaceChildren(new Option('— Choisir le quartier —', ''), ...(liste || []).map(q => new Option(q, q)),
                               new Option('Autre quartier…', 'autre'));
      quartier.value = '';
      ['quartier_autre', 'rue', 'repere'].forEach(n => { champ(bloc, n).value = ''; });     // l'ancienne adresse n'est plus valable
      majAutre();
    });
    quartier.addEventListener('change', () => { majAutre(); if (quartier.value === 'autre') champ(bloc, 'quartier_autre').focus(); });
    ['input', 'change'].forEach(t => bloc.addEventListener(t, e => e.target.classList.remove('is-invalid')));
  });
  // Commune ou quartier manquant : on le montre au lieu d'envoyer (avant les autres contrôles de la page)
  document.addEventListener('submit', e => {
    const bloc = e.target.querySelector('.bloc-adresse');
    if (!bloc || !bloc.offsetParent || e.submitter?.formNoValidate) return;     // bloc replié : adresse inchangée
    const commune = champ(bloc, 'commune'), quartier = champ(bloc, 'quartier'), autre = champ(bloc, 'quartier_autre');
    const manque = !commune.value ? commune : !quartier.value ? quartier : quartier.value === 'autre' && !autre.value.trim() ? autre : null;
    if (!manque) return;
    e.preventDefault(); e.stopPropagation();
    manque.classList.add('is-invalid');
    (manque.closest('.liste') || manque).scrollIntoView({ behavior: 'smooth', block: 'center' }); manque.focus({ preventScroll: true });
    window.toast && toast('Livraison à compléter', manque === commune ? 'Choisissez votre commune de Conakry.' : 'Indiquez votre quartier.', null, 'erreur');
  }, true);
})();
