/* Couche commune de l'application : appels à l'API locale et briques d'affichage.
 *
 * Le moteur est côté Python (modules bo_* de l'étape 05) : ce fichier ne calcule rien. Il garde
 * l'état de la session, appelle le serveur et fabrique les éléments de l'interface.
 */
window.BAL = (function () {

  const S = { choix: null, sid: null, etat: null, occupe: 0, ecouteurs: {}, minuteur: null };
  // « Failed to fetch » ne dit rien à un biologiste : le serveur a été arrêté ou relancé
  const INJOIGNABLE = 'Le serveur de l’application ne répond pas : relancez l’application, puis rechargez la page.';

  // ------------------------------------------------------------------ briques
  const E = (balise, attrs = {}, enfants = []) => {
    const n = document.createElement(balise);
    for (const [k, v] of Object.entries(attrs)) {
      if (v === null || v === undefined || v === false) continue;
      if (k === 'class') n.className = v;
      else if (k === 'texte') n.textContent = v;
      else if (k === 'html') n.innerHTML = v;
      else if (k.startsWith('on')) n.addEventListener(k.slice(2).toLowerCase(), v);
      else n.setAttribute(k, v === true ? '' : v);
    }
    for (const e of [].concat(enfants)) if (e) n.appendChild(typeof e === 'string' ? document.createTextNode(e) : e);
    return n;
  };
  const vider = el => { while (el && el.firstChild) el.removeChild(el.firstChild); return el; };
  const num = (v, d = 2) => (v === null || v === undefined || Number.isNaN(v)) ? '—'
    : (typeof v === 'number' ? v.toFixed(d) : String(v));
  const pct = v => (v === null || v === undefined) ? '—' : (100 * v).toFixed(0) + ' %';

  const NOM_ROLE = {
    optimisation: 'optimisation', exploration: 'exploration',
    replication_lot: 're-production (nouveau lot)', controle: 'contrôle', vide: 'puits vide'
  };
  const LIGNES = 'ABCDEFGH';

  function emettre(nom, d) { (S.ecouteurs[nom] || []).forEach(f => { try { f(d); } catch (e) { console.error(e); } }); }
  function on(nom, f) { (S.ecouteurs[nom] = S.ecouteurs[nom] || []).push(f); }
  function occupe(delta, quoi) {
    S.occupe = Math.max(0, S.occupe + delta);
    emettre('occupe', { actif: S.occupe > 0, quoi });
  }

  // ------------------------------------------------------------------ paramètres
  /** Description d'un paramètre : d'abord le registre du projet (qui porte ses paramètres
   *  personnalisés), puis celui livré avec l'application. */
  const param = nom => {
    const projet = S.etat && S.etat.registre;
    return (projet && projet.find(p => p.nom === nom))
      || (S.choix && S.choix.parametres.find(p => p.nom === nom))
      || null;
  };
  function libelleValeur(nom, v) {
    const p = param(nom);
    if (v === null || v === undefined || v === '') return '—';
    if (!p) return String(v);
    if (!p.numerique) return String(v) === 'acetate' ? 'acétate' : String(v);
    const d = p.pas < 0.5 ? 2 : (p.pas < 1 ? 1 : 0);
    return Number(v).toFixed(d) + (p.unite && !p.unite.startsWith(':') ? ' ' + p.unite : '');
  }

  // ------------------------------------------------------------------ API
  async function appel(chemin, { methode = 'GET', corps = null, q = {} } = {}) {
    const u = new URL(chemin, location.origin);
    if (S.sid) u.searchParams.set('sid', S.sid);
    for (const [k, v] of Object.entries(q)) if (v !== null && v !== undefined) u.searchParams.set(k, v);
    const opt = { method: methode };
    if (corps instanceof Blob || corps instanceof ArrayBuffer) opt.body = corps;
    else if (corps) { opt.body = JSON.stringify(corps); opt.headers = { 'Content-Type': 'application/json' }; }
    const r = await fetch(u, opt).catch(() => { throw new Error(INJOIGNABLE); });
    if (!(r.headers.get('Content-Type') || '').includes('json')) {
      if (!r.ok) throw new Error('HTTP ' + r.status);
      return r;
    }
    const j = await r.json();
    if (!r.ok || j.erreur) throw new Error(j.erreur || ('HTTP ' + r.status));
    return j;
  }

  function appliquer(j) {
    const e = j && j.etat ? j.etat : j;
    if (e && e.sid) { S.sid = e.sid; S.etat = e; emettre('etat', e); }
    return j;
  }

  async function garde(quoi, f) {
    occupe(+1, quoi);
    try { return await f(); }
    catch (e) { emettre('erreur', e.message); throw e; }
    finally { occupe(-1); }
  }

  const api = {
    choix: () => appel('/api/choix'),
    projets: () => appel('/api/projets'),
    creerProjet: p => garde('création du projet', () => appel('/api/projets', { methode: 'POST', corps: p })),
    supprimerProjet: id => garde('suppression', () => appel('/api/projets/supprimer', { methode: 'POST', corps: { id } })),
    ouvrir: p => garde('ouverture du projet', async () => { S.sid = null; return appliquer(await appel('/api/session', { methode: 'POST', corps: p })); }),
    configurer: p => garde('ajustement du modèle', async () => appliquer(await appel('/api/configurer', { methode: 'POST', corps: p }))),
    condition: c => garde('enregistrement de la condition', async () => appliquer(await appel('/api/conditions', { methode: 'POST', corps: c }))),
    design: d => garde('enregistrement du design', async () => appliquer(await appel('/api/design', { methode: 'POST', corps: d }))),
    classeur: f => garde('lecture du classeur', () => appel('/api/classeur', { methode: 'PUT', corps: f })),
    importer: p => garde(p.apercu ? 'calcul de l’aperçu' : 'import et ré-ajustement',
      async () => { const j = await appel('/api/importer', { methode: 'POST', corps: p }); if (!p.apercu) { appliquer(j); emettre('import', j); } return j; }),
    proposer: () => garde('génération de la plate', async () => { const j = await appel('/api/proposer', { methode: 'POST' }); appliquer(j); emettre('proposition', j); return j; }),
    simuler: g => garde('tirage de résultats fictifs', async () => { const j = await appel('/api/simuler', { methode: 'POST', q: { graine: g } }); appliquer(j); emettre('import', j); return j; }),
    supprimerClasseur: id => garde('retrait du classeur',
      () => appel('/api/classeur-supprimer', { methode: 'POST', corps: { id } })),
    /** Dépose un modèle Excel rempli ; le serveur renvoie son rapport de validation. */
    deposer: (chemin, fichier, q = {}) => garde(
      q.valider ? 'vérification du classeur' : 'enregistrement et ré-ajustement',
      () => appel(chemin, { methode: 'PUT', corps: fichier, q }))
  };

  function configurerPlusTard(modif, delai = 500) {
    Object.assign(S.etat.parametres, modif);
    emettre('params', S.etat.parametres);
    clearTimeout(S.minuteur);
    S.minuteur = setTimeout(() => api.configurer(modif), delai);
  }

  const lien = (chemin, q = {}) => {
    const u = new URL(chemin, location.origin);
    u.searchParams.set('sid', S.sid || '');
    for (const [k, v] of Object.entries(q)) u.searchParams.set(k, v);
    return u.toString();
  };

  // ------------------------------------------------------------------ contrôles
  function champ(label, enfant, aide) {
    return E('div', { class: 'champ' }, [E('label', { texte: label }), enfant,
      aide ? E('div', { class: 'faible', texte: aide }) : null]);
  }

  function champParametre(p, valeur, surChangement) {
    if (!p.numerique) {
      const s = E('select', { onchange: e => surChangement(e.target.value || null) });
      s.appendChild(E('option', { value: '', texte: '—' }));
      for (const c of p.choix) s.appendChild(E('option', { value: c, texte: c === 'acetate' ? 'acétate' : c, selected: String(valeur) === c }));
      if (valeur && !p.choix.includes(String(valeur))) s.appendChild(E('option', { value: valeur, texte: valeur, selected: true }));
      return champ(p.libelle, s, p.aide);
    }
    const i = E('input', {
      type: 'number', value: (valeur === null || valeur === undefined) ? '' : valeur,
      step: p.pas, min: p.bornes ? p.bornes[0] : null, max: p.bornes ? p.bornes[1] : null,
      placeholder: p.unite || '',
      onchange: e => surChangement(e.target.value === '' ? null : parseFloat(e.target.value))
    });
    return champ(p.libelle + (p.unite && !p.unite.startsWith(':') ? ' (' + p.unite + ')' : ''), i, p.aide);
  }

  function curseur(label, valeur, { min, max, pas, format, surChangement }) {
    const sortie = E('b', { texte: format(valeur) });
    return E('div', { class: 'curseur-ligne' }, [
      E('div', { class: 'haut' }, [E('span', { texte: label }), sortie]),
      E('input', {
        type: 'range', min, max, step: pas, value: valeur,
        oninput: e => { const v = parseFloat(e.target.value); sortie.textContent = format(v); surChangement(v); }
      })
    ]);
  }

  function tableau(colonnes, lignes, { classeRole = false, classeLigne = null } = {}) {
    const t = E('table');
    t.appendChild(E('thead', {}, [E('tr', {}, colonnes.map(c => E('th', { class: c.gauche ? 'g' : null, texte: c.titre })))]));
    const corps = E('tbody');
    for (const l of lignes) {
      corps.appendChild(E('tr', { class: classeLigne ? classeLigne(l) : null }, colonnes.map(c => {
        const v = c.valeur ? c.valeur(l) : l[c.cle];
        const cls = [];
        if (c.gauche) cls.push('g');
        if (classeRole && c.cle === 'role') cls.push('role-' + l.role);
        return E('td', { class: cls.join(' ') || null, texte: (v === null || v === undefined) ? '—' : String(v) });
      })));
    }
    t.appendChild(corps);
    return E('div', { class: 'tableau-boite' }, [t]);
  }

  // ------------------------------------------------------------------ figures
  const LEGENDES = {
    mesures: 'Cercle rouge : toxicité au-dessus du seuil. ×n : conditions superposées, moyennées.',
    diagnostic: 'Validation croisée « une condition laissée de côté » : mesuré en abscisse, prédit en '
      + 'ordonnée, barres = intervalle à 90 % incluant le bruit.',
    cartes: 'Colonnes : TE prédit, incertitude, P(survie), EI contrainte. Cercles : conditions déjà '
      + 'mesurées ; symboles colorés : conditions proposées ; cadre en tirets : domaine déjà mesuré '
      + '(au-delà, le modèle extrapole).',
    plaque: 'Plan de la plaque de 96 puits et table des conditions proposées. En disposition randomisée, '
      + 'les réplicats d’une condition ne partagent ni rangée ni colonne quand c’est possible.',
    bilan_cartes: 'Le TE prédit par le modèle avant et après la plaque, sur la même grille. Points : conditions '
      + 'mesurées, colorées par leur TE mesuré sur la même échelle que le fond : un point de la couleur du fond '
      + 'était bien prédit. Différence : rouge = la prédiction a monté, bleu = elle a baissé. Incertitude : '
      + 'bleu = le modèle est plus sûr de lui. Les points noirs marquent où la plaque a mesuré.',
    bilan: 'Mesuré en abscisse, prédit avant la mesure en ordonnée ; barres = intervalle à 90 % d’une nouvelle '
      + 'observation. Sur la diagonale : bien prédit. Les conditions étiquetées s’écartent de plus de deux '
      + 'incertitudes : ce sont celles qui apprennent le plus au modèle.'
  };
  const AMPLES = new Set(['cartes', 'plaque', 'mesures', 'bilan', 'bilan_cartes']);

  async function rendreFigure(el, nom, { dpi = 110, legende = true, q = {} } = {}) {
    if (!el) return;
    // Une figure déjà affichée reste visible (un peu atténuée) pendant que la nouvelle se calcule :
    // pas de page qui se vide ni de saut de mise en page à chaque réglage.
    let cadre = el.querySelector('.figure-cadre');
    const avait = !!(cadre && cadre.querySelector('img'));
    const jeton = el._jeton = (el._jeton || 0) + 1;
    if (avait) {
      cadre.classList.add('recalcul');
    } else {
      vider(el);
      cadre = E('div', { class: 'figure-cadre vide' + (AMPLES.has(nom) ? ' ample' : '') },
        [E('span', { class: 'chargement', texte: 'rendu de la figure…' })]);
      el.appendChild(cadre);
      if (legende && LEGENDES[nom]) el.appendChild(E('div', { class: 'legende', texte: LEGENDES[nom] }));
    }
    try {
      const r = await fetch(lien('/api/figure', { nom, dpi, langue: window.I18N ? I18N.langue : 'fr', ...q }))
        .catch(() => { throw new Error(INJOIGNABLE); });
      if (!r.ok) {
        const j = await r.json().catch(() => ({ erreur: 'HTTP ' + r.status }));
        throw new Error(j.erreur || 'HTTP ' + r.status);
      }
      const url = URL.createObjectURL(await r.blob());
      if (jeton !== el._jeton) { URL.revokeObjectURL(url); return; }      // une demande plus récente a pris la place
      vider(cadre).classList.remove('vide', 'recalcul');
      cadre.appendChild(E('img', { src: url, alt: 'figure : ' + nom, decoding: 'async', onload: () => setTimeout(() => URL.revokeObjectURL(url), 5000) }));
    } catch (e) {
      if (jeton !== el._jeton) return;
      cadre.classList.remove('recalcul');
      if (!avait) vider(cadre).appendChild(E('span', { class: 'faible', texte: e.message }));
    }
  }

  // ------------------------------------------------------------------ grille de plaque
  /** Éditeur de design : on choisit une étiquette puis on « peint » les puits. */
  function editeurPlaque(el, { grille, etiquettes, surChangement }) {
    vider(el);
    let pinceau = etiquettes.length ? etiquettes[0].nom : '';
    let peint = false;

    const palette = E('div', { class: 'jetons' });
    const majPalette = () => {
      vider(palette).append(...etiquettes.map(et => E('button', {
        class: 'jeton', type: 'button', 'aria-pressed': String(et.nom === pinceau),
        style: et.couleur ? `border-color:${et.couleur}` : null,
        texte: et.libelle || et.nom || '(effacer)',
        onclick: () => { pinceau = et.nom; majPalette(); }
      })));
    };
    majPalette();

    const grilleEl = E('div', { class: 'plaque-grille' });
    const poser = (i, j) => {
      grille[i][j] = pinceau;
      dessiner();
      surChangement(grille);
    };
    const couleurDe = nom => (etiquettes.find(e => e.nom === nom) || {}).couleur || '#6fe3ee';

    function dessiner() {
      vider(grilleEl);
      grilleEl.appendChild(E('div'));
      for (let j = 0; j < 12; j++) {
        grilleEl.appendChild(E('button', {
          class: 'plaque-tete', type: 'button', texte: String(j + 1), title: 'remplir la colonne',
          onclick: () => { for (let i = 0; i < 8; i++) grille[i][j] = pinceau; dessiner(); surChangement(grille); }
        }));
      }
      for (let i = 0; i < 8; i++) {
        grilleEl.appendChild(E('button', {
          class: 'plaque-tete', type: 'button', texte: LIGNES[i], title: 'remplir la rangée',
          onclick: () => { for (let j = 0; j < 12; j++) grille[i][j] = pinceau; dessiner(); surChangement(grille); }
        }));
        for (let j = 0; j < 12; j++) {
          const v = grille[i][j] || '';
          grilleEl.appendChild(E('button', {
            class: 'puits' + (v ? '' : ' vide'), type: 'button',
            style: v ? `background:${couleurDe(v)};color:#06142a` : null,
            texte: v ? (v.length > 5 ? v.slice(0, 5) : v) : '',
            title: `${LIGNES[i]}${String(j + 1).padStart(2, '0')}${v ? ' · ' + v : ' · vide'}`,
            onpointerdown: e => { e.preventDefault(); peint = true; poser(i, j); },
            onpointerenter: () => { if (peint) poser(i, j); }
          }));
        }
      }
    }
    addEventListener('pointerup', () => { peint = false; });
    dessiner();
    el.appendChild(E('div', { class: 'colonne' }, [
      E('div', { class: 'etiquette', texte: 'Étiquette à poser' }), palette,
      E('div', { class: 'faible', texte: 'Cliquez-glissez sur les puits. Les en-têtes de rangée et de colonne remplissent toute la ligne.' }),
      grilleEl
    ]));
    return { grille, dessiner };
  }

  const PALETTE = ['#6fe3ee', '#c9a6ff', '#ffd078', '#8fd4a0', '#ff9f9f', '#9fc0ff', '#f0a6d8', '#b8e986'];
  function couleursEtiquettes(etat) {
    const out = [{ nom: '', libelle: '(effacer)', couleur: null }];
    (etat.conditions_definies || []).forEach((c, k) => out.push({ nom: c.nom, libelle: c.nom, couleur: PALETTE[k % PALETTE.length] }));
    for (const c of (BAL.choix.controles || [])) if (c !== 'vide') out.push({ nom: c, libelle: c, couleur: '#9aa0a6' });
    return out;
  }

  return {
    get etat() { return S.etat; },
    get choix() { return S.choix; },
    get sid() { return S.sid; },
    get params() { return S.etat ? S.etat.parametres : {}; },
    async init() { S.choix = await api.choix(); return S.choix; },
    api, on, lien, configurerPlusTard, appliquer,
    E, vider, num, pct, tableau, champ, champParametre, curseur, rendreFigure,
    editeurPlaque, couleursEtiquettes, param, libelleValeur,
    NOM_ROLE, LIGNES, LEGENDES
  };
})();
