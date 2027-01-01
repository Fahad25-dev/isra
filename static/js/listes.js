/* Listes déroulantes aux couleurs d'Azirate.
   Le <select> d'origine reste dans la page (valeur envoyée, événements, validation) : seul son affichage est remplacé.
   Sur téléphone et tablette tactile, on garde la liste du système, plus pratique au doigt.
   Options : data-emoji="🌾" sur une <option> ; data-natif sur un <select> pour ne pas le transformer. */
(() => {
  if (!HTMLElement.prototype.showPopover || matchMedia('(pointer: coarse)').matches) return;
  const SELECTEUR = 'select:not([multiple]):not([size]):not([data-natif]):not(.liste-native)';
  const valeur = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value');
  let ouverte = null, n = 0;

  function transformer(sel) {
    const id = 'liste-' + (++n), boite = document.createElement('span'), btn = document.createElement('button'), panneau = document.createElement('div');
    boite.className = 'liste';
    btn.type = 'button';
    btn.className = sel.className + ' liste-bouton'; btn.classList.remove('is-invalid');
    btn.setAttribute('role', 'combobox');
    btn.setAttribute('aria-haspopup', 'listbox'); btn.setAttribute('aria-expanded', 'false'); btn.setAttribute('aria-controls', id);
    const etiquette = sel.labels[0] || sel.parentElement.querySelector(':scope > label');
    const nom = sel.getAttribute('aria-label') || (etiquette && etiquette.textContent.trim());
    if (nom) { btn.setAttribute('aria-label', nom); panneau.setAttribute('aria-label', nom); }
    panneau.id = id; panneau.className = 'liste-panneau'; panneau.popover = 'manual'; panneau.setAttribute('role', 'listbox');
    sel.before(boite); boite.append(sel, btn, panneau);
    sel.classList.add('liste-native'); sel.tabIndex = -1; sel.setAttribute('aria-hidden', 'true');

    let actif = -1, frappe = '', minuterie;
    const options = () => [...sel.options];
    const afficher = () => { const o = sel.selectedOptions[0]; btn.textContent = o ? o.textContent.trim() : ''; btn.disabled = sel.disabled; };
    // une valeur changée par un script met aussi l'affichage à jour
    Object.defineProperty(sel, 'value', { configurable: true, get() { return valeur.get.call(this); }, set(v) { valeur.set.call(this, v); afficher(); } });
    sel.addEventListener('change', afficher);
    // focus posé sur le <select> caché (champ obligatoire vide) : la première touche passe à la liste visible
    sel.addEventListener('keydown', e => { if (e.key === 'Tab') return; e.preventDefault(); btn.focus(); ouvrir(); });
    sel.form?.addEventListener('reset', () => setTimeout(afficher));
    etiquette?.addEventListener('click', e => { if (e.target.closest('.liste')) return; e.preventDefault(); btn.focus(); });

    function viser(i) {
      const lignes = panneau.children;
      if (!lignes.length) return;
      lignes[actif]?.classList.remove('vise');
      actif = Math.max(0, Math.min(i, lignes.length - 1));
      lignes[actif].classList.add('vise'); lignes[actif].scrollIntoView({ block: 'nearest' });
      btn.setAttribute('aria-activedescendant', lignes[actif].id);
    }
    function placer() {
      const r = btn.getBoundingClientRect(), bas = innerHeight - r.bottom - 14, haut = r.top - 14;
      panneau.style.minWidth = Math.max(r.width, 180) + 'px';
      const versHaut = bas < Math.min(panneau.scrollHeight, 260) && haut > bas;
      panneau.style.maxHeight = Math.min(versHaut ? haut : bas, 380) + 'px';
      panneau.style.left = Math.max(8, Math.min(r.left, innerWidth - panneau.offsetWidth - 8)) + 'px';
      panneau.style.top = (versHaut ? r.top - panneau.offsetHeight - 6 : r.bottom + 6) + 'px';
    }
    function ouvrir() {
      if (sel.disabled) return;
      ouverte?.();
      btn.focus({ preventScroll: true });      // Safari ne donne pas le focus au bouton cliqué
      panneau.replaceChildren(...options().map((o, i) => {
        const ligne = document.createElement('div');
        ligne.id = id + '-' + i; ligne.className = 'liste-option'; ligne.dataset.i = i;
        ligne.setAttribute('role', 'option'); ligne.setAttribute('aria-selected', o.selected);
        if (o.disabled) ligne.setAttribute('aria-disabled', 'true');
        if (o.dataset.emoji) { const e = document.createElement('span'); e.className = 'liste-emoji'; e.setAttribute('aria-hidden', 'true'); e.textContent = o.dataset.emoji; ligne.append(e); }
        const t = document.createElement('span'); t.textContent = o.textContent.trim(); ligne.append(t);
        return ligne;
      }));
      panneau.showPopover(); btn.setAttribute('aria-expanded', 'true'); ouverte = fermer;
      placer(); actif = -1; viser(sel.selectedIndex);
    }
    function fermer() {
      if (ouverte !== fermer) return;
      panneau.hidePopover(); btn.setAttribute('aria-expanded', 'false'); btn.removeAttribute('aria-activedescendant'); ouverte = null;
    }
    function choisir(i) {
      const o = sel.options[i];
      if (!o || o.disabled) return;
      fermer();
      if (sel.selectedIndex === i) return;
      sel.selectedIndex = i;
      sel.dispatchEvent(new Event('input', { bubbles: true })); sel.dispatchEvent(new Event('change', { bubbles: true }));
    }
    btn.addEventListener('click', () => ouverte === fermer ? fermer() : ouvrir());
    btn.addEventListener('blur', fermer);
    panneau.addEventListener('mousedown', e => e.preventDefault());      // le bouton garde le focus
    panneau.addEventListener('mousemove', e => { const l = e.target.closest('.liste-option'); if (l && +l.dataset.i !== actif) { panneau.children[actif]?.classList.remove('vise'); actif = +l.dataset.i; l.classList.add('vise'); } });
    panneau.addEventListener('click', e => { e.stopPropagation(); const l = e.target.closest('.liste-option'); if (l) choisir(+l.dataset.i); });
    btn.addEventListener('keydown', e => {
      const vue = ouverte === fermer, k = e.key;
      if (k === 'Tab') return;
      if (k === 'Escape') { if (vue) { e.preventDefault(); e.stopPropagation(); fermer(); } return; }
      if (k === 'ArrowDown' || k === 'ArrowUp') { e.preventDefault(); vue ? viser(actif + (k === 'ArrowDown' ? 1 : -1)) : ouvrir(); return; }
      if ((k === 'Home' || k === 'End') && vue) { e.preventDefault(); viser(k === 'Home' ? 0 : sel.options.length - 1); return; }
      if (k === 'Enter' || (k === ' ' && !frappe)) { e.preventDefault(); vue ? choisir(actif) : ouvrir(); return; }
      if (k.length === 1 && !e.ctrlKey && !e.metaKey && !e.altKey) {     // taper les premières lettres
        e.preventDefault(); clearTimeout(minuterie); frappe += sansAccent(k); minuterie = setTimeout(() => { frappe = ''; }, 700);
        if (!vue) ouvrir();
        const i = options().findIndex(o => sansAccent(o.textContent.trim()).startsWith(frappe));
        if (i >= 0) viser(i);
      }
    });
    afficher();
  }
  const sansAccent = t => t.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '');
  const parcourir = racine => { if (racine.matches?.(SELECTEUR)) transformer(racine); racine.querySelectorAll?.(SELECTEUR).forEach(transformer); };
  parcourir(document);
  new MutationObserver(ms => ms.forEach(m => m.addedNodes.forEach(x => { if (x.nodeType === 1 && x.isConnected) parcourir(x); }))).observe(document.body, { childList: true, subtree: true });
  addEventListener('scroll', e => { if (ouverte && !e.target.classList?.contains('liste-panneau')) ouverte(); }, { capture: true, passive: true });
  addEventListener('resize', () => ouverte?.());
})();
