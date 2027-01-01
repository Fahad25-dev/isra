/* Gestion Azirate : tableaux lisibles sur téléphone, aides de formulaire */
(() => {
  // Sur téléphone, chaque ligne devient une carte : on rappelle le nom de la colonne devant chaque valeur.
  document.querySelectorAll('.admin table.table:not(#lignes):not(.table-sm)').forEach(t => {
    const titres = [...t.querySelectorAll('thead th')].map(th => th.textContent.trim());
    if (!titres.length || t.closest('.sans-cartes')) return;
    t.classList.add('table-cartes');
    t.querySelectorAll('tbody tr').forEach(tr => [...tr.children].forEach((td, i) => {
      if (td.colSpan === 1 && td.tagName === 'TD') td.dataset.label = titres[i] || '';
    }));
  });
  // Afficher / masquer un mot de passe
  document.querySelectorAll('[data-voir-mdp]').forEach(b => b.addEventListener('click', () => {
    const i = b.parentElement.querySelector('input'), voir = i.type === 'password';
    i.type = voir ? 'text' : 'password';
    b.firstElementChild.className = 'bi ' + (voir ? 'bi-eye-slash' : 'bi-eye');
    b.setAttribute('aria-label', voir ? 'Masquer le mot de passe' : 'Afficher le mot de passe');
  }));
  // Aperçu de la photo choisie, avant l'enregistrement
  document.querySelectorAll('.admin input[type=file][accept^="image"]').forEach(c => c.addEventListener('change', () => {
    const f = c.files[0]; let img = c.parentElement.querySelector('.apercu-photo');
    if (!f) { img?.remove(); return; }
    if (!img) { img = new Image(); img.className = 'apercu-photo'; img.alt = 'Aperçu de la photo'; c.after(img); }
    img.src = URL.createObjectURL(f); img.onload = () => URL.revokeObjectURL(img.src);
  }));
})();
