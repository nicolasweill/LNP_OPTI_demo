/* Câblage de l'interface : écran de choix du projet, puis les cinq onglets.
 * Toute la logique de calcul est côté serveur ; ce fichier ne fait que relier les contrôles à l'API.
 */
(function () {
  const $ = s => document.querySelector(s);
  const E = BAL.E, vider = BAL.vider, num = BAL.num, pct = BAL.pct;

  const ETAPES = [
    { n: 1, t: 'Informations initiales', titre: 'Les conditions et les mesures du projet',
      intro: 'Décrivez vos formulations, choisissez la métrique d’efficacité, saisissez le design de plaque et importez vos résultats Incucyte.' },
    { n: 2, t: 'Données et modèles', titre: 'Ce que le modèle sait déjà',
      intro: 'Les mesures disponibles, sur les paramètres que vous choisissez d’afficher, et la qualité de prédiction du processus gaussien.' },
    { n: 3, t: 'Nouvelle plate', titre: 'Préparer la prochaine plaque',
      intro: 'Lignée, paramètres à faire varier, et partage des 96 puits entre exploration, optimisation et contrôles.' },
    { n: 4, t: 'Proposition', titre: 'La plaque proposée',
      intro: 'Où mesurer, et pourquoi : cartes de l’espace de conception, conditions retenues et plan de pipetage.' },
    { n: 5, t: 'Retour des résultats', titre: 'Boucler l’apprentissage',
      intro: 'Déposez la plaque mesurée : le modèle se ré-ajuste et proposera une plaque différente.' }
  ];
  let courante = 1;
  const vues = new Set([1]);
  let brouillon = {};              // condition en cours de saisie (onglet 01)

  // ------------------------------------------------------------------ erreurs et attente
  function erreur(cible, message) {
    const el = $(cible);
    vider(el).appendChild(E('div', { class: 'avis erreur', texte: message }));
    el.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }
  BAL.on('erreur', m => erreur($('#ecran-app').hidden ? '#erreurs-projets' : '#erreurs', m));

  // Téléchargements : une requête en arrière-plan plutôt qu'une navigation. Suivre le lien gèle la page
  // (donc l'animation du fond) tant que le serveur calcule le fichier ; ici la page reste vivante.
  document.addEventListener('click', async e => {
    const a = e.target.closest('a[href*="/api/"]');
    if (!a || a.hasAttribute('download') || e.defaultPrevented || e.button !== 0
        || e.ctrlKey || e.metaKey || e.shiftKey) return;
    e.preventDefault();
    if (a.dataset.attente) return;                       // déjà en cours
    a.dataset.attente = '1';
    a.style.opacity = '.6';
    try {
      const r = await fetch(a.href).catch(() => { throw new Error('Le serveur de l’application ne répond pas.'); });
      if (!r.ok) {
        const j = await r.json().catch(() => ({}));
        throw new Error(j.erreur || 'HTTP ' + r.status);
      }
      const nom = /filename="?([^";]+)"?/i.exec(r.headers.get('Content-Disposition') || '');
      const url = URL.createObjectURL(await r.blob());
      const l = document.createElement('a');
      l.href = url; l.download = nom ? nom[1] : 'export.xlsx';
      document.body.appendChild(l); l.click(); l.remove();
      setTimeout(() => URL.revokeObjectURL(url), 10000);
    } catch (err) {
      erreur($('#ecran-app').hidden ? '#erreurs-projets' : '#erreurs', err.message);
    } finally {
      delete a.dataset.attente;
      a.style.opacity = '';
    }
  });
  BAL.on('occupe', ({ actif, quoi }) => {
    const o = $('#occupe');
    o.classList.toggle('cache', !actif);
    if (quoi) o.textContent = quoi + '…';
    document.querySelectorAll('button.action').forEach(b => { if (b.dataset.libre !== '1') b.disabled = actif; });
  });

  // ================================================================== écran projets
  async function listerProjets(selection) {
    const { projets } = await BAL.api.projets();
    const el = vider($('#liste-projets'));
    for (const p of projets) {
      el.appendChild(E('div', { class: 'carte projet-carte', onclick: () => ouvrirProjet(p.id) }, [
        E('div', { class: 'rangee', style: 'justify-content:space-between' }, [
          E('h3', { texte: p.nom }),
          p.defaut ? E('span', { class: 'ruban', texte: 'par défaut' }) : null
        ]),
        E('p', { texte: p.description || 'Aucune description.' }),
        E('div', { class: 'faible' }, [
          `${p.n_mesures} condition(s) mesurée(s)` +
          (p.lignees.length ? ' · lignées : ' + p.lignees.join(', ') : ' · aucune lignée') +
          (p.parametres_varies.length ? ' · varient : ' + p.parametres_varies.map(n => (BAL.param(n) || {}).libelle || n).join(', ') : '')
        ]),
        E('div', { class: 'rangee' }, [
          E('button', { class: 'action', texte: 'Ouvrir', onclick: e => { e.stopPropagation(); ouvrirProjet(p.id); } }),
          p.defaut ? null : E('button', {
            class: 'action secondaire', texte: 'Supprimer', 'data-libre': '1',
            onclick: async e => {
              e.stopPropagation();
              if (!confirm(`Supprimer définitivement le projet « ${p.nom} » et toutes ses mesures ?`)) return;
              await BAL.api.supprimerProjet(p.id);
              listerProjets();
            }
          })
        ])
      ]));
    }
    if (selection) ouvrirProjet(selection);
  }

  async function ouvrirProjet(id) {
    vider($('#erreurs-projets'));
    await BAL.api.ouvrir({ projet: id });
    $('#ecran-projets').hidden = true;
    $('#ecran-app').hidden = false;
    aller(1);
  }

  /** Le logo ramène au choix du projet ; sur cet écran, il ne fait que rafraîchir la liste. */
  $('#retour-projets').addEventListener('click', () => {
    $('#ecran-app').hidden = true;
    $('#ecran-projets').hidden = false;
    vider($('#barre-projet'));
    scrollTo({ top: 0, behavior: 'smooth' });
    listerProjets();
  });

  $('#np-creer').addEventListener('click', async () => {
    const nom = $('#np-nom').value.trim();
    if (!nom) return erreur('#erreurs-projets', 'Donnez un nom au projet.');
    const j = await BAL.api.creerProjet({ nom, description: $('#np-desc').value.trim() });
    $('#np-nom').value = $('#np-desc').value = '';
    listerProjets(j.projet.id);
  });

  // ================================================================== navigation
  function rendreFil() {
    vider($('#fil')).append(...ETAPES.map(e => E('button', {
      type: 'button', 'aria-current': e.n === courante ? 'step' : null,
      class: e.n !== courante && vues.has(e.n) ? 'faite' : null,
      onclick: () => aller(e.n)
    }, [E('span', { class: 'n', texte: '0' + e.n }), E('span', { class: 't', texte: e.t })])));
  }

  function aller(n) {
    courante = Math.max(1, Math.min(5, n));
    vues.add(courante);
    const e = ETAPES[courante - 1];
    $('#titre-etape').textContent = e.titre;
    $('#intro-etape').textContent = e.intro;
    document.querySelectorAll('.etape').forEach(s => { s.hidden = +s.dataset.etape !== courante; });
    $('#b-prec').disabled = courante === 1;
    $('#b-suiv').textContent = courante === 3 ? 'Générer la plate' : 'Étape suivante →';
    $('#b-suiv').disabled = courante === 5;
    rendreFil();
    scrollTo({ top: 0, behavior: 'smooth' });
    rendreEtape();
  }

  $('#b-prec').addEventListener('click', () => aller(courante - 1));
  $('#b-suiv').addEventListener('click', async () => {
    if (courante === 3) { await BAL.api.proposer(); aller(4); return; }
    aller(courante + 1);
  });

  // ================================================================== rendu par onglet
  function rendreEtape() {
    const etat = BAL.etat;
    if (!etat) return;
    if (courante === 1) rendre01();
    if (courante === 2) rendre02();
    if (courante === 3) rendre03();
    if (courante === 4) rendre04();
    if (courante === 5) rendre05();
  }

  BAL.on('etat', etat => {
    $('#app-surtitre').textContent = etat.projet.nom + (etat.parametres.lignee ? ' · ' + etat.parametres.lignee : '');
    vider($('#barre-projet')).appendChild(E('span', { class: 'faible', texte: etat.projet.nom }));
    rendreEtape();
  });
  // changer de langue : les textes se traduisent seuls, mais les figures sont des images à redessiner
  window.addEventListener('langue', () => { if (BAL.etat) rendreEtape(); });
  BAL.on('proposition', () => { if (courante === 4) rendre04(); });
  BAL.on('import', () => { if (courante === 5) rendre05(); });

  // ------------------------------------------------------------------ 01 · informations
  function rendre01() {
    const etat = BAL.etat, pr = etat.projet;

    // --- métrique
    const m = vider($('#choix-metrique'));
    const sel = E('select', { onchange: e => BAL.api.configurer({ metrique: e.target.value }) });
    for (const [k, v] of Object.entries(BAL.choix.metriques)) {
      sel.appendChild(E('option', { value: k, texte: v, selected: k === etat.parametres.metrique }));
    }
    m.appendChild(BAL.champ('Grandeur à maximiser', sel));

    // --- liens de téléchargement
    $('#dl-base').href = BAL.lien('/api/modele', { type: 'base' });
    $('#dl-plaque').href = BAL.lien('/api/modele', { type: 'plaque' });

    const perso = (pr.parametres_personnalises || []).length;
    $('#etat-base').textContent = pr.n_formulation_base
      ? `${pr.n_formulation_base} paramètre(s) renseigné(s)`
        + (perso ? ` · ${perso} déclaré(s) par vous` : '')
      : 'aucune formulation de base enregistrée';

    rendreClasseurs();
  }

  const KO = n => (n >= 1024 * 1024 ? (n / 1048576).toFixed(1) + ' Mo' : Math.round(n / 1024) + ' ko');
  // on coupe AVANT de remplacer le T : « à » ajoute deux caractères et décalerait la coupe
  const QUAND = s => (s || '').slice(0, 16).replace('T', ' à ');

  /** Un classeur déposé : son nom cliquable pour le retélécharger, et ce qu'il a apporté. */
  function ligneClasseur(c, actions) {
    return E('div', { class: 'fichier' }, [
      E('a', {
        class: 'fichier-nom', href: BAL.lien('/api/classeur-fichier', { id: c.id }),
        texte: c.nom, title: 'télécharger ce classeur'
      }),
      E('span', { class: 'faible', texte: detailClasseur(c) }),
      E('span', { style: 'flex:1' }),
      ...actions
    ]);
  }

  function detailClasseur(c) {
    const bouts = [KO(c.taille), QUAND(c.depose)];
    if (c.type === 'plaque') {
      if (c.lignee) bouts.unshift(c.lignee);
      if (c.n_conditions) bouts.unshift(`${c.n_conditions} conditions`);
      if (c.lot) bouts.push('lot ' + c.lot);
    } else if (c.n_renseignes) {
      bouts.unshift(`${c.n_renseignes} paramètres`);
    }
    return bouts.join(' · ');
  }

  function rendreClasseurs() {
    const tous = (BAL.etat.projet.classeurs) || [];

    // --- formulation de base : un seul fichier, remplaçable
    const base = tous.filter(c => c.type === 'base');
    const zoneBase = vider($('#fichier-base'));
    const boite = $('#boite-depot-base');
    if (base.length) {
      const c = base[base.length - 1];
      zoneBase.appendChild(ligneClasseur(c, [
        E('button', {
          class: 'action secondaire', texte: 'Remplacer', 'data-libre': '1',
          onclick: () => { boite.hidden = false; vider($('#rapport-base')); }
        })
      ]));
      boite.hidden = true;
    } else {
      boite.hidden = false;
    }

    // --- plaques : autant qu'on veut
    // Un seul point d'entrée à la fois : tant qu'aucune plaque n'est là, la zone de dépôt est
    // visible et le bouton inutile ; ensuite c'est l'inverse, pour ne pas encombrer la liste.
    const plaques = tous.filter(c => c.type === 'plaque');
    const liste = vider($('#liste-plaques'));
    $('#depot-plaque').hidden = plaques.length > 0;
    $('#ajouter-plaque').hidden = plaques.length === 0;
    if (!plaques.length) return;
    liste.appendChild(E('div', { class: 'etiquette', texte: `${plaques.length} plaque(s) importée(s)` }));
    for (const c of plaques) {
      liste.appendChild(ligneClasseur(c, [
        E('button', {
          class: 'action secondaire', texte: 'Retirer', 'data-libre': '1',
          onclick: async () => {
            if (!confirm(`Retirer « ${c.nom} » ? Les ${c.n_conditions || ''} conditions qu’il a `
                       + 'apportées seront effacées du projet.')) return;
            const j = await BAL.api.supprimerClasseur(c.id);
            BAL.appliquer(j);
            // le compte rendu du dernier import ne décrit plus rien : on le retire
            vider($('#rapport-plaque'));
            vider($('#rapport-base'));
          }
        })
      ]));
    }
  }

  /** Dépôt d'un modèle rempli : validation d'abord, enregistrement ensuite. */
  function brancherModele({ zone, rapport, chemin, q, resume, multiple = false }) {
    const zoneEl = $(zone), rapportEl = $(rapport);
    const invite = zoneEl.lastChild.textContent;
    let examines = [];                       // [{ fichier, rapport }] en attente d'enregistrement

    async function envoyer(fichier, valider) {
      const r = await BAL.api.deposer(chemin, fichier, {
        nom: fichier.name, ...q(), ...(valider ? { valider: 1, apercu: 1 } : {})
      });
      if (r.etat) BAL.appliquer(r);
      return r;
    }

    /** Une ligne de compte rendu par classeur : ce qui a été lu, ou ce qui cloche. */
    function bloc({ fichier, rapport: r }, enregistre) {
      const sortie = [];
      sortie.push(E('div', {
        class: 'avis ' + (r.valide ? 'ok' : 'erreur'),
        texte: (r.valide ? (enregistre ? '✓ Enregistré — ' : '✓ Valide — ') : '✕ Refusé — ')
          + fichier.name + (r.valide ? ' · ' + resume(r) : '')
      }));
      for (const e of (r.erreurs || [])) sortie.push(E('div', { class: 'avis erreur', texte: e }));
      for (const a of (r.avertissements || [])) sortie.push(E('div', { class: 'avis attention', texte: a }));
      if ((r.nouveaux || []).length) {
        sortie.push(E('div', {
          class: 'avis attention',
          texte: 'Nouveaux paramètres déclarés : '
            + r.nouveaux.map(n => n.libelle + (n.unite ? ' (' + n.unite + ')' : '')).join(', ')
            + '. Ils deviendront optimisables dès qu’une plaque les fera varier.'
        }));
      }
      return sortie;
    }

    function montrer(enregistre) {
      vider(rapportEl);
      for (const item of examines) for (const el of bloc(item, enregistre)) rapportEl.appendChild(el);
      const valides = examines.filter(i => i.rapport.valide);
      if (!valides.length) {
        rapportEl.appendChild(E('div', { class: 'faible', texte: 'Corrigez le classeur puis redéposez-le.' }));
        return;
      }
      if (enregistre) {
        zoneEl.lastChild.textContent = invite;
        zoneEl.hidden = multiple;            // pour les plaques, on repasse par le bouton d'ajout
        examines = [];
        return;
      }
      rapportEl.appendChild(E('div', { class: 'rangee' }, [
        E('button', {
          class: 'action',
          texte: valides.length > 1
            ? `Enregistrer les ${valides.length} classeurs dans le projet`
            : 'Enregistrer dans le projet',
          onclick: async () => {
            for (const item of valides) item.rapport = await envoyer(item.fichier, false);
            examines = valides;
            montrer(true);
          }
        }),
        E('button', {
          class: 'action secondaire', texte: 'Annuler', 'data-libre': '1',
          onclick: () => {
            examines = [];
            vider(rapportEl);
            zoneEl.lastChild.textContent = invite;
            zoneEl.hidden = multiple;
          }
        })
      ]));
    }

    const poser = async liste => {
      const fichiers = [...(liste || [])].slice(0, multiple ? 20 : 1);
      if (!fichiers.length) return;
      zoneEl.lastChild.textContent = fichiers.map(f => f.name).join(', ');
      vider(rapportEl).appendChild(E('span', {
        class: 'chargement',
        texte: fichiers.length > 1 ? `vérification de ${fichiers.length} classeurs…`
                                   : 'vérification du classeur…'
      }));
      examines = [];
      for (const fichier of fichiers) {
        examines.push({ fichier, rapport: await envoyer(fichier, true) });
      }
      montrer(false);
    };

    zoneEl.addEventListener('dragover', e => { e.preventDefault(); zoneEl.classList.add('survol'); });
    zoneEl.addEventListener('dragleave', () => zoneEl.classList.remove('survol'));
    zoneEl.addEventListener('drop', e => {
      e.preventDefault(); zoneEl.classList.remove('survol'); poser(e.dataTransfer.files);
    });
    zoneEl.querySelector('input').addEventListener('change', e => { poser(e.target.files); e.target.value = ''; });
    return { zoneEl, reinitialiser: () => { zoneEl.lastChild.textContent = invite; } };
  }

  // ------------------------------------------------------------------ 02 · données et modèles
  //: réglages de la planche de l'onglet 02 ; purement local, le serveur n'en garde rien
  let vue = null;

  /** Redessine la planche sans rien ré-ajuster côté modèle. */
  function majPlanche() {
    const q = { lignee: vue.lignee };
    vue.colonnes.forEach((c, k) => {
      for (const cle of ['fixe', 'valeur', 'x', 'y']) {
        if (c[cle]) q[`c${k + 1}_${cle}`] = c[cle];
      }
    });
    BAL.rendreFigure($('#f-mesures'), 'mesures', { q });
  }

  /** Un menu nu, sans libellé empilé : c'est ce qui garde la barre sur une ligne. */
  function menu(valeur, options, surChangement, { vide = null, titre = '' } = {}) {
    const s = E('select', { title: titre, onchange: e => surChangement(e.target.value || null) });
    if (vide) s.appendChild(E('option', { value: '', texte: vide, selected: !valeur }));
    for (const o of options) {
      s.appendChild(E('option', { value: o.v, texte: o.l, selected: String(o.v) === String(valeur) }));
    }
    return s;
  }

  function rendre02() {
    const etat = BAL.etat;
    const affichables = (etat.axes_possibles_affichage || []).filter(a => a.utilisable);
    const parNom = Object.fromEntries(affichables.map(a => [a.nom, a]));
    const numeriques = affichables.filter(a => (BAL.param(a.nom) || {}).numerique);

    // l'état local suit le projet : on le reconstruit si la lignée ou les paramètres ont changé
    const signature = etat.lignee_affichage + '|' + affichables.map(a => a.nom).join(',');
    if (!vue || vue.signature !== signature) {
      vue = {
        signature, lignee: etat.lignee_affichage,
        colonnes: (etat.colonnes_affichage || []).map(c => ({ ...c }))
      };
    }

    // Une ligne par réglage : la lignée, puis une colonne de la planche. Trois lignes courtes
    // tiennent moins de place que neuf menus qui débordent.
    const barre = vider($('#controles-mesures'));
    const groupe = (titre, ...enfants) =>
      E('span', { class: 'groupe' }, [E('b', { texte: titre }), ...enfants].filter(Boolean));
    const ligne = (...enfants) => {
      const l = E('div', { class: 'ligne' }, enfants.filter(Boolean));
      barre.appendChild(l);
      return l;
    };

    const lignees = [{ v: 'toutes', l: 'toutes lignées' }, ...etat.lignees.map(l => ({ v: l, l }))];
    ligne(groupe('Mesures', menu(etat.lignee_affichage, lignees, async v => {
      await BAL.api.configurer({ lignee_affichage: v });
      vue = null;                            // les paramètres disponibles changent avec la lignée
      rendre02();
    }, { titre: `Lignée affichée — ${etat.n_conditions_affichage} conditions` })),
      E('span', { class: 'faible compte', texte: `${etat.n_conditions_affichage} conditions` }));

    const optParam = l => l.map(a => ({ v: a.nom, l: a.libelle }));
    vue.colonnes.forEach((c, k) => {
      const maj = () => { rendre02(); majPlanche(); };
      const valeurs = c.fixe && parNom[c.fixe]
        ? parNom[c.fixe].valeurs.map(v => ({ v: String(v), l: BAL.libelleValeur(c.fixe, v) }))
        : [];
      ligne(
        groupe(`Col. ${k + 1}`,
          menu(c.fixe, optParam(affichables), v => { c.fixe = v; c.valeur = null; maj(); },
               { vide: 'rien de fixe', titre: 'Variable fixe, affichée dans le titre' }),
          c.fixe ? E('span', { texte: ':' }) : null,
          c.fixe ? menu(c.valeur, valeurs, v => { c.valeur = v; maj(); },
                        { vide: 'toutes', titre: 'Valeur retenue' }) : null),
        groupe('x', menu(c.x, optParam(numeriques), v => { c.x = v; maj(); },
                         { titre: 'Axe des abscisses' })),
        groupe('y', menu(c.y, optParam(numeriques), v => { c.y = v; maj(); },
                         { vide: 'aucun', titre: 'Axe des ordonnées' }))
      );
    });

    // --- qualité du modèle : un modèle par lignée, le menu choisit celle qu'on regarde
    // (c'est la même lignée que celle de l'onglet 03 : un seul modèle est actif à la fois)
    const choixModele = $('#choix-lignee-modele');
    vider(choixModele);
    if ((etat.lignees || []).length) {
      const modelesDispo = (etat.modeles || []).filter(m => m.disponible);
      const indispo = (etat.modeles || []).filter(m => !m.disponible);
      choixModele.appendChild(E('div', { class: 'rangee-compacte' }, [
        E('span', { class: 'groupe compact' }, [
          E('b', { texte: 'Lignée' }),
          menu(etat.parametres.lignee, etat.lignees.map(l => ({ v: l, l })),
            v => { if (v) BAL.api.configurer({ lignee: v }); }, { titre: 'Lignée dont on évalue le modèle' })
        ]),
        modelesDispo.length ? E('span', { class: 'groupe compact' }, [
          E('b', { texte: 'Modèle' }),
          menu(etat.modele_evaluation, modelesDispo.map(m => ({ v: m.nom, l: m.court })),
            v => { if (v) BAL.api.configurer({ modele_evaluation: v }); },
            { titre: modelesDispo.map(m => m.libelle + ' — ' + m.description).join('\n') })
        ]) : null
      ].filter(Boolean)));
      if (indispo.length) {
        choixModele.appendChild(E('div', {
          class: 'faible', style: 'margin-top:4px',
          texte: 'Modèles de la littérature indisponibles pour ce projet : ' + (indispo[0].raison || '')
        }));
      }
    }
    if (etat.erreur_modele) {
      choixModele.appendChild(E('div', { class: 'avis attention', texte: etat.erreur_modele }));
    }
    const resume = $('#resume-modele');
    if (!etat.pret) {
      resume.textContent = etat.message || '';
      vider($('#validation'));
      vider($('#hyper'));
      vider($('#f-diagnostic'));
      if (etat.n_conditions_affichage) majPlanche();
      return;
    }
    const q2 = Object.fromEntries((etat.validation || []).map(v => [v.grandeur, v.Q2_LOO]));
    const modeleEval = (etat.modeles || []).find(m => m.nom === etat.modele_evaluation) || {};
    resume.textContent = `${etat.parametres.lignee} · ${modeleEval.court || ''} · ${etat.n_conditions} conditions · `
      + `Q² ${num(q2.TE, 2)} (TE) et ${num(q2.tox, 2)} (toxicité)`;

    vider($('#validation')).appendChild(BAL.tableau([
      { titre: 'grandeur', gauche: true, valeur: l => l.grandeur === 'TE' ? 'efficacité de transfection' : 'toxicité' },
      { titre: 'Q² LOO', valeur: l => num(l.Q2_LOO, 3) },
      { titre: 'MAE LOO', valeur: l => num(l.MAE_LOO, 3) },
      { titre: 'couverture 90 %', valeur: l => pct(l.couverture_90) },
      { titre: '|z| moyen', valeur: l => num(l.z_moyen_abs, 2) }
    ], etat.validation));

    const h = etat.hyperparametres || {};
    const cles = Object.keys(h.TE || {});
    vider($('#hyper')).appendChild(BAL.tableau([
      { titre: 'grandeur', cle: 'grandeur', gauche: true },
      ...cles.map(k => ({ titre: k.replace(/^longueur_/, 'ℓ '), valeur: l => num(l[k], 2) }))
    ], Object.entries(h).map(([g, d]) => ({ grandeur: g, ...d }))));
    // modèles de la littérature : confiance accordée au modèle global, avant et après les mesures
    const hg = etat.hyperparametres_global || {};
    const pente = Object.keys(hg).find(k => k.startsWith('pente_global_a_priori'));
    if (pente) {
      const post = Object.keys(hg).find(k => k.startsWith('pente_global_a_posteriori'));
      $('#hyper').appendChild(E('div', {
        class: 'faible', style: 'margin-top:6px',
        texte: `Pente du modèle global (log10 par écart-type de la littérature) : a priori ${num(hg[pente], 2)}, `
          + `après les mesures ${num(hg[post], 2)} ± ${num(hg.pente_sd_a_posteriori, 2)}.`
      }));
    }

    majPlanche();
    // la figure de diagnostic ne se rend que si le volet est ouvert : elle coûte cher
    const details = $('#details-modele');
    if (details.open) BAL.rendreFigure($('#f-diagnostic'), 'diagnostic');
  }

  $('#details-modele').addEventListener('toggle', () => {
    if ($('#details-modele').open && BAL.etat && BAL.etat.pret
        && !$('#f-diagnostic').querySelector('img')) {
      BAL.rendreFigure($('#f-diagnostic'), 'diagnostic');
    }
  });

  // ------------------------------------------------------------------ 03 · nouvelle plate
  // Un donut pour choisir la part de chaque famille de puits (exploration, optimisation, contrôles),
  // quatre scénarios de départ, un aperçu de la plaque, et les réglages fins repliés. Le donut écrit
  // dans les mêmes champs que les anciens curseurs (poids_exploration / optimisation / controles).
  const N3 = { drag: null, differe: false, ouvert: false, extra: 0 };
  const COUL = { e: '#4FD6E4', o: '#8F7CFF', c: '#F2B84B' };
  const SCENARIOS = [
    ['Équilibré', 'Réglage par défaut du projet', 40, 35, 25],
    ['Explorer', 'Cartographier l’espace d’abord', 60, 25, 15],
    ['Affiner', 'Pousser les meilleures conditions', 20, 60, 20],
    ['Prudent', 'Plus de références par plaque', 30, 30, 40]
  ];
  const CX = 160, CY = 160, RAYON = 120;                       // géométrie du donut (viewBox 320 × 320)

  /** Arrondi de Python (moitié vers le pair) : les compteurs doivent tomber sur ceux du serveur. */
  function arrondiPair(x) {
    const r = Math.round(x);
    return (Math.abs(x % 1) === 0.5 && r % 2 !== 0) ? r - 1 : r;
  }

  /** Les trois parts en points de pourcentage (multiples de 5, somme 100), d'après les poids du projet. */
  function partsDe(p) {
    const s = (p.poids_exploration + p.poids_optimisation + p.poids_controles) || 1;
    const e = Math.min(100, Math.round(100 * p.poids_exploration / s / 5) * 5);
    const fin = Math.min(100, Math.round(100 * (p.poids_exploration + p.poids_optimisation) / s / 5) * 5);
    return { e, o: Math.max(0, fin - e) };
  }

  /** Même calcul que ConfigPlaque.repartition (bo_config.py) : puits de contrôle, conditions, vides. */
  function repartition(p, e, o) {
    const NP = 96, w = Math.max(e + o + (100 - e - o), 1e-9);
    let nCtrl = (p.n_controles !== null && p.n_controles !== undefined && p.n_controles !== '')
      ? Number(p.n_controles) : arrondiPair(NP * (100 - e - o) / w);
    nCtrl = Math.max(0, Math.min(nCtrl, NP));
    const reps = Math.max(1, p.n_replicats_puits || 1), libres = NP - nCtrl;
    const nCond = Math.floor(libres / reps);
    const partExpl = (e + o) > 0 ? e / (e + o) : 0;
    const nExpl = arrondiPair(nCond * partExpl);
    return { controles: nCtrl, conditions: nCond, exploration: nExpl, optimisation: nCond - nExpl,
             vides: libres - nCond * reps, reps };
  }

  const pointDonut = f => { const t = f * 2 * Math.PI - Math.PI / 2; return [CX + RAYON * Math.cos(t), CY + RAYON * Math.sin(t)]; };
  function arcDonut(a, b) {
    if (b - a <= 0.0005) return '';
    if (b - a >= 0.9995) b = a + 0.9995;
    const p = pointDonut(a), q = pointDonut(b);
    return `M ${p[0].toFixed(2)} ${p[1].toFixed(2)} A ${RAYON} ${RAYON} 0 ${(b - a) > 0.5 ? 1 : 0} 1 ${q[0].toFixed(2)} ${q[1].toFixed(2)}`;
  }
  const SVGNS = 'http://www.w3.org/2000/svg';
  const svg = (nom, attrs = {}, enfants = []) => {
    const n = document.createElementNS(SVGNS, nom);
    for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
    for (const e of [].concat(enfants)) if (e) n.appendChild(e);
    return n;
  };

  function rendre03() {
    if (N3.drag) { N3.differe = true; return; }                // on ne reconstruit pas l'écran sous le doigt
    N3.differe = false;
    const etat = BAL.etat, p = etat.parametres;
    const racine = vider($('#n3'));
    const part = partsDe(p);
    let wE = part.e, wO = part.o;                              // l'état vivant du donut (les poids sont écrits au fil de l'eau)

    // ---- scénarios
    const boutonsScenario = SCENARIOS.map(([nom, sous, e, o, c], i) => E('button', {
      type: 'button', class: 'n3-sc', 'data-i': i,
      onclick: () => { wE = e; wO = o; maj(true); }
    }, [
      E('span', { class: 'n3-sc-nom', texte: nom }), E('span', { class: 'n3-sc-sous', texte: sous }),
      E('span', { class: 'n3-sc-barre' }, [['e', e], ['o', o], ['c', c]].map(([k, v]) =>
        E('span', { style: `background:${COUL[k]};width:${v}%` })))
    ]));

    // ---- donut
    const arcE = svg('path', { fill: 'none', stroke: COUL.e, 'stroke-width': 36 });
    const arcO = svg('path', { fill: 'none', stroke: COUL.o, 'stroke-width': 36 });
    const arcC = svg('path', { fill: 'none', stroke: COUL.c, 'stroke-width': 36 });
    const poignee = (id, label) => svg('circle', {
      r: 13, fill: '#FFFFFF', stroke: '#070B1A', 'stroke-width': 4, class: 'n3-poignee', tabindex: 0,
      role: 'slider', 'aria-label': label, 'aria-valuemin': 0, 'aria-valuemax': 100, 'data-p': id
    });
    const h1 = poignee('EO', 'Fin de la part d’exploration'), h2 = poignee('OC', 'Fin de la part d’optimisation');
    const donut = svg('svg', { viewBox: '0 0 320 320', width: 340, height: 340, class: 'n3-donut', role: 'group' }, [
      svg('circle', { cx: 160, cy: 160, r: 120, fill: 'none', stroke: '#18224A', 'stroke-width': 36 }),
      arcE, arcO, arcC, h1, h2
    ]);
    const t96 = svg('text', { x: 160, y: 158, 'text-anchor': 'middle', 'font-size': 52, 'font-weight': 500, fill: '#EAF4FF', class: 'n3-96' });
    t96.textContent = '96';
    const tPuits = svg('text', { x: 160, y: 186, 'text-anchor': 'middle', 'font-size': 14, fill: '#9FB6D6' });
    tPuits.textContent = 'puits';
    donut.append(t96, tPuits);

    const fraction = ev => {
      const r = donut.getBoundingClientRect();
      const dx = ev.clientX - (r.left + r.width / 2), dy = ev.clientY - (r.top + r.height / 2);
      let f = Math.atan2(dx, -dy) / (2 * Math.PI); if (f < 0) f += 1;
      return { f, d: Math.hypot(dx, dy) / (r.width / 2) };
    };
    /** Déplace une poignée. EO : exploration et optimisation changent, les contrôles restent ; OC : l'inverse. */
    function deplacer(laquelle, f) {
      const B = wE + wO;
      let s = Math.round(f * 20) * 5;
      if (laquelle === 'EO') { if (s > B) s = (B < 50 && s >= 90) ? 0 : B; wE = s; wO = B - s; }
      else { if (s < wE) s = (B > 50 && s <= 10) ? 100 : wE; wO = s - wE; }
      maj(true);
    }
    donut.addEventListener('pointerdown', ev => {
      const g = fraction(ev);
      if (g.d < 0.45 || g.d > 1.05) return;
      const pc = g.f * 100, dist = (a, b) => { const x = Math.abs(a - b); return Math.min(x, 100 - x); };
      N3.drag = dist(pc, wE) <= dist(pc, wE + wO) ? 'EO' : 'OC';
      try { donut.setPointerCapture(ev.pointerId); } catch (x) { /* navigateur sans capture */ }
      deplacer(N3.drag, g.f);
    });
    donut.addEventListener('pointermove', ev => { if (N3.drag) deplacer(N3.drag, fraction(ev).f); });
    const finDrag = () => { N3.drag = null; if (N3.differe) rendre03(); };
    donut.addEventListener('pointerup', finDrag);
    donut.addEventListener('pointercancel', finDrag);
    // clavier : flèches = ±5 points sur la poignée focalisée
    donut.addEventListener('keydown', ev => {
      const pas = { ArrowRight: 5, ArrowUp: 5, ArrowLeft: -5, ArrowDown: -5 }[ev.key];
      const cible = ev.target.getAttribute && ev.target.getAttribute('data-p');
      if (pas === undefined || !cible) return;
      ev.preventDefault();
      if (cible === 'EO') { const nE = Math.max(0, Math.min(wE + wO, wE + pas)); wO += wE - nE; wE = nE; }
      else { const nO = Math.max(0, Math.min(100 - wE, wO + pas)); wO = nO; }
      maj(true);
    });

    // ---- lignée et paramètres à varier
    const boutonsLignee = (etat.lignees || []).map(l => E('button', {
      type: 'button', class: 'n3-lig', 'aria-pressed': String(l === p.lignee), 'data-libre': '1',
      texte: l, onclick: () => { if (l !== p.lignee) BAL.api.configurer({ lignee: l }); }
    }));
    const dispo = (etat.axes_possibles || []).filter(a => a.utilisable || (a.utilisable_litterature && etat.litterature_possible));
    const libelleAxe = a => ((BAL.param(a.nom) || {}).libelle || a.nom)
      + (a.utilisable ? ` (${a.n_valeurs} valeurs)` : ' (littérature)');
    const choisis = (etat.axes || []).filter(n => dispo.some(a => a.nom === n));
    const nListes = Math.min(Math.max(3, choisis.length + N3.extra, 1), Math.max(dispo.length, 1));
    const listes = [];
    const lireAxes = () => [...new Set(listes.map(s => s.value).filter(Boolean))];
    for (let i = 0; i < nListes; i++) {
      const pris = choisis.filter((n, j) => j !== i);
      const s = E('select', { 'data-param': i, onchange: () => {
        const axes = lireAxes();
        N3.extra = Math.max(0, N3.extra - 1);
        BAL.api.configurer({ axes: axes.length ? axes : choisis.slice(0, 1) });
      } });
      if (i > 0) s.appendChild(E('option', { value: '', texte: '— Aucun —' }));
      for (const a of dispo.filter(a => !pris.includes(a.nom))) {
        s.appendChild(E('option', { value: a.nom, texte: libelleAxe(a), selected: a.nom === choisis[i] }));
      }
      listes.push(s);
    }
    const champsListes = listes.map((s, i) => E('label', { class: 'n3-liste' }, [
      E('span', { texte: i === 0 ? 'Paramètre 1' : `Paramètre ${i + 1} (facultatif)` }), s]));
    const peutAjouter = nListes < dispo.length;
    const indispo = (etat.axes_possibles || []).filter(a => !a.utilisable && a.n_valeurs === 1
      && !(a.utilisable_litterature && etat.litterature_possible));

    // ---- aperçu de la plaque, légende, compteurs
    const plan = E('div', { class: 'n3-plan', role: 'img' });
    const desc = E('div', { class: 'faible' });
    const tuiles = E('div', { class: 'n3-tuiles' });
    const legende = E('div', { class: 'n3-legende' }, [
      ['plein', COUL.e, 'Exploration'], ['plein', COUL.o, 'Optimisation'], ['anneau', COUL.c, 'Contrôle'], ['vide', '#5A6A9C', 'Vide']
    ].map(([type, couleur, texte]) => E('span', {}, [E('i', { class: 'n3-pt ' + type, style: `--c:${couleur}` }), texte])));

    // ---- réglages avancés
    const modeles = (etat.modeles || []).filter(m => m.disponible);
    const selModele = E('select', { onchange: ev => BAL.api.configurer({ modele_plaque: ev.target.value }) }, [
      E('option', { value: 'auto', texte: 'Auto (le meilleur modèle)', selected: etat.modele_plaque === 'auto' }),
      ...modeles.map(m => E('option', { value: m.nom, texte: m.libelle, selected: etat.modele_plaque === m.nom }))
    ]);
    const choisiModele = modeles.find(m => m.nom === etat.modele_plaque);
    const aideModele = etat.modele_plaque === 'auto'
      ? 'Auto compare les modèles disponibles sur le Q² LOO de l’efficacité de transfection et retient le meilleur '
        + '(le modèle local à égalité). Le choix est fait à la génération de la plate.'
      : (choisiModele ? choisiModele.description : '');
    const horsLitterature = (etat.modeles || []).find(m => !m.disponible);

    const pas = (label, cle, v, min, max, aria) => E('div', { class: 'n3-pas' }, [
      E('span', { class: 'n3-eyebrow', texte: label }),
      E('div', { class: 'n3-pas-ligne' }, [
        E('button', { type: 'button', 'aria-label': `Moins de ${aria}`, 'data-libre': '1', texte: '−',
          disabled: v <= min, onclick: () => BAL.api.configurer({ [cle]: Math.max(min, v - 1) }) }),
        E('span', { class: 'n3-pas-val', texte: String(v) }),
        E('button', { type: 'button', 'aria-label': `Plus de ${aria}`, 'data-libre': '1', texte: '+',
          disabled: v >= max, onclick: () => BAL.api.configurer({ [cle]: Math.min(max, v + 1) }) })
      ])
    ]);
    const choixDispo = (cle, texte) => E('button', {
      type: 'button', class: 'n3-lig', 'aria-pressed': String(p.disposition === cle), 'data-libre': '1',
      texte: texte + (p.disposition === cle ? ' ✓' : ''), onclick: () => BAL.api.configurer({ disposition: cle })
    });
    const resume = E('div', { class: 'faible' });
    const boutonAvance = E('button', { type: 'button', class: 'action secondaire', 'data-libre': '1',
      'aria-expanded': String(N3.ouvert), onclick: () => {
        N3.ouvert = !N3.ouvert;
        avance.hidden = !N3.ouvert;
        boutonAvance.setAttribute('aria-expanded', String(N3.ouvert));
        boutonAvance.textContent = N3.ouvert ? 'Masquer les réglages avancés' : 'Afficher les réglages avancés';
      }, texte: N3.ouvert ? 'Masquer les réglages avancés' : 'Afficher les réglages avancés' });
    const avance = E('div', { class: 'n3-avance', hidden: !N3.ouvert }, [
      E('div', { class: 'n3-avance-col' }, [
        BAL.champ('Modèle de la plate', selModele, aideModele),
        horsLitterature ? E('div', { class: 'faible', texte: 'Modèles de la littérature indisponibles : ' + (horsLitterature.raison || '') }) : null,
        E('div', { class: 'n3-pas-groupe' }, [
          pas('Réplicats par condition', 'n_replicats_puits', p.n_replicats_puits, 1, 8, 'réplicats'),
          pas('Re-productions de lot', 'n_replications_lot', p.n_replications_lot, 0, 12, 're-productions')
        ]),
        E('div', { class: 'faible', texte: 'Les re-productions de lot re-testent une bonne condition déjà mesurée avec une nouvelle production : c’est la seule façon de réduire le bruit de lot.' }),
        E('div', { class: 'n3-pas-groupe' }, [
          E('div', { class: 'n3-pas' }, [E('span', { class: 'n3-eyebrow', texte: 'Disposition des puits' }),
            E('div', { class: 'rangee', style: 'gap:8px' }, [choixDispo('randomisee', 'Randomisée'), choixDispo('blocs', 'Blocs')])]),
          BAL.champ('Puits de contrôle', E('input', { type: 'number', min: 0, max: 96, step: 1,
            value: p.n_controles === null || p.n_controles === undefined ? '' : p.n_controles,
            onchange: ev => BAL.api.configurer({ n_controles: ev.target.value === '' ? null : parseInt(ev.target.value, 10) }) }),
            'vide = selon le poids'),
          BAL.champ('Graine aléatoire', E('input', { type: 'number', min: 0, max: 9999, step: 1, value: p.graine,
            onchange: ev => BAL.api.configurer({ graine: ev.target.value === '' ? null : parseInt(ev.target.value, 10) }) }))
        ])
      ]),
      E('div', { class: 'n3-avance-col' }, [
        E('div', { class: 'n3-eyebrow', texte: 'Hypothèses de bruit' }),
        BAL.curseur('Seuil de toxicité admis', p.seuil_tox, {
          min: 0, max: .8, pas: .05, format: v => v.toFixed(2),
          surChangement: v => BAL.configurerPlusTard({ seuil_tox: v }) }),
        BAL.curseur('Écart-type de lot supposé (log10)', p.sd_lot, {
          min: .02, max: .5, pas: .01, format: v => v.toFixed(2),
          surChangement: v => BAL.configurerPlusTard({ sd_lot: v }) }),
        E('div', { class: 'faible', texte: 'Variation attendue entre deux productions identiques. C’est l’hypothèse la plus '
          + 'lourde du modèle : elle dit quelle part de l’écart entre conditions est du bruit. '
          + 'Trop haute, le modèle conclut que rien ne varie ; trop basse, il prend le bruit pour '
          + 'du signal. 0,22 est la valeur par défaut déterminée avec de premières données de test.' })
      ])
    ]);

    racine.append(
      E('div', { class: 'n3-bloc' }, [
        E('div', { class: 'n3-eyebrow', texte: 'Partir d’un scénario' }),
        E('div', { class: 'n3-scenarios' }, boutonsScenario)
      ]),
      E('div', { class: 'n3-cols' }, [
        E('div', { class: 'carte n3-gauche' }, [
          E('div', { class: 'n3-titre' }, [E('h2', { texte: 'Ajuster la répartition' }),
            E('div', { class: 'faible', texte: 'Faites glisser les poignées blanches pour vous éloigner du scénario, ou utilisez les flèches du clavier.' })]),
          donut,
          E('div', { class: 'n3-sep' }, [
            E('div', { class: 'n3-bloc' }, [E('div', { class: 'n3-eyebrow', texte: 'Lignée cellulaire' }),
              E('div', { class: 'rangee', role: 'group', style: 'gap:8px' }, boutonsLignee.length ? boutonsLignee
                : [E('span', { class: 'faible', texte: 'aucune lignée mesurée' })]),
              E('div', { class: 'faible', texte: 'Un modèle est ajusté par lignée : les mesures des autres lignées ne sont pas mélangées.' })]),
            E('div', { class: 'n3-bloc' }, [E('div', { class: 'n3-eyebrow', texte: 'Paramètres à varier' }),
              dispo.length ? E('div', { class: 'n3-listes' }, champsListes)
                : E('div', { class: 'avis attention', texte: 'Aucun paramètre ne varie dans les mesures de cette lignée : le modèle n’a aucun axe sur lequel apprendre.' }),
              peutAjouter ? E('button', { type: 'button', class: 'action secondaire', 'data-libre': '1',
                texte: 'Ajouter un paramètre', onclick: () => { N3.extra += 1; rendre03(); } }) : null,
              indispo.length ? E('div', { class: 'faible',
                texte: 'Pas encore optimisables (une seule valeur mesurée) : '
                  + indispo.map(a => ((BAL.param(a.nom) || {}).libelle || a.nom)).join(', ')
                  + '. Ils le deviendront dès qu’une plaque les fera varier.' }) : null])
          ])
        ]),
        E('div', { class: 'carte n3-droite' }, [
          E('div', { class: 'n3-titre' }, [E('h2', { texte: 'À quoi ressemble cette plaque' }), desc]),
          plan, legende,
          E('div', { class: 'faible', texte: 'Aperçu indicatif : l’implantation réelle des puits est générée à l’étape 04.' }),
          tuiles
        ])
      ]),
      E('div', { class: 'carte' }, [
        E('div', { class: 'entre', style: 'align-items:center' }, [
          E('div', { class: 'n3-titre' }, [E('h2', { texte: 'Réglages avancés' }), resume]), boutonAvance]),
        avance
      ])
    );

    /** Redessine tout ce qui dépend du donut ; ecrire : envoie les poids au serveur (avec délai). */
    function maj(ecrire) {
      const wC = 100 - wE - wO, r = repartition(p, wE, wO);
      arcE.setAttribute('d', arcDonut(0, wE / 100));
      arcO.setAttribute('d', arcDonut(wE / 100, (wE + wO) / 100));
      arcC.setAttribute('d', arcDonut((wE + wO) / 100, 1));
      const a = pointDonut(wE / 100), b = pointDonut((wE + wO) / 100);
      h1.setAttribute('cx', a[0]); h1.setAttribute('cy', a[1]); h2.setAttribute('cx', b[0]); h2.setAttribute('cy', b[1]);
      const texteParts = `Exploration ${wE} %, optimisation ${wO} %, contrôles ${wC} %`;
      donut.setAttribute('aria-label', 'Répartition des 96 puits : ' + texteParts + '.');
      h1.setAttribute('aria-valuenow', wE); h1.setAttribute('aria-valuetext', texteParts);
      h2.setAttribute('aria-valuenow', wE + wO); h2.setAttribute('aria-valuetext', texteParts);
      boutonsScenario.forEach((bt, i) => {
        const [nom, , e, o] = SCENARIOS[i], actif = e === wE && o === wO;
        bt.setAttribute('aria-pressed', String(actif));
        bt.firstChild.textContent = nom + (actif ? ' ✓' : '');
      });
      desc.textContent = `${r.conditions} conditions × ${r.reps} réplicats, plus ${r.controles} puits de contrôle.`;
      // le plan : contrôles, optimisation, exploration, vides ; mélange à graine fixe si « randomisée »
      const cats = [];
      for (let i = 0; i < r.controles; i++) cats.push('c');
      for (let i = 0; i < r.optimisation * r.reps; i++) cats.push('o');
      for (let i = 0; i < r.exploration * r.reps; i++) cats.push('e');
      for (let i = 0; i < r.vides; i++) cats.push('x');
      if (p.disposition !== 'blocs') {
        let graine = 7;
        for (let i = cats.length - 1; i > 0; i--) {
          graine = (graine * 1103515245 + 12345) % 2147483648;
          const j = graine % (i + 1); [cats[i], cats[j]] = [cats[j], cats[i]];
        }
      }
      vider(plan);
      plan.appendChild(E('div', { class: 'n3-lab' }));
      for (let k = 1; k <= 12; k++) plan.appendChild(E('div', { class: 'n3-lab', texte: String(k) }));
      for (let i = 0; i < 8; i++) {
        plan.appendChild(E('div', { class: 'n3-lab', texte: 'ABCDEFGH'[i] }));
        for (let k = 0; k < 12; k++) plan.appendChild(E('div', { class: 'n3-puits ' + (cats[i * 12 + k] || 'x') }));
      }
      plan.setAttribute('aria-label', `Aperçu des 96 puits : ${r.controles} contrôles, ${r.optimisation} × ${r.reps} puits d’optimisation, ${r.exploration} × ${r.reps} puits d’exploration, ${r.vides} vides`);
      vider(tuiles).append(...[['Puits', 96], ['Contrôles', r.controles], ['Conditions', r.conditions],
        ['Optimisation', r.optimisation], ['Exploration', r.exploration], ['Puits vides', r.vides]].map(([l, v]) =>
        E('div', { class: 'n3-tuile' }, [E('div', { class: 'n3-eyebrow', texte: l }), E('div', { class: 'n3-tuile-v', texte: String(v) })])));
      const nom = etat.modele_plaque === 'auto' ? 'Modèle auto'
        : 'Modèle : ' + ((etat.modeles || []).find(m => m.nom === etat.modele_plaque) || {}).court;
      resume.textContent = `${p.lignee} · ${nom} · ${choisis.length} paramètre(s) à varier · ${r.reps} réplicats`;
      if (ecrire) BAL.configurerPlusTard({ poids_exploration: wE / 100, poids_optimisation: wO / 100, poids_controles: wC / 100 });
    }
    maj(false);
  }

  // ------------------------------------------------------------------ 04 · proposition
  function rendre04() {
    const etat = BAL.etat, prop = etat.propositions || [];
    vider($('#avertissements')).append(...(etat.avertissements || []).map(t =>
      E('div', { class: 'avis attention', texte: t })));

    $('#l-plan').href = BAL.lien('/api/plan');
    $('#l-demo').href = BAL.lien('/api/demo', { graine: 7 });

    if (!prop.length) {
      vider($('#propositions')).appendChild(E('div', { class: 'faible', texte: 'Aucune plaque générée : revenez à l’étape 03.' }));
      vider($('#f-cartes'));
      vider($('#f-plaque'));
      return;
    }
    const utilise = (etat.modeles || []).find(m => m.nom === etat.modele_plaque_utilise);
    $('#modele-utilise').textContent = utilise ? 'Modèle utilisé pour cette plate : ' + utilise.libelle : '';
    const cols = etat.colonnes_conditions || [];
    vider($('#propositions')).appendChild(BAL.tableau([
      { titre: 'id', cle: 'id', gauche: true },
      { titre: 'rôle', cle: 'role', gauche: true, valeur: l => BAL.NOM_ROLE[l.role] || l.role },
      ...cols.map(n => ({ titre: (BAL.param(n) || {}).libelle || n, valeur: l => BAL.libelleValeur(n, l[n]) })),
      { titre: 'hors domaine', valeur: l => l.hors_domaine ? 'oui' : '' },
      { titre: 'TE prédit', valeur: l => num(l.mu, 3) },
      { titre: 'sd', valeur: l => num(l.sd, 3) },
      { titre: 'toxicité prédite', valeur: l => num(l.mu_tox, 3) },
      { titre: 'P(survie)', valeur: l => pct(l.p_faisable) },
      { titre: 'EI contrainte', valeur: l => num(l.cei, 4) },
      { titre: 'score exploration', valeur: l => num(l.score_exploration, 3) }
    ], prop, { classeRole: true }));

    BAL.rendreFigure($('#f-cartes'), 'cartes');
    BAL.rendreFigure($('#f-plaque'), 'plaque');
  }

  $('#b-reproposer').addEventListener('click', () => BAL.api.proposer());
  // ------------------------------------------------------------------ 05 · retour
  // ------------------------------------------------------------------ 05 · bilan de la plaque
  // Trois questions, dans l'ordre où on les pose après une plaque : peut-on se fier à la plaque
  // (contrôle qualité) ? le modèle avait-il vu juste (prédit contre mesuré) ? qu'a-t-elle apporté ?
  let bilanChoisi = null, nBilansVus = 0;

  const NIVEAU = {
    ok: { t: 'OK', c: 'ok' }, attention: { t: 'Attention', c: 'attention' },
    probleme: { t: 'Problème', c: 'probleme' }, inconnu: { t: 'Non évalué', c: 'inconnu' }
  };
  const VERDICT = {
    ok: 'Plaque fiable', attention: 'Plaque à interpréter avec réserve', probleme: 'Plaque douteuse'
  };
  const pastille = niveau => E('span', { class: 'etat ' + (NIVEAU[niveau] || NIVEAU.inconnu).c, texte: (NIVEAU[niveau] || NIVEAU.inconnu).t });
  const signe = (v, d = 2) => (v === null || v === undefined || Number.isNaN(v)) ? '—' : (v > 0 ? '+' : '') + v.toFixed(d);
  const fleche = (a, b, d = 2) => `${num(a, d)} → ${num(b, d)}`;

  /** Libellé, valeur affichée et détail de chaque indicateur de contrôle qualité. */
  const INDICATEURS = {
    media_cv: { t: 'Croissance des puits Media (CV)', f: v => pct(v), seuil: 'OK jusqu’à 20 %' },
    z_prime: { t: 'Fenêtre du test (Z′)', f: v => num(v, 2), seuil: 'OK à partir de 0,5' },
    pont_derive: { t: 'Dérive du pont (log10)', f: v => signe(v, 2), seuil: 'OK jusqu’à 1 écart-type de lot' },
    replicats: { t: 'Bruit entre réplicats (écart-type, log10)', f: v => num(v, 2), seuil: 'OK jusqu’à 1,5 × le bruit supposé' },
    effet_bord: { t: 'Effet de bord (bord − intérieur, log10)', f: v => signe(v, 2), seuil: 'Attention au-delà de 2 erreurs-types' },
    semis: { t: 'Semis suspect (part des puits)', f: v => pct(v), seuil: 'OK jusqu’à 10 %' }
  };

  function titreSection(texte) { return E('div', { class: 'etiquette', style: 'margin-top:18px', texte }); }

  function sectionPredit(b) {
    const pro = b.prospectif || {}, sortie = [titreSection('Prédit contre mesuré')];
    if (!pro.disponible) {
      sortie.push(E('div', {
        class: 'avis attention',
        texte: pro.autre_lignee
          ? `La dernière plate proposée concernait la lignée ${pro.autre_lignee} : pas de comparaison pour cette plaque.`
          : 'Aucune plaque proposée n’est enregistrée pour ce projet : le bilan prédictif n’est pas disponible. '
            + 'Générez la plate à l’étape 03 avant de la mesurer.'
      }));
      return sortie;
    }
    sortie.push(E('div', {
      class: 'faible',
      texte: `${pro.n_appariees} des ${pro.n_proposees} conditions proposées ont été retrouvées dans la plaque`
        + (pro.n_hors_proposition ? ` · ${pro.n_hors_proposition} hors proposition` : '')
        + (pro.non_mesurees.length ? ` · ${pro.non_mesurees.length} non mesurée(s) : ` + pro.non_mesurees.map(x => x.id).join(', ') : '')
    }));
    if (!pro.conditions.length) return sortie;

    const g = pro.globale || {};
    sortie.push(BAL.tableau([
      { titre: 'grandeur', gauche: true, valeur: l => l.nom },
      { titre: 'n', cle: 'n' },
      { titre: 'MAE', valeur: l => num(l.mae, 3) },
      { titre: 'biais', valeur: l => signe(l.biais, 3) },
      { titre: 'couverture 90 %', valeur: l => pct(l.couverture) },
      { titre: '|z| moyen', valeur: l => num(l.z_abs, 2) },
      { titre: 'ρ de Spearman', valeur: l => num(l.rho, 2) },
      { titre: 'Q² prospectif', valeur: l => num(l.q2, 2) }
    ], [{ nom: 'efficacité de transfection', ...(g.TE || {}) }, { nom: 'toxicité', ...(g.tox || {}) }]));

    sortie.push(E('div', { id: 'f-bilan', class: 'figure', style: 'margin-top:10px' }));
    sortie.push(BAL.tableau([
      { titre: 'rôle', gauche: true, valeur: l => BAL.NOM_ROLE[l.role] || l.role },
      { titre: 'n', cle: 'n' },
      { titre: 'MAE (TE)', valeur: l => num(l.mae, 3) },
      { titre: '|z| moyen', valeur: l => num(l.z_abs, 2) },
      { titre: 'TE prédit moyen', valeur: l => num(l.mu_moyen, 2) },
      { titre: 'TE mesuré moyen', valeur: l => num(l.y_moyen, 2) },
      { titre: 'meilleur TE mesuré', valeur: l => num(l.y_max, 2) }
    ], pro.par_role, { classeRole: false }));

    sortie.push(E('div', { class: 'faible', style: 'margin-top:12px',
      texte: 'Les lignes surlignées s’écartent de plus de deux incertitudes de la prédiction. Triées de la plus surprenante à la mieux prédite.' }));
    sortie.push(BAL.tableau([
      { titre: 'id', cle: 'id', gauche: true },
      { titre: 'rôle', gauche: true, valeur: l => BAL.NOM_ROLE[l.role] || l.role },
      { titre: 'condition', gauche: true, cle: 'resume' },
      { titre: 'TE prédit', valeur: l => `${num(l.mu, 2)} ± ${num(l.sd, 2)}` },
      { titre: 'TE mesuré', valeur: l => num(l.y, 2) },
      { titre: 'z', valeur: l => signe(l.z, 1) },
      { titre: 'toxicité prédite', valeur: l => num(l.mu_tox, 2) },
      { titre: 'toxicité mesurée', valeur: l => num(l.tox, 2) },
      { titre: 'z (tox)', valeur: l => signe(l.z_tox, 1) }
    ], [...pro.conditions].sort((a, b) => Math.max(Math.abs(b.z), Math.abs(b.z_tox)) - Math.max(Math.abs(a.z), Math.abs(a.z_tox))),
    { classeLigne: l => (Math.abs(l.z) > 2 || Math.abs(l.z_tox) > 2) ? 'surprise' : null }));
    return sortie;
  }

  function sectionQualite(b) {
    const qc = b.qc || {}, sortie = [titreSection('Contrôle qualité')];
    for (const a of (qc.avertissements || [])) sortie.push(E('div', { class: 'avis attention', texte: a }));
    sortie.push(BAL.tableau([
      { titre: 'indicateur', gauche: true, valeur: l => (INDICATEURS[l.id] || {}).t || l.id },
      { titre: 'valeur', valeur: l => l.valeur === null ? '—' : ((INDICATEURS[l.id] || {}).f || String)(l.valeur) },
      { titre: 'état', valeur: l => l.niveau },
      { titre: 'repère', gauche: true, valeur: l => (INDICATEURS[l.id] || {}).seuil || '' },
      { titre: 'détail', gauche: true, cle: 'detail' }
    ], qc.indicateurs || []));
    // la colonne « état » est une pastille : on remplace le texte brut une fois le tableau posé
    const derniere = sortie[sortie.length - 1];
    derniere.querySelectorAll('tbody tr').forEach((tr, i) => {
      const cellule = tr.children[2];
      cellule.textContent = '';
      cellule.appendChild(pastille(((qc.indicateurs || [])[i] || {}).niveau));
    });

    if ((qc.controles || []).length) {
      sortie.push(E('div', { class: 'faible', style: 'margin-top:12px', texte: 'Contrôles de la plaque' }));
      sortie.push(BAL.tableau([
        { titre: 'contrôle', gauche: true, cle: 'controle' },
        { titre: 'puits', cle: 'n' },
        { titre: 'TE moyen (log10)', valeur: l => l.code === 'Media' ? '—' : num(l.y_moyen, 2) },
        { titre: 'écart-type', valeur: l => l.code === 'Media' ? '—' : num(l.y_sd, 2) },
        { titre: 'croissance', valeur: l => num(l.croissance, 2) },
        { titre: 'CV croissance', valeur: l => pct(l.croissance_cv) },
        { titre: 'toxicité', valeur: l => num(l.tox, 2) }
      ], qc.controles));
    }
    return sortie;
  }

  // ---- « avant / après » : deux panneaux, une ligne par mesure --------------------------------------
  // Le verdict (vert) vient du sens de la mesure, pas d'une valeur écrite en dur ; les écarts sont
  // calculés sur les valeurs brutes, jamais sur les valeurs arrondies (0,71 → 0,79 peut s'afficher +0,07).
  const MOINS = '−';                                           // le vrai signe moins (U+2212)
  const fmtSigne = (v, d) => (v < 0 ? MOINS : '+') + Math.abs(v).toFixed(d);

  /** m : { label, note, avant, apres, decimales, sens: 'haut' | 'bas' | 'neutre', ecart: 'abs' | 'pct' | 'aucun', plat }. */
  function ligneAvantApres(m) {
    const { avant, apres, decimales: d } = m;
    const brut = apres - avant;
    const pctOk = m.ecart === 'pct' && avant !== 0;
    const valeurEcart = pctOk ? 100 * brut / Math.abs(avant) : brut;
    const dEcart = pctOk ? 0 : d;
    const seuil = m.plat !== undefined ? m.plat : 0.5 * Math.pow(10, -dEcart);
    const plat = m.ecart === 'aucun' || Math.abs(valeurEcart) < seuil;   // pas de verdict, flèche →
    const meilleur = m.sens === 'haut' ? brut > 0 : (m.sens === 'bas' ? brut < 0 : false);
    const bon = !plat && m.sens !== 'neutre' && meilleur;
    const fleche = plat ? '→' : (brut > 0 ? '↑' : '↓');
    let texte;
    if (m.ecart === 'aucun' || (plat && Math.abs(valeurEcart) < 0.5 * Math.pow(10, -dEcart))) texte = 'inchangé';
    else texte = fmtSigne(valeurEcart, dEcart) + (pctOk ? ' %' : '');
    // barres : chaque valeur sur la plus grande des deux, à l'échelle de la ligne (négatif = vide)
    const grand = Math.max(avant, apres, 0);
    const larg = v => (grand > 0 ? Math.max(v, 0) / grand * 100 : 0).toFixed(1) + '%';
    return E('div', { class: 'lg-ligne' }, [
      E('div', { class: 'lg-lbl' }, [E('div', { class: 'l1', texte: m.label }),
        E('div', { class: 'l2', texte: m.note || '' })]),
      E('div', { class: 'lg-avant', texte: avant.toFixed(d) }),
      E('div', { class: 'lg-barres', 'aria-hidden': 'true' }, [
        E('div', { class: 'lg-barre avant', style: `width:${larg(avant)}` }),
        E('div', { class: 'lg-barre ' + (bon ? 'bon' : 'autre'), style: `width:${larg(apres)}` })]),
      E('div', { class: 'lg-apres', texte: apres.toFixed(d) }),
      E('div', { class: 'lg-ecart ' + (bon ? 'bon' : 'autre'), texte: `${fleche} ${texte}` })
    ]);
  }

  function panneauAvantApres(groupes) {
    const enTete = ['Mesure', 'Avant', 'Relatif à la plus grande valeur', 'Après', 'Variation'];
    return E('div', { class: 'lg-panneau' }, [E('div', { class: 'lg-interieur' }, [
      E('div', { class: 'lg-ligne lg-tete' }, enTete.map(h => E('div', { texte: h }))),
      ...groupes.filter(g => g.lignes.length).flatMap(g => [E('div', { class: 'lg-groupe', texte: g.titre }), ...g.lignes])
    ])]);
  }

  function sectionApport(b) {
    const a = b.apport || {}, sortie = [titreSection('Ce que la plaque a apporté')];
    if (!a.disponible) {
      sortie.push(E('div', {
        class: 'avis attention',
        texte: a.autre_lignee
          ? `Le modèle de la session est celui d’une autre lignée que ${a.autre_lignee} : pas d’apport calculé.`
          : 'Pas de modèle ajusté avant cette plaque : l’apport ne peut pas être comparé.'
      }));
      return sortie;
    }
    const mt = a.meilleur_te, mm = a.meilleur_mesure, inc = a.incertitude;
    const L = ligneAvantApres, vide = v => v === null || v === undefined || Number.isNaN(v);
    const groupes = [
      { titre: 'Meilleures conditions', lignes: [
        L({ label: 'Meilleur TE prédit', note: mt.condition, avant: mt.avant, apres: mt.apres, decimales: 2, sens: 'haut', ecart: 'abs' }),
        vide(mm.nouveau) ? null : L({ label: 'Meilleur TE mesuré (faisable)', avant: mm.avant, apres: mm.nouveau, decimales: 2, sens: 'haut', ecart: 'abs',
          note: mm.n_faisables ? `${vide(mm.n_battent) ? '—' : mm.n_battent} / ${mm.n_faisables} conditions faisables font mieux` : 'aucune condition faisable' })
      ].filter(Boolean) },
      { titre: 'Qualité de prédiction', lignes: [
        L({ label: 'Q² LOO du TE', avant: a.q2.TE.avant, apres: a.q2.TE.apres, decimales: 2, sens: 'haut', ecart: 'abs' }),
        L({ label: 'Q² LOO de la toxicité', avant: a.q2.tox.avant, apres: a.q2.tox.apres, decimales: 2, sens: 'haut', ecart: 'abs' }),
        L({ label: 'MAE LOO du TE', note: 'plus bas = meilleur', avant: a.mae.TE.avant, apres: a.mae.TE.apres, decimales: 3, sens: 'bas', ecart: 'abs', plat: 0.005 })
      ] },
      { titre: 'Confiance', lignes: [
        L({ label: 'Incertitude moyenne du TE', note: 'plus bas = meilleur', avant: inc.te.avant, apres: inc.te.apres, decimales: 3, sens: 'bas', ecart: 'pct' }),
        L({ label: 'Incertitude moyenne de la toxicité', note: 'plus bas = meilleur', avant: inc.tox.avant, apres: inc.tox.apres, decimales: 3, sens: 'bas', ecart: 'pct' })
      ] },
      { titre: 'Modèle', lignes: [
        L({ label: 'Conditions du modèle', avant: a.n_conditions.avant, apres: a.n_conditions.apres, decimales: 0, sens: 'neutre', ecart: 'abs' }),
        a.pente ? L({ label: 'Pente du modèle global', note: 'confiance accordée à la littérature',
          avant: a.pente.avant.valeur, apres: a.pente.apres.valeur, decimales: 2, sens: 'neutre', ecart: 'abs' }) : null
      ].filter(Boolean) }
    ];
    sortie.push(E('div', { class: 'lg' }, [panneauAvantApres([groupes[0], groupes[1]]), panneauAvantApres([groupes[2], groupes[3]])]));
    sortie.push(E('div', { class: 'faible', style: 'margin-top:8px',
      texte: 'Incertitude moyenne : sur une même grille de conditions candidates, avant et après la plaque.' }));
    if (b.a_cartes) {
      sortie.push(titreSection('Cartes avant / après'));
      sortie.push(E('div', { id: 'f-bilan-cartes', class: 'figure' }));
    }
    return sortie;
  }

  function rendreBilan() {
    const bilans = BAL.etat.bilans || [];
    $('#carte-bilan').hidden = !bilans.length;
    const el = vider($('#bilan'));
    if (!bilans.length) { nBilansVus = 0; return; }
    if (bilans.length !== nBilansVus || !bilans.some(x => x.id === bilanChoisi)) {
      bilanChoisi = bilans[bilans.length - 1].id;               // une nouvelle plaque : on montre son bilan
    }
    nBilansVus = bilans.length;
    const b = bilans.find(x => x.id === bilanChoisi);

    const sel = E('select', { onchange: e => { bilanChoisi = e.target.value; rendreBilan(); } },
      bilans.map(x => E('option', { value: x.id, selected: x.id === bilanChoisi,
        texte: `${x.lot} · ${(x.date || '').slice(0, 10)}` })));
    el.appendChild(E('div', { class: 'rangee', style: 'align-items:center;gap:14px;flex-wrap:wrap' }, [
      bilans.length > 1 ? E('span', { class: 'groupe compact' }, [E('b', { texte: 'Plaque' }), sel]) : null,
      E('span', { class: 'etat grand ' + (NIVEAU[b.qc.niveau] || NIVEAU.inconnu).c, texte: VERDICT[b.qc.niveau] || '—' }),
      E('span', { class: 'faible', texte: `${b.lignee || ''} · ${b.n_conditions} conditions mesurées · lot ${b.lot}` }),
      E('a', { class: 'action secondaire', href: BAL.lien('/api/bilan_xlsx', { bilan: b.id }),
        style: 'text-decoration:none;margin-left:auto', texte: 'Exporter le rapport (.xlsx)' })
    ]));
    for (const bloc of [sectionQualite(b), sectionPredit(b), sectionApport(b)]) el.append(...bloc);
    if (b.prospectif && b.prospectif.conditions && b.prospectif.conditions.length) {
      BAL.rendreFigure($('#f-bilan'), 'bilan', { q: { bilan: b.id } });
    }
    if (b.a_cartes) BAL.rendreFigure($('#f-bilan-cartes'), 'bilan_cartes', { dpi: 85, q: { bilan: b.id } });
  }

  function rendre05() {
    rendreBilan();
    const j = BAL.etat.journal || [];
    const el = vider($('#journal'));
    if (!j.length) {
      el.appendChild(E('div', { class: 'faible', texte: 'Aucun retour de plaque dans cette session.' }));
      return;
    }
    el.appendChild(BAL.tableau([
      { titre: 'lot', cle: 'lot', gauche: true },
      { titre: 'source', cle: 'source', gauche: true },
      { titre: 'conditions', cle: 'n_ajoutees' },
      { titre: 'total', valeur: l => l.n_avant + ' → ' + l.n_apres },
      { titre: 'meilleur TE', valeur: l => num(l.meilleur_avant, 2) + ' → ' + num(l.meilleur_apres, 2) },
      { titre: 'enregistré', valeur: l => l.enregistre ? 'oui' : 'non (bac à sable)' }
    ], j));
  }

  $('#b-suivante').addEventListener('click', async () => { await BAL.api.proposer(); aller(4); });

  // ------------------------------------------------------------------ démarrage
  brancherModele({
    zone: '#depot-base', rapport: '#rapport-base', chemin: '/api/formulation',
    q: () => ({}),
    resume: r => `${r.n_renseignes} paramètre(s) lus sur la feuille « ${r.feuille} »`
      + (r.manquants.length ? `, ${r.manquants.length} encore vide(s)` : '')
  });
  const depotPlaque = brancherModele({
    zone: '#depot-plaque', rapport: '#rapport-plaque', chemin: '/api/plaque', multiple: true,
    q: () => ({ lot: ($('#lot-plaque').value || '').trim() || null }),
    resume: r => `${r.n_conditions} condition(s), ${r.n_puits_remplis} puits`
      + (r.lignee ? `, lignée ${r.lignee}` : '')
      + (r.import ? ` · ${r.import.n_temps} pas de temps sur ${r.import.duree_h} h` : '')
      + (r.ajout ? ` · conditions du projet : ${r.ajout.n_avant} → ${r.ajout.n_apres}` : '')
  });

  brancherModele({
    zone: '#depot-retour', rapport: '#rapport-retour', chemin: '/api/plaque',
    q: () => ({ lot: ($('#lot-retour').value || '').trim() || null }),
    resume: r => `${r.n_conditions} condition(s), ${r.n_puits_remplis} puits`
      + (r.lignee ? `, lignée ${r.lignee}` : '')
      + (r.import ? ` · ${r.import.n_temps} pas de temps sur ${r.import.duree_h} h` : '')
      + (r.ajout ? ` · conditions du projet : ${r.ajout.n_avant} → ${r.ajout.n_apres}` : '')
  });
  // la zone de dépôt des plaques ne s'ouvre que sur demande : sinon elle encombre la liste
  $('#ajouter-plaque').addEventListener('click', () => {
    depotPlaque.reinitialiser();
    depotPlaque.zoneEl.hidden = false;
    vider($('#rapport-plaque'));
    depotPlaque.zoneEl.scrollIntoView({ behavior: 'smooth', block: 'center' });
  });

  (async function () {
    await BAL.init();
    await listerProjets();
  })();
})();
