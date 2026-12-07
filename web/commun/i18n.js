/* Traduction de l'interface : français (texte d'origine) <-> anglais.
 *
 * Le français reste la langue du code. L'anglais s'obtient en remplaçant les textes par ceux de
 * traductions.json : correspondance exacte, puis expressions régulières pour les phrases à trous,
 * puis un petit glossaire. Rien n'est réécrit dans le code : un observateur du DOM traduit les
 * textes (et les attributs title / placeholder / alt) à mesure qu'ils apparaissent, et mémorise
 * l'original pour pouvoir revenir au français.
 *
 * Un texte absent du dictionnaire reste en français : I18N.manquants() liste ceux rencontrés.
 */
window.I18N = (function () {
  const CLE = 'lnp-langue';
  let lang = localStorage.getItem(CLE) || 'en';           // anglais par défaut
  let exact = {}, regex = [], glossaire = [];
  const manquants = new Set();
  const noeuds = new WeakMap();                           // nœud texte -> { orig, affiche }
  const ATTRS = ['title', 'placeholder', 'alt', 'aria-label', 'aria-valuetext'];
  const IGNORER = new Set(['SCRIPT', 'STYLE', 'TEXTAREA', 'CODE']);

  const norme = s => s.replace(/ /g, ' ').replace(/[’‘]/g, "'").replace(/\s+/g, ' ').trim();

  function listeTraduite(s) {
    return s.split(', ').map(x => exact[norme(x)] || x).join(', ');
  }
  function groupe(g) {                                     // un groupe capturé : traduit s'il est connu
    const n = norme(g);
    return exact[n] !== undefined ? exact[n] : g;
  }

  /** Traduit une chaîne (sans espaces de bord) ; renvoie null si rien ne correspond. */
  function chercher(s) {
    const n = norme(s);
    if (exact[n] !== undefined) return exact[n];
    if (n.includes(' · ')) {                               // « a · b · c » : chaque morceau séparément
      const parts = n.split(' · ').map(p => chercher(p));
      if (parts.some(p => p !== null)) {
        return n.split(' · ').map((p, i) => parts[i] !== null ? parts[i] : p).join(' · ');
      }
    }
    for (const [re, rep] of regex) {
      const m = re.exec(n);
      if (m) {
        return rep.replace(/\$(L?)(\d)/g, (_, l, i) => l ? listeTraduite(m[+i] || '') : groupe(m[+i] || ''));
      }
    }
    return null;
  }

  function glossee(s) {
    let r = s;
    for (const [fr, en] of glossaire) r = r.split(fr).join(en);
    return r;
  }

  /** Texte affiché pour un texte d'origine français. */
  function tr(s) {
    if (lang === 'fr' || typeof s !== 'string' || !/[A-Za-zÀ-ÿ]/.test(s)) return s;
    const lead = s.match(/^\s*/)[0], trail = s.match(/\s*$/)[0];
    const coeur = s.trim();
    if (!coeur) return s;
    const t = chercher(coeur);
    if (t !== null) return lead + glossee(t) + trail;
    const g = glossee(coeur);
    if (g !== coeur) return lead + g + trail;
    if (/[A-Za-zÀ-ÿ]{3,} [A-Za-zÀ-ÿ]/.test(coeur) || /[éèêàùçôî]/.test(coeur)) manquants.add(norme(coeur));
    return s;
  }

  // ---------------------------------------------------------------- DOM
  function noeudTexte(n) {
    if (!n.parentNode || IGNORER.has(n.parentNode.nodeName) || n.parentNode.closest?.('[data-no-i18n]')) return;
    let rec = noeuds.get(n);
    if (!rec) { rec = { orig: n.data, affiche: n.data }; noeuds.set(n, rec); }
    else if (n.data !== rec.affiche) { rec.orig = n.data; }   // le code a réécrit le texte : nouvel original
    const v = tr(rec.orig);
    if (v !== n.data) n.data = v;
    rec.affiche = n.data;
  }

  const ATTR_ORIG = 'data-i18n-orig-';
  function attributs(el) {
    for (const a of ATTRS) {
      if (!el.hasAttribute(a)) continue;
      const cle = ATTR_ORIG + a, courant = el.getAttribute(a);
      let orig = el.getAttribute(cle);
      const affiche = el.getAttribute(cle + 'shown');
      if (orig === null || courant !== affiche) { orig = courant; el.setAttribute(cle, orig); }
      const v = tr(orig);
      if (v !== courant) el.setAttribute(a, v);
      el.setAttribute(cle + 'shown', el.getAttribute(a));
    }
  }

  function parcourir(racine) {
    if (!racine) return;
    if (racine.nodeType === 3) return noeudTexte(racine);
    if (racine.nodeType !== 1 || IGNORER.has(racine.nodeName)) return;
    attributs(racine);
    const w = document.createTreeWalker(racine, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT);
    let n;
    while ((n = w.nextNode())) {
      if (n.nodeType === 3) noeudTexte(n);
      else if (!IGNORER.has(n.nodeName)) attributs(n);
    }
  }

  let obs = null, occupe = false;
  function observer() {
    obs = new MutationObserver(muts => {
      if (occupe) return;
      occupe = true;
      try {
        for (const m of muts) {
          if (m.type === 'characterData') noeudTexte(m.target);
          else if (m.type === 'attributes') attributs(m.target);
          else m.addedNodes.forEach(parcourir);
        }
      } finally { occupe = false; obs.takeRecords(); }
    });
    obs.observe(document.documentElement, {
      childList: true, subtree: true, characterData: true,
      attributes: true, attributeFilter: ATTRS
    });
  }

  function appliquer() {
    occupe = true;
    try { parcourir(document.body); document.title = tr(document.title); } finally { occupe = false; }
    document.documentElement.lang = lang;
    document.querySelectorAll('[data-lang]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.lang === lang)));
  }

  // les boîtes de dialogue ne passent pas par le DOM
  const confirmer = window.confirm.bind(window);
  window.confirm = m => confirmer(tr(m));

  const pret = fetch('commun/traductions.json').then(r => r.json()).then(d => {
    exact = {};
    for (const [k, v] of Object.entries(d.exact)) exact[norme(k)] = v;
    regex = d.regex.map(([p, r]) => [new RegExp('^' + p.replace(/’/g, "'") + '$'), r]);
    glossaire = d.glossaire || [];
  }).catch(() => { /* sans dictionnaire, l'interface reste en français */ });

  function regler(l) {
    lang = l;
    localStorage.setItem(CLE, l);
    appliquer();
    window.dispatchEvent(new CustomEvent('langue', { detail: l }));
  }

  document.addEventListener('DOMContentLoaded', async () => {
    await pret;
    document.querySelectorAll('[data-lang]').forEach(b => b.addEventListener('click', () => regler(b.dataset.lang)));
    appliquer();
    observer();
    document.documentElement.classList.add('i18n-pret');
  });

  return { get langue() { return lang; }, regler, tr, pret, manquants: () => [...manquants].sort() };
})();
