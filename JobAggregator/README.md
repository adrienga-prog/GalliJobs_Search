# GalliJobs Search

Agrégateur personnel d'offres d'emploi, tous métiers : LinkedIn, Indeed,
Glassdoor, HelloWork, Welcome to the Jungle, Profil Culture, AFJV, APEC, Jooble
et ArtStation Jobs, puis déduplication, filtrage, scoring et envoi Discord.

> **GalliJobs Search** est le nom de l'application. **JobSpy** reste le nom de
> la bibliothèque open-source utilisée pour interroger LinkedIn, Indeed,
> Glassdoor et HelloWork ; les mentions « JobSpy » dans le code technique
> font référence à cette bibliothèque.

Pipeline cible :

```
Sources (LinkedIn, Indeed, Glassdoor, HelloWork, WTTJ, Profil Culture, AFJV, APEC, Jooble, ArtStation Jobs)
        ↓
Collecte            ← étape 1, implémentée
        ↓
Déduplication       ← étape 2, implémentée
        ↓
Filtrage des offres ← étape 3, implémentée
        ↓
Filtre de distance  ← étape 3b, implémentée
        ↓
Scoring             ← étape 4, implémentée
        ↓
Suivi des vues      ← étape 5, implémentée
        ↓
Discord             ← étape 6, implémentée
```

## Versions


| Tag | Contenu |
|---|---|
| `v0.1.0` | première version stable de la beta |
| `v0.1.1` | processus console silencieux (`CREATE_NO_WINDOW`) et état courant du livrable |
| `v0.1.2` | générateur de mots-clés optimisé (acronymes `3d`, `cgi`…, pluriels) et assistant IA facultatif (API compatible OpenAI, Ollama / LM Studio) |
| `v0.1.3` | retrait définitif de la source France Travail (site, identifiants OAuth2, réglages et secrets) |
| `v0.1.4` | backoffice `/admin` : personnalisation des textes et des couleurs de l'interface, sans toucher au code |
| `v0.1.5` | statistiques cumulées dans le panneau « Historique » (offres envoyées, collectes, nouvelles offres, offres déjà vues), retrait de l'assistant IA (générateur de mots-clés 100 % local) et mots-clés proposés en pastilles groupées par origine, famille routière séparée de la livraison légère |
| `v1.0.0` | version stable : champs APEC, AFJV et Profil Culture tolérants (codes texte, `href` multi-valués, offres sans lien ignorées) et contraste corrigé du bouton « Activité » et des pastilles d'erreur en thème clair |
| `v1.1.0` | profil exemple **boulanger** complet (termes, mots-clés autorisés et interdits, malus, scoring), **export / import d'un profil** (réglages et webhook Discord) depuis l'interface, ouverture automatique de la page au lancement, titre d'onglet « GalliJobs Search » et retouches d'interface (survol et clic des boutons, filet bleu du profil favori courant, boutons désactivés visibles, boutons de suppression en tête des blocs Historique et Journal, compteurs de l'historique alignés sur le résumé de collecte) |
| `v1.2.0` | titre « Serveur » du header animé pendant une collecte : les lettres s'allument l'une après l'autre (0,24 s par lettre) dans la couleur du libellé éclaircie de 40 %, le titre restant fixe hors collecte |
| `v1.2.1` | collectes planifiées sans fenêtre (lanceur masqué, processus visible dans le Gestionnaire des tâches), délais dépassés des fiches HelloWork regroupés, reprise des lancements Edge (APEC, Jooble) et réseau (ArtStation), géocodage tolérant aux noms refusés et verrou MAC du backoffice configuré hors dépôt, avec des valeurs d'exemple neutres (profil `exemple`, ville de référence `Paris`) |
| `v1.2.2` | backoffice désactivé par défaut : la pastille et les routes `/admin` ne répondent que sur la machine dont l'adresse MAC est renseignée localement (`GALLIJOBS_BACKOFFICE_MAC` ou `data/backoffice_mac.txt`), sans identifiant versionné |
| `v1.3.1` | mises à jour automatiques : l'interface compare `VERSION` à celui du dépôt, installe la nouvelle version (script PowerShell détaché qui arrête puis relance l'icône) et affiche un bandeau avec report et activation de l'automatique |
| `v1.3.2` | livraison de contrôle : aucun changement fonctionnel, elle vérifie la détection et l'installation automatique sur une installation existante |
| `v1.3.3` | vérification à chaque démarrage (sans attendre le cache), contrôle horaire et pastille de version dans le header : un clic vérifie le dépôt et affiche la version installée, la dernière vérification ou l'erreur réseau |
| `v1.3.4` | jeton anti-cache sur la lecture de `VERSION` (le CDN des fichiers bruts ignore la requête et répond encore le fichier en cache) |
| `v1.3.5` | `VERSION` est lu via l'API GitHub (contenus), avec repli sur le fichier brut : une version publiée est détectée immédiatement |
| `v1.3.6` | livraison de contrôle : aucun changement fonctionnel, elle valide la chaîne complète de mise à jour automatique sur une installation en 1.3.5 |
| `v1.3.7` | mise à jour **proposée** par défaut (le mode automatique s'active dans le bandeau) et suivi complet : `logs/update.log` pour chaque étape de l'installation, journal de débogage branché sur l'interface, échec du lanceur signalé dans la page |
| `v1.3.8` | livraison de contrôle : aucun changement fonctionnel, elle valide l'installation par le bouton *Installer maintenant* et le suivi dans `logs/update.log` sur une installation en 1.3.7 |
| `v1.3.9` | installation automatique **supprimée** (le bandeau propose, seul *Installer maintenant* installe) et diagnostic du lanceur : verrou de collecte périmé ignoré, échec immédiat remonté dans la page avec la dernière ligne de `logs/update.log` |
| `v1.3.10` | installation pilotée par Python (`update_helper.py`) : arrêt de l'interface par le port, **sortie de l'installateur capturée** dans `logs/update.log`, relance vérifiée ; lanceur PowerShell conservé en repli |
| `v1.3.11` | livraison de contrôle : aucun changement fonctionnel, elle valide l'installation par le bouton *Installer maintenant* avec `update_helper.py` sur une installation en 1.3.10 |
| `v1.3.12` | **journal permanent** `logdev_temp/gallijobs.log` (toujours actif, exceptions non rattrapées comprises) pour diagnostiquer un plantage, et contrôles préalables avant d'arrêter l'interface : sans installateur ni `pythonw`, la mise à jour est annulée et l'app reste ouverte |
| `v1.3.13` | journal permanent garanti : dossier créé dès l'installation, repli sous `logs/dev/` si la racine refuse l'écriture, chemin affiché dans l'infobulle de la pastille de version ; test AFJV rendu indépendant du fuseau horaire |
| `v1.3.14` | état des mises à jour déplacé dans `JobAggregator\data\update\` (propre à l'installation) et écriture tolérante aux fichiers verrouillés : l'« Accès refusé » sur `update_state.json` ne bloque plus la détection |
| `v1.3.15` | désinstallation : une installation issue d'une archive (sans `.git`) est supprimée **entièrement**, `logdev_temp` est nettoyé, la suppression est réessayée puis le reste est détaillé ; rien ne dépend du nom ni de l'emplacement du dossier |
| `v1.3.16` | mise à jour dans une **fenêtre de console visible** (progression + sortie de l'installateur, ouverte en cas d'échec) ; `taskkill` sans `/T` (le processus de mise à jour ne se tue plus), installateur **publié** téléchargé à chaque fois, et l'installateur ne tue plus `update_helper.py` |
| `v1.3.17` | désinstallation : raccourcis supprimés sur le **Bureau utilisateur et public**, dans les menus Démarrer utilisateur et commun et dans la barre des tâches épinglée (recherche par nom, reprises, restes signalés) |
| `v1.3.18` | mise à jour : la **console affiche la progression** (la sortie n'est plus redirigée vers `NUL`), le marqueur d'installation est **effacé au démarrage** (plus de bandeau « en cours » bloqué) et la page annonce **« mise à jour X installée »** ; détection toutes les minutes avec rappels juste après le chargement |
| `v1.3.19` | pastille **Journal de débogage** : un clic ouvre le fichier et son dossier (fenêtres réutilisées, fichier rechargé s'il a changé), Maj+clic le désactive ; bandeau **vert de réussite** avec le bouton *Ok, je suis content* |
| `v1.3.20` | console de mise à jour **réellement alimentée** (plus aucune redirection : le processus fils possède sa console) et notification **« Serveur démarré / redémarré »** avec la version au retour de la page |
| `v1.3.21` | arrière-plan de la page principale : **lueur elliptique du header du manuel** (même dégradé, jeton `--page-glow-ellipse`, discret en thème clair), en couche fixe derrière le contenu |
| `v1.3.22` | console de mise à jour garantie : le processus ouvre/réaffiche sa console et rebranche `stdout`/`stderr` sur `CONOUT$` ; pendant l'installation, la page affiche « Mise à jour X en cours » avec trois points qui clignotent à tour de rôle |
| `v1.4.0` | **refonte du backoffice** : couleurs **séparées sombre/clair**, clic sur une zone qui modifie la variable réelle (lue dans les règles CSS, états de survol inclus) et familles découplées (pastilles, puces de mots-clés, boutons, bouton rouge, Relancer, Activité, filet du favori) ; header en **verre dépoli** (flou 26 px) et dégradé discret en thème clair ; **export de plusieurs profils** par tableau de sélection ; parallaxe du halo d'arrière-plan ; pastille **Journal de débogage** unique qui télécharge le fichier ; **navigateur au choix** pour APEC/Jooble (navigateur par défaut, repli Edge/Chrome/Opera/Chromium/Firefox) avec étape facultative dans l'installateur ; pictos des blocs monochromes |
| `v1.4.1` | bouton **Plus tard** du bloc de mise à jour : sans fond et contour vert (le vert de « Installer maintenant ») en thème sombre ; le thème clair est inchangé |
| `v1.5.0` | **mots-clés et malus séparés titre / description** : le filtre de pertinence expose deux listes de mots-clés supplémentaires (**Titre**, **description**) et deux listes de mots-clés interdits (Titre, qui vise aussi l'entreprise, et description) ; le scoring reçoit un **malus titre** et un **malus description** (`title_penalty_scores` / `description_penalty_scores`), l'ancienne liste unique `penalty_scores` étant reprise dans les deux champs à la lecture ; **Générer les mots-clés** remplit chaque liste selon l'origine des propositions ; libellés « Mots-clés supplémentaires — Titre » et « Mots-clés interdits — Titre », mention **(Facultatif)** en italique après les titres des blocs Filtre de pertinence et Scoring |
| `v1.5.1` | **malus titre et malus description réellement enregistrés** : une ligne sans deux-points (`vente -20`) et le signe moins typographique des exemples (`−30`) sont lus comme `vente: -20`, de même que le `=` et la tabulation recopiés d'un tableur ; une ligne illisible est signalée à l'enregistrement (champ et ligne fautive) au lieu de vider le bloc ; l'interface prévient quand le serveur tourne encore une version antérieure à la séparation des malus (processus non relancé après la mise à jour) ; exemples de format en filigrane dans les quatre zones de scoring |
| `v1.6.0` | **expressions complètes par champ** : une case *Expressions complètes uniquement* sous chacune des quatre listes de mots-clés et des quatre listes de scoring ; cochée, elle ignore les mots-clés et les lignes de scoring qui ne sont qu'un morceau d'un terme de recherche (`operateur` ne vaut plus quand le profil recherche `Opérateur drone`) et empêche les générateurs de mots-clés et de scoring de découper une expression en mots isolés ; une expression de plusieurs mots est cherchée en entier, dans l'ordre, **articles définis, partitifs et contractés ignorés** (`pilote de drone` reconnaît `pilote drone`, `operateur drone` reconnaît `operateurs drones`) ; **ligatures translittérées** dans toute la normalisation (`cœur` vaut `coeur`, `Straße` vaut `strasse`) ; cases collées sous leur champ (6 px au lieu de 42 px) |
| `v1.6.1` | **contrats exclus réellement écartés** : `fulltime` n'est plus traduit en CDI quand la plateforme annonce un autre contrat (`temporary, fulltime` — mission d'intérim à temps plein de HelloWork — reste un intérim) et le **filtre métier est rejoué après la récupération des descriptions LinkedIn** (un stage ou un intérim dont le contrat n'est connu que par la description est rejeté avant l'envoi Discord) ; **champs LinkedIn complétés** : le type d'emploi est lu sur la fiche invitée (« Type d'emploi » : Stage / Alternance, Temps plein, Intérim, Contrat / Freelance...), un libellé combiné conservant toutes ses familles (`Stage / Alternance` → stage **et** alternance), le télétravail et le salaire sont déduits de la description quand elle les cite explicitement (« intégralement en télétravail » → Remote, « 2 200 € brut mensuel » → 2 200 EUR / monthly) ; l'affichage Discord du télétravail suit la détection du filtre métier (Oui / Partiel / Non / NC) ; **routage Discord traçable** : le pied de page de chaque annonce indique le profil (`JobSpy · profil jeux-video · publiée le 26/12`), le journal donne l'identifiant du webhook utilisé (jamais le jeton) et l'interface affiche « partagé avec <profils> » quand deux profils pointent vers la même URL ; **installation en un clic avec icône** : `GalliJobs_Search_INSTALL.exe` et `GalliJobs_Search_UNINSTALL.exe` (lanceurs compilés par `installer/build_launchers.ps1` avec les icônes des raccourcis Bureau, un `.bat` ne pouvant pas porter d'icône) remplacent les `.bat` de la racine |

La version de référence est le fichier `VERSION`, à la racine du dépôt (un
numéro par ligne). L'installateur le lit (`$script:Version`) et le copie dans
l'installation ; `JobAggregator/updater.py` le compare à celui du dépôt pour
proposer ou installer les mises à jour. Le numéro alimente aussi la version
affichée par Windows dans « Applications et fonctionnalités ».

### Mises à jour

- Au démarrage de l'interface (vérification forcée, sans attendre le cache),
  puis toutes les heures, `updater.py` lit `VERSION` sur la branche `main` du
  dépôt officiel (API GitHub, avec repli sur le fichier brut).
- **Aucune installation automatique** : le bandeau propose la version, et rien
  n'est installé tant que l'utilisateur ne clique pas sur *Installer
  maintenant*. *Plus tard* reporte la proposition de six heures.
- La pastille du header affiche la version installée : un clic force une
  vérification, l'infobulle indique la dernière vérification ou l'erreur
  réseau.
- Chaque étape laisse une ligne dans `logs/update.log` (script d'installation)
  et dans `logs/debug.log` (vérifications, erreurs), en plus de
  `logs/interface.log`.
- **Fenêtre de mise à jour** : l'installation s'exécute dans une console visible
  (progression, commande de l'installateur, code de sortie) ; elle reste ouverte
  en cas d'échec pour lire les journaux indiqués.
- **Notifications** : la page signale le lancement d'une collecte, le démarrage
  ou le redémarrage du serveur (avec sa version), et la réussite d'une mise à
  jour (bandeau vert).
- `dev_log.py` alimente en permanence `logdev_temp/gallijobs.log` (racine de
  l'installation, rotation 2 Mo × 3) : tout le programme y écrit en DEBUG sans
  réglage, y compris les exceptions non rattrapées et le processus
  d'installation. C'est le journal à lire quand l'interface est morte.
- La mise à jour est appliquée par `update_helper.py`, lancé dans un processus
  séparé : il arrête l'interface (PID à l'écoute du port 8000), lance
  l'installateur en mode `Update` en **capturant sa sortie** dans
  `logs/update.log`, puis relance l'icône et vérifie que le port répond. Un
  lanceur PowerShell équivalent sert de repli si `update_helper.py` manque.
  Les données, les journaux et `.venv` sont conservés.
- Aucune mise à jour n'est appliquée pendant une collecte, quand une
  installation est déjà en cours, ou si le dossier Git porte des
  modifications locales.
- L'état des vérifications (version publiée, report, verrou d'installation) est
  dans `JobAggregator\data\update\` : il appartient à l'installation, donc deux
  copies du programme ne se disputent pas les mêmes fichiers. L'écriture tolère
  un fichier verrouillé (nom temporaire unique, reprises, écriture directe).

## Structure

```
JobAggregator/
├── main.py             # point d'entrée : orchestration + export
├── config.py           # tous les réglages (sites, termes, chemins...)
├── collector.py        # étape 1 : appels JobSpy + sources hors JobSpy
├── custom_sources.py   # WTTJ, Profil Culture, AFJV, APEC, Jooble, ArtStation
├── dedup.py            # étape 2 : doublons inter-plateformes
├── filters.py          # étape 3 : filtrage des offres
├── geo_filter.py       # étape 3b : exclusions DOM/Corse + filtre de distance
├── scoring.py          # étape 4 : score + tri
├── lexicon.py          # lexique métier embarqué (mots-clés sans configuration)
├── corpus_keywords.py  # mots-clés appris dans les offres déjà collectées
├── seen.py             # étape 5 : offres déjà vues
├── discord_sender.py   # étape 6 : envoi Discord via webhook
├── activity.py         # journal d'activité des événements et erreurs (par profil)
├── linkedin_probe.py   # mesure des recherches LinkedIn (tentatives HTTP, 429, délais)
├── analyze_linkedin_429.py # analyse des 429 LinkedIn (rapport + CSV)
├── run_state.py        # état des collectes (interface + tâches planifiées, panneau masqué)
├── run_summary.py      # compteurs de la dernière collecte (et par profil)
├── run_history.py      # journal cumulatif des collectes (statistiques de l'historique)
├── profiles.py         # profils de recherche (un par métier)
├── profile_templates/  # modèles livrés (exemple) — versionnés, sans données
├── lexique/            # lexique métier livré (métiers_fr.json, 57 familles)
├── webapp.py           # interface web locale des réglages (API JSON)
├── ui_theme.py         # personnalisation de l'interface (backoffice : couleurs et textes)
├── updater.py          # versions publiées et installation des mises à jour
├── update_helper.py    # applique une mise à jour hors de l'interface (arrêt, installateur, relance)
├── dev_log.py          # journal permanent logdev_temp/gallijobs.log (toujours actif)
├── tray_app.py         # icône de la barre des tâches (serveur + menu)
├── scheduling.py       # fréquence par profil + tâches Windows
├── diagnose_schedule.py # vérifie qu'aucune collecte ne s'accumule (tâches, verrou, processus)
├── web/                # page HTML/CSS/JS de l'interface
│   ├── settings.html
│   ├── style.css
│   ├── app.js
│   └── admin.html / admin.css / admin.js  # backoffice (aperçu + édition)
├── tests/              # tests unitaires (unittest)
├── GalliJobs Search.bat       # interface en mode console (débogage)
├── Demarrer_interface.bat    # interface en mode icône (sans fenêtre)
├── Installer_demarrage_interface.ps1  # icône au démarrage de session
├── Arreter_serveur.ps1       # arrêt/relance du serveur du port 8000
├── Collecte_<profil>.bat     # collecte planifiable (créé avec le profil)
├── Planifier_collecte.ps1    # (re)crée les tâches Windows (une par profil)
│
├── data/
│   ├── geo_cache.json  # cache de géocodage partagé entre les profils
│   ├── apec_browser_profile/ # profil du navigateur APEC (DataDome)
│   ├── jooble_browser_profile/ # profil du navigateur Jooble (Cloudflare)
│   ├── apec_cookie.txt # cookie APEC du mode HTTP de secours (optionnel)
│   ├── run_state.json # état de la dernière collecte (en cours, terminée, masquée)
│   ├── run_summary.json # compteurs de la dernière collecte
│   ├── run_summaries.json # dernier résumé de chaque profil (collecte « tous les profils »)
│   ├── run_history.jsonl # une ligne par collecte terminée (statistiques cumulées)
│   ├── linkedin_probe.jsonl # mesures des recherches LinkedIn (429, tentatives, délais)
│   └── profiles/       # profils personnels (jamais versionnés)
│       └── exemple/    # profil d'exemple livré (créé au 1er démarrage)
│                       # jobs_raw.csv, jobs_deduped.csv, jobs_filtered.csv,
│                       # jobs_seen.json, settings.json, discord_webhook.txt,
│                       # profile_state.json, activity.jsonl
└── logs/               # aggregator.log (rotation automatique)
```

Fichiers à la racine du dépôt (au-dessus de `JobAggregator/`) :

- `VERSION` : version publiée, lue par l'installateur et par `updater.py` ;
- `Manual.html` : ouvre le manuel utilisateur dans le navigateur ;
- `design/` : sources graphiques du logo et des icônes (`Clair.psd`,
  `Logo.psd`) ; les images utilisées par le programme sont dans
  `JobAggregator/Img/` ;
- `GalliJobs_Search_INSTALL.exe` (racine) et
  `installer/GalliJobs_Search_INSTALL.ps1` : installateur et gestionnaire
  (installation, mise à jour, réparation, désinstallation). L'exécutable est
  un **lanceur** qui appelle le script PowerShell : un `.bat` ne peut pas
  porter d'icône personnalisée, l'exécutable porte celle du raccourci du
  Bureau (`JobAggregator/Img/GalliJobs.ico`) ;
- `GalliJobs_Search_UNINSTALL.exe` (racine) et
  `installer/GalliJobs_Search_UNINSTALL.ps1` : désinstallation complète
  (icône rouge dans le menu Démarrer, `GalliJobs_Uninstall.ico`). Elle
  supprime le programme, les
  raccourcis, les tâches planifiées et **toutes les données**, sans sauvegarde.
  Une installation issue d'une archive (sans `.git`) voit son dossier supprimé
  entièrement ; un dossier versionné est conservé sauf `-RemoveSource`.
  Aucun script ne dépend du nom ni de l'emplacement du dossier : les chemins
  sont dérivés du fichier de script, de `JobAggregator/` et du marqueur
  d'installation ;
- `installer/launcher/GalliJobsLauncher.cs` et `installer/build_launchers.ps1` :
  source des deux lanceurs et script de compilation (`csc.exe` de .NET
  Framework 4, icônes `JobAggregator/Img/GalliJobs*.ico`). Les `.exe` sont
  versionnés ; relancer le script les reconstruit après une modification du
  source. Le lanceur transmet ses arguments au script, ajoute `-NoPause` à la
  désinstallation et marque une pause finale sauf `-Silent` / `-NoPause`.

## Installation

Le plus simple : à la racine du dépôt, **double-cliquez sur
`GalliJobs_Search_INSTALL.exe`**.

- **Aucune installation détectée** : il propose d'installer le programme,
  demande le dossier de destination (par défaut
  `C:\GalliJobs_Search`), crée un environnement Python
  isolé (`.venv`), installe toutes les dépendances, puis propose les
  raccourcis et le démarrage automatique.
- **Installation neuve = données propres** : par défaut, l'installateur ne
  copie **aucun** profil, historique, webhook ou cookie, même si le dossier
  source en contient. Le premier démarrage crée uniquement le profil
  d'exemple `exemple`, qui contient une recherche type **boulanger** (termes,
  mots-clés autorisés et interdits, malus, scoring) à adapter ou à vider.
  Pour importer les données d'une installation
  existante, répondez **Oui** à la question d'import ou lancez l'installateur
  avec `-ImportData` (option `-NoData` pour forcer une installation propre).
- **Navigateur pour APEC et Jooble** : à la fin de l'installation,
  l'installateur vérifie qu'un navigateur est disponible (Edge, Chrome, Opera,
  ou un build Playwright). S'il n'en trouve aucun, il propose d'installer
  **Chromium pour Playwright** (environ 150 Mo, une seule fois ; réponse par
  défaut Oui). Options : `-NoBrowser` pour ne jamais installer et
  `-InstallBrowser` pour l'installer sans question (utile avec `-Silent`).
  Un échec du téléchargement n'empêche pas l'installation : APEC et Jooble
  sont simplement ignorés tant qu'aucun navigateur n'est présent.
- **Installation détectée** : menu **Mettre à jour** / **Réparer** /
  **Désinstaller**. La désinstallation proposée par ce menu peut conserver une
  sauvegarde des données (profils, historiques, webhook, profils de navigateur
  APEC/Jooble, cookie APEC) dans `Documents`.
- **Désinstallation complète** : raccourci **Desinstaller GalliJobs Search**
  (icône rouge) sur le Bureau, menu Démarrer → **GalliJobs Search** →
  **Desinstaller GalliJobs Search** (icône rouge), ou
  `GalliJobs_Search_UNINSTALL.exe`. Elle supprime le programme, les raccourcis,
  les tâches planifiées et **toutes les données**, sans sauvegarde. Si le
  programme est installé dans son dossier source, une question supplémentaire
  propose de supprimer aussi le code source et l'historique Git (par défaut,
  le code est conservé).
- Si Python 3.10+ est absent, l'installateur propose de l'installer avec
  `winget` ; sinon installez-le depuis python.org puis relancez.
- Mise à jour d'une installation issue d'une archive ZIP : téléchargez la
  nouvelle archive, débloquez-la, puis lancez son
  `GalliJobs_Search_INSTALL.exe` ; il détecte l'installation existante et
  propose **Mettre à jour**.

`Manual.html` (racine du dépôt) ouvre le manuel utilisateur. Guide détaillé
(terminal/Git, archive ZIP, venv) : **Aide → Installation** dans l'interface,
ou `web/manual.html` (section « Installation »).

Installation manuelle, dans VS Code avec un terminal positionné sur
`JobAggregator` :

```powershell
pip install -r requirements.txt
```

Le mode APEC par défaut utilise **Playwright** avec un **vrai navigateur** :
en priorité le **navigateur par défaut de Windows** (celui qui ouvre
l'interface), puis Edge, Chrome ou Opera s'ils sont installés (aucun
téléchargement supplémentaire), sinon le Chromium ou le Firefox de Playwright
(`playwright install chromium` ou `playwright install firefox`). Le choix est
automatique (`browser_choice.py`) : si un navigateur ne démarre pas, le suivant
est essayé. Sans aucun navigateur, passez APEC en mode HTTP avec
`APEC_USE_BROWSER=0`.

## Tests

Tests unitaires (sans réseau ; le géocodage est simulé) :

```powershell
python tests\test_filters.py
python tests\test_geo_filter.py
python tests\test_custom_sources.py

# ou tous les tests d'un coup
python -m unittest discover -s tests -v
```

Ils vérifient le matching en limites de mots (`3d` vs `3DEXPERIENCE`), le
calcul Haversine, les offres dans/hors rayon, le télétravail complet, les
offres hybrides et les villes inconnues, ainsi que le mapping des quatre
sources (WTTJ, Profil Culture, AFJV, APEC, Jooble, ArtStation). Le générateur
de mots-clés a ses propres tests : lexique métier (`test_lexicon.py`),
apprentissage sur les offres (`test_corpus_keywords.py`) et fusion côté
interface (`test_webapp_keywords.py`), sur des profils temporaires. Les
compteurs cumulés du panneau « Historique » sont couverts par
`test_run_history.py` et `test_webapp_history.py`.

## Lancer la collecte

Test rapide (1 site, 1 terme, 3 offres) :

```powershell
python main.py --sites indeed --terms "3D Artist" --results 3
```

Collecte complète avec les réglages de `config.py` :

```powershell
python main.py
```

Variantes utiles :

```powershell
# Uniquement deux sites et deux termes
python main.py --sites linkedin indeed --terms "Commercial" "Technicien" --results 15

# Sources françaises hors JobSpy
python main.py --sites wttj afjv profilculture --terms "3D Artist" --results 20

# Rejouer le pipeline sans refaire la collecte (rapide)
python main.py --reuse-raw

# Envoyer un message de test sur Discord puis s'arrêter
python main.py --discord-test

# Utiliser un autre profil de recherche (ex. exemple)
python main.py --profile exemple
```

Résultat, dans le dossier du profil actif `data/profiles/<profil>/` :
`jobs_raw.csv`, `jobs_deduped.csv`, `jobs_filtered.csv` (offres retenues,
scorées, triées, marquées `seen_status`, avec `distance_km` et
`geo_status`), `jobs_seen.json` (historique), plus un envoi Discord et le
journal `logs/aggregator.log`. Les CSV sont en UTF-8 avec BOM, donc
lisibles dans Excel.

## Journal de débogage

Dans le **header de l’interface**, cliquez sur la pastille **Journal de
débogage** (à gauche de **Aide**) : elle télécharge le fichier tout de suite.
Le journal est activé au besoin, et le fichier `galliJobs-debug.log` est créé
s’il n’existe pas encore. L’option est globale et persistante : elle s’applique
au prochain lancement de la collecte (y compris les lancements planifiés). La
pastille ne reste plus allumée : seule l’infobulle rappelle l’état.

- Les logs détaillés sont écrits dans `logs/debug.log`, en plus du journal
  habituel `logs/aggregator.log`.
- **Maj+clic** sur la pastille désactive le journal (diagnostic terminé).
- Le mode debug active aussi les messages `DEBUG` des bibliothèques utilisées,
  notamment JobSpy. Il peut donc produire un fichier volumineux ; désactive-le
  après le diagnostic.
- Équivalent en ligne de commande : `JOBSPY_DEBUG=1` avant de lancer `main.py`.

## Analyser les 429 LinkedIn

LinkedIn répond souvent **HTTP 429** (limitation temporaire) en cours de
recherche. JobSpy interroge les résultats page par page (`start=0`,
`start=10`…) avec une pause aléatoire de 3 à 7 s : le blocage peut donc arriver
dès la première page ou après plusieurs pages réussies, et les offres déjà
reçues sont conservées.

Chaque recherche LinkedIn est mesurée dans `data/linkedin_probe.jsonl` (une
ligne JSON) : profil, rang de la recherche dans le run, nombre de requêtes
HTTP, statuts, **rang du premier 429**, délais entre pages et entre recherches,
temps depuis le début du run, offres obtenues avant le blocage. La mesure ne
dépend pas du journal de débogage ; elle se coupe avec
`GALLIJOBS_LINKEDIN_PROBE=0`.

Pour obtenir un rapport (et éventuellement un CSV) :

```powershell
python analyze_linkedin_429.py                      # tout l'historique
python analyze_linkedin_429.py --days 7 --verbose    # 7 jours + détail par run
python analyze_linkedin_429.py --profile exemple     # un seul profil
python analyze_linkedin_429.py --csv data/linkedin_429.csv
```

Le script croise la sonde avec les journaux existants (`logs/aggregator.log*`,
`logs/collecte_*.log`, `logs/webapp_run.log`) et, quand il est présent,
`logs/debug.log*` (détail HTTP des pages). Il affiche :

- **au bout de combien de tentatives** survient le premier 429 (rang de la page
  HTTP et rang de la recherche dans le run, nombre de recherches réussies avant
  le blocage) ;
- **des données temporelles** : intervalles entre recherches et entre pages,
  durée des recherches, délai entre le début du run et le premier 429, heures
  des 429 et synthèse par jour.

Le CSV (séparateur `;`, UTF-8 BOM) contient une ligne par recherche et
s'ouvre directement dans Excel.

## Profils de recherche

Chaque métier ou univers de recherche est un **profil**
indépendant, avec ses propres réglages, son historique, ses CSV et son
webhook Discord.

- les profils **personnels** vivent dans `data/profiles/<profil>/` et ne sont
  **jamais versionnés** : GitHub et les archives ZIP ne contiennent que les
  modèles de `profile_templates/` ;
- une installation neuve livre un seul profil, **`exemple`**, copié depuis
  `profile_templates/exemple/` au premier démarrage. C'est un profil normal :
  il peut être renommé, dupliqué, désactivé ou supprimé depuis l'interface
  (l'application impose simplement qu'il reste au moins un profil) ;
- pour lancer un profil : `python main.py --profile exemple` ;
- sans `--profile`, `main.py` reprend le profil actif, sinon le premier
  profil disponible ;
- pour l'interface : `python webapp.py`, puis choisir le profil en haut de
  la page (création, renommage, favoris, suppression) ;
- renommer un profil déplace son dossier (l'historique, les CSV et le webhook
  suivent), renomme son `Collecte_<profil>.bat` et son journal, et met à jour
  la tâche Windows s'il en avait une ;
- les **quatre premiers profils créés** sont favoris au départ ; le bouton
  **Favoris** ajoute ou retire le profil courant (six favoris maximum). Le
  fichier `data/favorite_profiles.json` conserve la liste.

Le profil livré :

- **`exemple`** : recherche type **boulanger** au premier démarrage — termes
  (`Boulanger`, `Boulangerie`, `Ouvrier boulanger`, `Responsable de fournil`),
  mots-clés autorisés et interdits (listes titre et description : fournil,
  pétrissage, levain… / vendeur, caissier, libre service…), malus titre et
  malus description (industriel, surgelé, snacking…) et scoring
  titre/description. Réglages : Indeed, HelloWork, APEC et Jooble,
  France, rayon de 30 km autour de Paris, CDI/CDD/intérim, présentiel,
  fréquence 24 h. Aucun webhook (à renseigner dans l'interface). Il sert de
  point de départ et peut être supprimé : il n'est pas recréé ensuite.

## Réglages importants (`config.py`)

Valeurs **par défaut** : chaque profil peut les surcharger via
`data/profiles/<profil>/settings.json` (interface web).

- `SEARCH_TERMS` : un terme = une recherche lancée sur chaque site.
- `RESULTS_WANTED` : limite technique d'offres par site et par recherche
  (30 par défaut ; ce réglage n'est plus proposé dans l'interface).
- `LINKEDIN_RESULTS_WANTED` : plafond propre à LinkedIn (10 par défaut) ;
  JobSpy interroge les résultats page par page (10 par page), donc demander
  10 évite la requête de page 2, qui déclenche une partie des 429.
- `SEARCH_DELAY_SECONDS` : pause entre deux requêtes site/terme (3 s par
  défaut ; ce réglage n'est plus proposé dans l'interface).
- `RANDOMIZE_QUERY_ORDER` : ordre aléatoire des termes et des sites à chaque
  passage (LinkedIn n'est pas systématiquement interrogé en premier).
- `SEARCH_DELAY_JITTER` : variation aléatoire du délai (±40 % par défaut).
- `LINKEDIN_EXTRA_DELAY_MIN` / `LINKEDIN_EXTRA_DELAY_MAX` : pause
  supplémentaire de 4 à 12 s avant chaque recherche LinkedIn.
- `COLLECT_LOCK_WAIT_SECONDS` : attente maximale (15 min par défaut) d'une
  collecte si une autre tourne déjà ; les passages s'enchaînent au lieu de se
  chevaucher.
- `HOURS_OLD` : ancienneté par défaut, en heures (168 = 7 jours) ;
  l'interface la saisit en jours.
- `REFERENCE_CITY` : ville de départ du calcul de distance (`Paris` par
  défaut) ; chaque profil peut choisir la sienne dans l'interface.
- `DISTANCE_KM` : rayon accepté en kilomètres (50 par défaut, de 0 à 2 000
  dans l'interface ; 2 000 km couvre toute la France métropolitaine).
- `DISTANCE_IGNORE_HYBRID` : `False` par défaut ; `True` pour ignorer aussi
  la distance sur les offres hybrides (réglable dans l'interface).
- `GEO_EXCLUSIONS` : liste des zones à exclure (`dom_tom`, `metropole`,
  `corse`) ; deux valeurs maximum, réglable dans l'interface. La Corse est
  distincte de la France métropolitaine.
- `GEO_CACHE_FILE` : cache de géocodage (`data/geo_cache.json`) ; il peut
  être supprimé sans risque, il sera reconstruit.
- `WTTJ_ALGOLIA_APP_ID`, `WTTJ_ALGOLIA_API_KEY`, `WTTJ_ALGOLIA_INDEX` :
  accès Algolia public de Welcome to the Jungle (valeurs visibles dans le
  JS du site, susceptibles de changer).
- `AFJV_RSS_URL` et `AFJV_LIST_URL` : flux RSS récent et page métier
  Infographie 2D/3D de l'AFJV.
- `PROFILCULTURE_MAX_PAGES` : nombre maximum de pages de listes Profil
  Culture parcourues (la pagination s'arrête aussi à `HOURS_OLD`).
- `APEC_API_URL` : endpoint de recherche APEC. Par défaut, APEC passe par
  un **vrai navigateur** piloté par Playwright (`APEC_USE_BROWSER`, activé) :
  Edge, Chrome ou Opera installé, sinon Chromium ou Firefox de Playwright. Le
  cookie DataDome est lié à l'empreinte du navigateur, un cookie rejoué en
  HTTP est refusé. Le profil persistant `data/apec_browser_profile/` conserve
  le jeton entre les collectes ; supprimez-le pour repartir de zéro.
  `APEC_BROWSER_CHANNEL` vaut `auto` : le navigateur **par défaut de Windows**
  d'abord (celui qui ouvre l'interface), puis Edge, Chrome, Opera, Chromium et
  Firefox. Forcez `msedge`, `chrome`, `opera`,
  `chromium` ou `firefox` si besoin (ou la variable d'environnement du même
  nom, prioritaire).
  `APEC_BROWSER_HEADLESS` doit rester `False` (DataDome bloque headless).
  `APEC_BROWSER_SILENT` (activé) **masque la fenêtre** du navigateur :
  la collecte reste silencieuse. Mettez-le à `False`, ou définissez
  `APEC_BROWSER_SILENT=0`, pour voir la fenêtre (captcha DataDome).
  `APEC_USE_BROWSER=0` (variable d'environnement) revient au mode HTTP avec
  cookie. `APEC_COOKIE` et `APEC_USER_AGENT` servent uniquement dans ce mode de
  secours avancé : le cookie n'est pas exposé dans l'interface ; utilisez
  `data/apec_cookie.txt` (commun à tous les profils) ou la variable
  d'environnement `APEC_COOKIE`, prioritaire sur le fichier.
- `JOOBLE_BASE_URL`, `JOOBLE_BROWSER_PROFILE`, `JOOBLE_BROWSER_TIMEOUT` :
  Jooble France via un vrai navigateur et un profil persistant
  (`data/jooble_browser_profile/`), choisi par `browser_choice.py`
  (`JOOBLE_BROWSER_CHANNEL`, `auto` par défaut). La recherche utilise
  `REFERENCE_CITY` comme lieu. `JOOBLE_BROWSER_HEADLESS`
  doit rester `False` (Cloudflare bloque headless). `JOOBLE_BROWSER_SILENT`
  (activé) masque la fenêtre ; `JOOBLE_BROWSER_SILENT=0`
  l'affiche (vérification Cloudflare).
- `GALLIJOBS_BACKOFFICE_MAC` ou `data/backoffice_mac.txt` : adresse MAC de la
  machine autorisée pour le backoffice. Sans valeur, le backoffice est
  désactivé (pastille absente, routes `/admin` en 403). La valeur n'est jamais
  versionnée.
- `ARTSTATION_JOBS_URL`, `ARTSTATION_JOBS_REFERER` : API publique JSON
  d'ArtStation Jobs. La recherche
  utilise le paramètre `query` de l'API et les descriptions sont renvoyées
  directement.

## Interface de réglages (webapp.py)

Une petite interface web locale permet de modifier les réglages sans
toucher au code :

**Le plus simple** : ouvrir le dossier `JobAggregator` dans l'explorateur
Windows et **double-cliquer sur `Demarrer_interface.bat`**. L'interface démarre
**sans fenêtre**, affiche une **icône dans la zone de notification** et la page
s'ouvre dans le navigateur :

- double-clic sur l'icône (ou « Ouvrir les réglages ») : ouvre
  `http://127.0.0.1:8000` ;
- « Mettre les collectes en pause » / « Reprendre les collectes » : désactive
  ou réactive les tâches Windows `GalliJobs Search - …` (une collecte déjà
  lancée va au bout) ;
- « Quitter le serveur » : arrête l'interface et retire l'icône.

Pour un **démarrage automatique à l'ouverture de session** :

```powershell
cd c:\GalliJobs_Search\JobAggregator
powershell -ExecutionPolicy Bypass -File .\Installer_demarrage_interface.ps1
# vérifier sans rien créer :
powershell -ExecutionPolicy Bypass -File .\Installer_demarrage_interface.ps1 -WhatIf
# supprimer le démarrage automatique :
powershell -ExecutionPolicy Bypass -File .\Installer_demarrage_interface.ps1 -Desinstaller
```

La tâche créée s'appelle **GalliJobs Interface** : elle est indépendante des
tâches de collecte (`GalliJobs Search - …`) et `Planifier_collecte.ps1` ne la
supprime pas. En mode icône, les messages sont écrits dans
`logs/interface.log` et l'interface n'a pas besoin de console. Les commandes
Windows lancées par l'interface (lecture de l'état des tâches planifiées,
pause, application d'une fréquence, arrêt d'une collecte, collecte elle-même)
le sont **sans fenêtre** (`CREATE_NO_WINDOW`) : aucune fenêtre noire ne
clignote pendant l'utilisation, même quand l'interface tourne sans console.

**Mode console (débogage)** : double-cliquer sur `GalliJobs Search.bat`.
Une fenêtre noire s'ouvre et le navigateur affiche
`http://127.0.0.1:8000`. Laisse la fenêtre ouverte pendant l'utilisation
(Ctrl+C ou fermer la fenêtre pour arrêter).

Si un serveur tourne déjà sur le port 8000 (l'icône ou une autre instance),
le script propose **« Voulez-vous l'arrêter et relancer le serveur ? »**.
En répondant oui, il vérifie que le processus est bien GalliJobs Search
(jamais un autre programme), l'arrête, puis relance l'interface : en mode
**icône** si c'était l'icône, sinon dans cette console. Le script utilisé est
`Arreter_serveur.ps1` (`-WhatIf` pour voir ce qu'il ferait).

Sinon, en terminal :

```powershell
cd c:\GalliJobs_Search\JobAggregator
python webapp.py                 # http://127.0.0.1:8000 (ouvre le navigateur)
python webapp.py --port 9000
python webapp.py --no-browser
```

Un bandeau vert fixe en bas de l'écran, **Enregistrer les modifications**,
apparaît dès qu'un réglage du profil a été modifié et disparaît après
sauvegarde. Le bouton du bandeau est désactivé pendant une collecte.
**Relancer** (nouvelle couleur) redémarre l'interface dans le même
port — pratique après une modification du code, la page se reconnecte seule.
Ce redémarrage ne lance aucune collecte (utilise la carte **Fréquence** pour
ça) et conserve le profil sélectionné ; il est refusé pendant une collecte.
En mode icône, il relance `tray_app.py` (l'icône réapparaît après quelques
secondes). Le profil sélectionné est mémorisé dans `data/active_profile.txt`
et repris au démarrage suivant.

Le bouton rouge **Arrêter**, à droite, arrête l'interface locale.
La page reste ouverte : le bouton disparaît, **Relancer** devient
**Démarrer** (vert), et un clic sur ce dernier redémarre le serveur
puis recharge l'interface. Un petit contrôle local reste actif uniquement pour
cette fonction ; l'arrêt est refusé pendant une collecte. Pendant l'arrêt, le
bloc de fréquence actuelle et la planification sont grisés et désactivés.

Pendant une collecte, le panneau **▶️ Activité serveur** affiche l'étape en cours
avec son numéro (par exemple « Étape 4/8 : Filtre de distance »), la durée
écoulée et le journal en direct. Il s'ouvre aussi automatiquement lorsqu'une
collecte planifiée démarre, même si elle n'a pas été lancée depuis l'interface.
Une fois terminé, le bouton **Arrêter** devient **Fermer** au même emplacement et
avec le même style ; il masque le panneau. Un bouton bleu ardoise **Activité**
(bleu accent lorsqu'il est actif), à gauche
de **Relancer**, apparaît alors avec une bulle d'aide et permet de
rouvrir le journal. Il reste ensuite affiché en permanence, même après
réouverture du panneau ou rechargement de la page (mémorisé dans le
navigateur). Cliquer sur **Activité** ouvre ou referme le panneau ; le bouton
est désactivé et grisé lorsque le serveur est arrêté. La bulle d'aide ne
s'affiche que les deux premières fois, puis le bouton reste seul. À la fin, le bloc
**Résumé de la dernière collecte** affiche les offres trouvées, les
doublons, les rejets par filtres métier et distance, les nouvelles/déjà vues,
les offres sous le score minimum et les envois Discord. Pour une collecte
**« tous les profils »**, le panneau affiche **un bloc de résultats par
profil** (nom du profil et heure de fin), dans l'ordre de la séquence, et les
blocs des profils déjà terminés apparaissent pendant que les suivants
tournent. Le dernier indicateur,
**Envoyées à Discord**, utilise une teinte verte discrète car c'est le résultat
final de la collecte. Un petit bouton **⧉ Copier le log**, placé juste
au-dessus du journal, copie son contenu dans le presse-papiers et devient vert
quelques secondes pour confirmer.

Elle permet de régler :

- **Profils** : choisir un profil de recherche (ex. `exemple`), en créer un
  **vierge** (sans reprendre les termes, mots-clés ni le scoring du profil
  courant), le **renommer**, le supprimer (déplacé dans `data/profiles/.trash`)
  ou le marquer **Favoris**. Les boutons **Exporter** / **Importer**, en haut à
  droite du bloc, permettent de choisir les profils à exporter dans un tableau
  (une case par profil, « Tout sélectionner ») et d'enregistrer leurs réglages
  et webhook Discord dans un fichier JSON (un fichier de profil seul, ou un
  export groupé s'il y en a plusieurs), ou de créer les profils depuis un tel
  fichier (nom suffixé s'il existe déjà ; historique et CSV exclus). Un bouton **Actif/Inactif** permet de désactiver un
  profil : il est alors exclu de « tous les profils » et sa tâche planifiée est
  supprimée ; son bouton passe en orange **Inactif**. Chaque profil garde ses
  propres réglages, son historique et son webhook ; les **quatre premiers
  profils créés** apparaissent comme **profils favoris** au-dessus du sélecteur
  et permettent de basculer directement sur l’un d’eux ;
- **Recherche** : **termes de recherche**, **pays** (seul champ
  géographique : menu des 62 pays gérés par JobSpy, dont le libellé sert de
  localisation pour toutes les sources et qui choisit le site national
  d'Indeed et de Glassdoor ; Glassdoor ne couvre que 20 pays, ailleurs elle est
  simplement ignorée), sites (LinkedIn, Indeed, Glassdoor, HelloWork, Welcome to the Jungle, Profil
  Culture, AFJV, APEC, Jooble, ArtStation Jobs), **ville de
  référence**, **distance max** (le rayon est
  calculé depuis cette ville pour les offres non télétravaillées), ancienneté
  en **jours**, puis trois groupes de cases à cocher **types de contrat**
  (CDI, CDD, freelance, stage, intérim, alternance), **durée** (temps plein,
  temps partiel) et **télétravail** (aucun, partiel, complet), avec l'option
  **« Ignorer la distance pour les offres hybrides »**. Ces critères sont
  détectés dans l'annonce et restent indulgents : une offre sans mention est
  conservée ; et enfin quatre cases d'**exclusions géographiques** : **Ignorer
  les DOM TOM**, **Ignorer France métropolitaine**, **Ignorer la Corse** et
  **Ignorer international** (0 à 3 cases maximum ; la Corse est traitée
  séparément de la métropole). Un pays autre que la France
  désactive les exclusions françaises ;
- **Filtre de pertinence** (bloc facultatif) : les **termes de recherche** sont
  toujours utilisés comme mots-clés autorisés et affichés en gris (inutile de
  les recopier), puis viennent deux listes de **mots-clés supplémentaires**
  (**Titre** et **description**) et deux listes de **mots-clés interdits**
  (**Titre**, qui vise aussi l'entreprise, et description). Les termes de
  recherche servent à trouver des annonces ; les mots-clés autorisés décident
  ensuite lesquelles sont conservées. Une ligne de plusieurs mots est une
  **expression complète** : c'est la suite entière qui doit figurer dans le
  titre ou l'annonce, jamais un de ses mots seul, les articles définis,
  partitifs et contractés étant ignorés (« pilote de drone » vaut
  « pilote drone »). Chaque liste (mots-clés Titre, mots-clés description,
  interdits Titre, interdits description) a sa case **« Expressions complètes
  uniquement »** : cochée, elle ignore en plus les mots-clés qui ne sont qu'un
  morceau d'un terme de recherche, et les générateurs ne découpent plus les
  expressions du champ (voir ci-dessous) ;
- **Scoring** (bloc facultatif) : barème de points propre à chaque profil, avec
  des lignes `mot-clé: points` pour le titre, la description, les **malus
  titre** et les **malus description** (un malus porte un signe moins :
  `vente: -20`, ou `vente -20` sans deux-points) ; chaque liste a sa case
  **« Expressions complètes uniquement »** ;
- **Collecte et délais** : pause entre deux requêtes (pour limiter les
  erreurs 429, 3 s par défaut) et nombre d'offres maximum par site/recherche
  (30 par défaut) sont des constantes de `config.py`, plus proposées dans
  l'interface ; les descriptions complètes sont toujours téléchargées. À
  chaque passage, l'ordre des termes et des sites est **aléatoire** et les
  pauses varient (±40 %), avec 4 à 12 s supplémentaires avant LinkedIn ;
  LinkedIn est plafonné à 10 offres par terme. Un 429 sur un site **n'arrête
  pas le passage** : la collecte continue avec les autres sites et les termes
  suivants (les offres déjà reçues sont conservées), sans désactiver le site
  pour tout le run ;
- **Planification** : fréquence de collecte propre à chaque profil (pas d'heure
  de départ), avec un bouton **Appliquer la fréquence** qui recrée la tâche
  Windows du profil (démarrage ~1 min plus tard). Le script
  `Collecte_<profil>.bat` est créé automatiquement avec le profil (et recréé au
  démarrage s'il manque) ; lorsque plusieurs profils sont programmés ensemble,
  ils sont décalés de 10 minutes ;
- **Discord** : score minimum, pause entre messages et **URL du webhook
  propre au profil** (un salon par recherche) ; toutes les offres retenues
  sont envoyées, sans limite de nombre ;
- **Historique** : compteurs cumulés du profil actif — offres déjà vues,
  nouvelles offres trouvées aujourd'hui, offres envoyées vers Discord (avec
  le détail du jour), nombre de collectes effectuées et date de la dernière
  collecte. Les boutons **Supprimer l'historique (profil actuel)** /
  **(tous les profils)**, en haut à droite du bloc, demandent confirmation ;
- **Journal d'activité** : en bas de page, un tableau propre au profil
  affiche les événements importants : nouvelles annonces trouvées et envois
  Discord (niveau **info**, vert), avertissements et erreurs (site
  inaccessible, HTTP 4xx/5xx, DataDome, Discord, exception). Une entrée par
  ligne, avec date, niveau, source et résumé ; un clic ouvre une bulle
  contenant le message complet. Le bouton **Supprimer (ce journal)** vide le
  journal courant ; **Supprimer (tous les journaux)** vide celui de tous les
  profils,
  après confirmation. Le journal est écrit dans
  `data/profiles/<profil>/activity.jsonl`, limité aux 500 dernières entrées,
  et peut être rafraîchi ou effacé depuis l'interface. Il est distinct des
  journaux techniques `logs/aggregator.log` et `logs/debug.log` ;
- **Crédits** : un bloc discret en bas de page indique que la collecte est
  propulsée par **JobSpy** (licence MIT), avec un lien vers le dépôt GitHub
  `speedyapply/JobSpy`.
- **Thème** : pastille **Thème sombre** / **Thème clair** à droite de
  **Aide**, dans le header. Le libellé décrit le thème courant (nuances
  sombres ou claires) ; un clic bascule sur l'autre thème. Le choix est
  mémorisé dans le navigateur (`localStorage`) et s'applique à toute
  l'interface.
- **Aide** : pastille au centre du header ouvrant le manuel utilisateur HTML
  (`web/manual.html`) ; les logos clair/sombre sont servis depuis `Img/`.
  La pastille **Journal de débogage** est à sa gauche, celle du thème à sa
  droite.

Les réglages sont enregistrés dans `data/profiles/<profil>/settings.json`
et **appliqués au prochain lancement de `main.py --profile <profil>`**.
La fréquence de planification est dans la section `schedule` du même fichier.
L'interface écoute uniquement sur `127.0.0.1` : elle
n'est pas accessible depuis le réseau et ne doit pas être exposée telle
quelle (pas d'authentification).

### Générateur de mots-clés (automatique, hors ligne)

Dans la carte **Filtre de pertinence**, le bouton **Générer les mots-clés**
ne demande aucun réglage et n'envoie rien sur Internet. Il reprend d'abord
les termes de recherche (mots vides et mentions de contrat retirés, acronymes
courts comme `3d`, `cgi`, `vfx`, `ue5` compris, pluriel évident ramené au
singulier), puis les complète avec deux sources locales :

- le **lexique métier embarqué** (`lexique/metiers_fr.json`, 57 familles de
  métiers : transport, bâtiment, propreté, informatique, santé…) : une
  famille se déclenche sur les termes saisis et fournit les intitulés
  proches, les outils, permis et certifications (`chauffeur livreur`,
  `permis b`, `scooter`, `3ds max`, `vray`…). Le déclencheur le plus précis
  l'emporte : « conducteur de travaux » n'entraîne pas les mots-clés du
  transport, « chauffeur routier » ceux de la livraison légère, et
  inversement ; les variantes de genre sont couvertes
  (« chauffeur » ↔ « chauffeuse ») ;
- les **offres déjà collectées** du profil (`jobs_deduped.csv`) : les
  groupes de 1 à 3 mots qui reviennent dans les intitulés, en écartant les
  entreprises, les villes, les mentions de contrat, le vocabulaire présent
  dans plus de 60 % des annonces et les intitulés propres à une seule
  entreprise. Cette source reste muette tant que le profil n'a pas collecté
  d'offres ;
- la liste déjà saisie n'est jamais effacée : le générateur **complète** les
  mots-clés existants et n'ajoute que ceux qui manquent, chacun dans la liste
  de son champ (titre ou description).

Avec les cases **« Expressions complètes uniquement »** (une par liste de
mots-clés, sous chaque champ), une expression de plusieurs mots reste entière
dans le champ coché : ses mots ne sont pas ajoutés séparément (« opérateur
drone » ne produit ni « opérateur » ni « drone »), les variantes de genre
restent des expressions (« opératrice drone »), et un mot-clé déjà saisi qui
n'est qu'un morceau d'un terme de recherche est retiré de la liste à la
génération : le terme est l'expression complète, le mot ne vaut pas seul. Un
mot-clé d'un seul mot qui n'appartient à aucun terme de recherche reste cherché
séparément.

Les propositions s'affichent ensuite en pastilles cliquables, groupées par
origine : **intitulés proches** et **outils, permis, certifications** sont
retenus d'office ; **métiers proches** et **repérés dans vos offres** restent
en pointillés, car ils élargissent le filtre (un mot dans le titre suffit à
accepter une annonce) : un clic les ajoute, un second les retire. Chaque
origine remplit sa liste : intitulés proches et métiers proches vont aux
**mots-clés supplémentaires — Titre**, outils, permis, certifications et
vocabulaire des annonces à **— description**. Rien n'est imposé, et le bruit
d'une famille voisine (CACES, FIMO, permis CE pour un livreur de pizza)
n'entre jamais dans la liste sans validation.

Le même duo (lexique + offres) alimente le bouton **Générer un scoring** : les
mots-clés trouvés valent 25 points en titre et 10 en description, contre 50 et
15 pour les termes saisis, qui restent prioritaires.

Le générateur ne remplit que les listes de **mots-clés autorisés** (titre et
description) : il ne propose **jamais** de mots-clés interdits ni de malus, et
ne modifie pas ces listes. Le filtrage reste donc entièrement sous votre
contrôle, sans appel réseau, sans compte ni clé d'API.

## Backoffice (textes et couleurs)

Le backoffice permet de renommer les libellés et de changer les couleurs de la
page des réglages sans toucher au code : `http://127.0.0.1:8000/admin`
(pastille **Backoffice** dans le bandeau du haut de l'interface).

Il affiche la page dans un cadre, à gauche, et le panneau d'édition à droite.
Deux boutons de la barre d'outils activent la sélection directe dans l'aperçu :

- **✏️ Texte** : cliquer sur un titre, un libellé ou un bouton de l'aperçu.
  Le panneau de droite affiche le texte courant dans un champ d'édition, avec
  **Appliquer** et **Texte d'origine** (retour au libellé livré). Le sélecteur
  CSS est calculé automatiquement ; il peut aussi être saisi à la main dans
  l'onglet **Textes** (`#run-now`, `.card h2`…). Le texte est appliqué avec
  `textContent` : le HTML n'est jamais interprété.
- **🎨 Couleur** : cliquer sur une zone (carte, bouton, champ, texte). Le
  panneau affiche les couleurs réellement appliquées — fond, dégradé, texte,
  bordure, contour — avec leur valeur (`#161a22`, `rgba(…)`) et la ou les
  **variables du thème** qui les produisent (`--panel`, `--panel-2`, `--text`…).
  Un seul champ par couleur suffit à la changer : la ou les variables qui la
  portent sont mises à jour, donc **toutes leurs utilisations** suivent au même
  moment (toutes les cartes, tous les boutons…), et pas seulement la zone
  cliquée. Quand la teinte ne suffit pas à retrouver la variable (mélange,
  arrondi, autre thème), elle est lue directement dans les règles CSS ; une
  couleur vraiment fixe affiche un bouton **Recharger** (F5). Une variable de
  couleur ajoutée à `style.css` est modifiable même si la liste ne la montre pas
  encore.
- **Couleurs** : la liste complète des variables (fond, cartes, textes,
  accent, bordures, états, cartouches d'info, pastilles du bandeau, boutons,
  bouton rouge…) reste disponible pour tout régler d'un coup ; `↺` remet la
  valeur d'origine. Chaque famille a ses propres variables : les pastilles du
  bandeau (Aide, Backoffice…), les puces de mots-clés, les boutons, le bouton
  « Activité », les pictos des blocs et le filet du profil favori ne sont pas
  liés entre eux, ni au bouton « Arrêter », même lorsqu'ils partagent la même
  teinte. Le menu **Thème** (Sombre /
  Clair) de la barre d'outils choisit le thème affiché dans l'aperçu : c'est
  aussi celui que la liste édite. Les deux thèmes ont ainsi des couleurs
  **indépendantes** (le clair garde les siennes quand vous modifiez le sombre,
  et réciproquement).
- **Enregistrer** écrit `data/ui_theme.json` (commun à tous les profils, ignoré
  par Git) puis recharge l'aperçu : `colors` contient les couleurs du thème
  sombre, `colors_light` celles du thème clair. **Réinitialiser tout** efface
  le fichier et retrouve le thème d'origine.

Rien n'est envoyé sur le réseau : l'API (`GET/POST /api/ui`,
`POST /api/ui/reset`) reste locale. La page des réglages applique `/api/ui` au
chargement, avec une copie dans le navigateur pour éviter le clignotement.

En cas de doute, supprimer `data/ui_theme.json` suffit à revenir à l'état
livré.

## Déduplication (étape 2)

Deux offres sont considérées identiques si elles ont le même **titre**, la
même **société** et la même **ville**, une fois normalisés (minuscules, sans
accents ni ponctuation). La ville évite de fusionner deux postes identiques
dans deux villes différentes.

Dans chaque groupe de doublons :

- on garde l'offre avec la **description la plus complète** (souvent Indeed
  ou Glassdoor) ;
- les champs vides (salaire, logo, type de contrat...) sont complétés depuis
  les autres offres du groupe ;
- deux colonnes sont ajoutées : `merged_sites` (plateformes d'origine) et
  `merged_count` (nombre d'offres fusionnées).

Limites connues :

- une offre dont le titre diffère fortement d'une plateforme à l'autre
  (ex. « 3D Artist » vs « Artiste 3D ») n'est pas fusionnée ;
- la société peut changer de nom selon la plateforme (ex. « MACK One » sur
  Glassdoor et « Europa-Park GmbH & Co Mack KG » sur Indeed) ;
- LinkedIn indique parfois seulement « France » comme localisation, alors
  qu'Indeed précise la ville : la ville faisant partie de la clé, les deux
  offres ne sont pas fusionnées.

## Filtrage des offres (étape 3)

Règles, dans l'ordre (`filters.py`) :

1. le **titre** (ou l'entreprise) contient un mot-clé interdit → rejet ;
2. la **description** contient un mot-clé interdit → rejet (liste séparée) ;
3. le **type de contrat** détecté n'est pas accepté → rejet. Valeurs :
   `cdi`, `cdd`, `freelance`, `stage`, `interim`, `alternance` ;
4. la **durée** détectée n'est pas acceptée → rejet (`fulltime`, `parttime`) ;
5. le **télétravail** détecté n'est pas accepté → rejet (`none`, `partial`,
   `full`) ;
6. le **titre** contient un mot-clé métier du profil → conservé ;
7. sinon, la **description** contient au moins `min_description_hits`
   mots-clés métier (2 par défaut) → conservé ;
8. sinon → rejeté. Les termes de recherche sont toujours ajoutés aux mots-clés
   de titre et de description ; la liste des mots-clés supplémentaires peut
   rester vide. Si aucune liste de mots-clés métier n'est finalement
   disponible, le filtre métier est désactivé et toutes les offres passent
   (outil généraliste).

Un mot-clé de plusieurs mots est une **expression complète** : la suite doit
figurer dans le texte, dans l'ordre, chaque mot acceptant un « s » final
(`operateur drone` correspond à `operateurs drones`, jamais à `operateur`
seul). Les articles définis, partitifs et contractés sont ignorés :
`pilote de drone` correspond à `pilote drone` comme à `pilotes de drones`. La
comparaison respecte les limites de mots : `3d` ne correspond pas à
`3DEXPERIENCE`. Chaque liste (mots-clés Titre, mots-clés description, interdits
Titre, interdits description) a sa case **« Expressions complètes uniquement »**
(`filters.whole_expressions`) : cochée, elle ignore en plus les mots-clés qui ne
sont qu'un morceau d'un terme de recherche de plusieurs mots (`operateur` ne
vaut plus quand le profil recherche `Opérateur drone`).

**Détection des critères 3 à 5** (aucune donnée fiable n'existe côté
plateformes) :

- contrat : mentions du **titre** d'abord (`CDI`, `CDD`, `stage`,
  `alternance`, `intérim`, `freelance`, `contrat à durée déterminée`...),
  puis de la **description** — mais seulement si elle ne cite **qu'un seul**
  contrat (une annonce qui liste « CDI, CDD, alternance » reste
  indéterminée) ; en dernier recours le `job_type` JobSpy (`contract` → cdd,
  `temporary` → intérim, `internship` → stage, `fulltime` → cdi). `fulltime`
  n'étant qu'une **durée** de travail, il n'est traduit en CDI que si la
  plateforme ne fournit **aucun contrat explicite** : `temporary, fulltime`
  (mission d'intérim à temps plein, cas HelloWork) reste donc un intérim ;
- durée : « temps plein », « temps partiel », « mi-temps », sinon le
  `job_type` (`fulltime` / `parttime`) ;
- télétravail : `work_from_home_type` (hybride / remote), puis le texte
  (« 100 % télétravail », « télétravail complet », « intégralement en
  télétravail », « 2 jours de télétravail », « pas de télétravail »), puis
  `is_remote`.

Ces trois critères sont **fail-open** : une offre dont le critère est
inconnu est conservée. Ils n'écartent que ce qui est explicitement hors
critères.

Les offres LinkedIn n'exposent ni contrat, ni salaire, ni télétravail à la
collecte : leur **description** est récupérée après le filtrage (voir
« Remarques »). Le filtre métier est donc **rejoué derrière cette étape**
(« Filtrage après descriptions ») : un stage ou un intérim dont le contrat
n'est connu que par la description récupérée est rejeté à ce moment-là,
avant l'envoi sur Discord.

Les mots-clés interdits et métier sont normalisés (minuscules, sans accents,
ligatures écrites en toutes lettres : `cœur` vaut `coeur`) et comparés en
**limites de mots** : `3d` ne correspond pas à `3DEXPERIENCE`, `intern` ne
correspond pas à `international`. Une colonne `match_reason` indique pourquoi
chaque offre est retenue (`titre : graphiste`,
`aucun mot-clé métier (filtre désactivé)`...).

### Filtre de distance (étape 3b)

Après le filtrage, `geo_filter.py` calcule la distance entre la
**ville de référence** du profil (interface → Recherche) et la ville de
chaque offre, puis retire celles qui dépassent le rayon `DISTANCE_KM`.

Les cases **Ignorer les DOM TOM**, **Ignorer France métropolitaine**,
**Ignorer la Corse** et **Ignorer international** s'appliquent avant le calcul
de distance et retirent les offres des zones cochées (0 à 3 cases maximum). La
Corse est une zone distincte de la France métropolitaine ; une localisation
inconnue reste conservée par sécurité. « Ignorer international » retire les
offres dont la localisation désigne clairement un pays étranger. Ces exclusions
s'appliquent aussi aux offres en télétravail.
Un pays de recherche autre que la France (par exemple « Allemagne »)
désactive les exclusions françaises : le bloc est alors grisé.

- **Télétravail complet** (`is_remote` ou type « remote / télétravail ») :
  la distance est ignorée, l'offre est conservée ;
- **Hybride / télétravail partiel** : la distance s'applique (une offre
  hybride à 300 km reste un trajet). Cocher « Ignorer la distance pour les
  offres hybrides » dans l'interface (ou `DISTANCE_IGNORE_HYBRID = True`)
  pour les traiter comme du télétravail complet ;
- **Ville de l'offre introuvable** (ex. « France » seule) : l'offre est
  conservée (`ville_inconnue`), pour ne pas perdre une annonce à cause d'un
  géocodage incomplet ;
- **Ville de référence introuvable ou API indisponible** : le filtre est
  ignoré et un avertissement est écrit dans le log, aucune offre n'est
  perdue.

Le géocodage utilise l'API officielle française
`https://api-adresse.data.gouv.fr` et un cache local partagé
`data/geo_cache.json`. Les villes inconnues sont mémorisées pour éviter de
réinterroger l'API à chaque collecte. Deux colonnes sont ajoutées au CSV :
`distance_km` (distance à vol d'oiseau) et `geo_status` (`dans_rayon`,
`hors_rayon`, `teletravail`, `ville_inconnue`, `hybride_dans_rayon`,
`hybride_hors_rayon`, `reference_inconnue`). Quand des exclusions
géographiques sont actives, la colonne `geo_zone` indique aussi la zone
détectée (`metropole`, `dom_tom`, `corse` ou vide).

Limite : le géocodage couvre la **France métropolitaine**. Une offre dont
la localisation est un pays ou une région sans ville précise est conservée
par sécurité. En cas de changement de ville de référence, les distances
sont recalculées ; le cache ne dépend que des villes, pas du profil.

## Scoring (étape 4)

Chaque offre retenue reçoit un score (`scoring.py`), puis le CSV est trié du
meilleur au moins bon :

- **titre** : bonus fort pour les intitulés de poste ;
- **description** : bonus par outil ou compétence, **plafonné à 60 pts** pour
  que le titre reste déterminant ;
- **malus** : points négatifs pour les termes hors sujet, avec **deux listes**
  — malus titre (cherchés dans le titre) et malus description (cherchés dans
  la description). Un mot-clé déjà sanctionné dans le titre n'est pas compté
  une seconde fois en description ; un profil enregistré avant la séparation
  garde son ancienne liste unique `penalty_scores`, reprise dans les deux
  champs à la lecture ;
- score plancher à 0 et pas de double comptage (« femme de ménage » n'ajoute
  pas « ménage ») ;
- rapprochement : un mot-clé d'un seul mot est cherché par sous-chaîne
  (`drone` trouve `drones`, `geni` trouve `génie`) ; une expression de
  plusieurs mots est cherchée en entier, dans l'ordre, les articles définis,
  partitifs et contractés ignorés (`pilote de drone` correspond à
  `pilote drone`).

Deux colonnes sont ajoutées : `score` (entier) et `score_details` (détail du
calcul, ex. `titre: femme de menage (50) | description: menage (15),
nettoyage (12)`).

**Aucun barème par défaut** : l'outil est généraliste (n'importe quel métier). Le barème vit dans le bloc `scoring` de
`data/profiles/<profil>/settings.json` (`title_scores`, `description_scores`,
`title_penalty_scores`, `description_penalty_scores`) et se remplit de deux
façons :

- **à la main** dans l'interface, une ligne `mot-clé: points` par entrée
  (titre, description, malus titre, malus description) ; la forme sans
  deux-points des exemples (`nucléaire -50`) et le moins typographique
  (`−50`) sont lus de la même façon (`scoring._parse_score_line`) et une
  ligne illisible est signalée à l'enregistrement au lieu d'être ignorée ;
- **avec le bouton « Générer un scoring »** du bloc Scoring : le générateur
  (`scoring.generate_from_terms`) part des **termes de recherche** du profil
  et produit le barème titre + description — un terme vaut 50 pts dans le
  titre et 15 pts en description, ses mots significatifs 25 et 10 pts, la
  mention de contrat finale (« H/F », « CDI ») est retirée, les mots vides
  (« de », « pour »...) sont ignorés et un pluriel ajoute son singulier. Il y
  ajoute les mots-clés du **lexique métier embarqué** et des **offres déjà
  collectées** (25 pts en titre, 10 en description) : le métier est reconnu
  même quand les termes saisis sont rares dans les intitulés. Les malus ne
  sont pas générés (ils restent à la main) et **les termes de recherche
  doivent être renseignés** pour que le générateur travaille : sinon
  l'interface affiche un avertissement et rien n'est modifié.

Avec les cases **« Expressions complètes uniquement »** du bloc Scoring (une
par liste de points), le générateur ne découpe plus une expression dans le champ
coché : « opérateur drone » ne donne ni « opérateur » ni « drone », et un
mot-clé venu d'ailleurs qui n'est qu'un morceau d'un terme de recherche est
écarté. Les variantes de genre restent entières (« opératrice drone »). Au
chargement du barème, chaque champ coché ignore les lignes qui ne sont qu'un
morceau d'un terme de recherche : un malus ou un bonus « opérateur » ne
s'applique plus quand le profil recherche « opérateur drone ».

Exemple : pour les termes `ménage`, `femme de ménage`, `technicien de
surface`, le générateur produit `femme de menage: 50`, `menage: 50`,
`technicien de surface: 50`, puis `femme: 25`, `technicien: 25`,
`surface: 25` dans le titre, et les mêmes clés à 15 et 10 pts en description.

Le `min_score` du bloc `discord` (30 par défaut) reste le second filtre : une
offre bien notée mais sous ce seuil n'est pas envoyée.

## Suivi des offres déjà vues (étape 5)

`seen.py` évite de notifier deux fois la même offre. La clé est la même que
pour la déduplication : **titre + société + ville** normalisés (repli sur
l'URL si le titre ou la société manque).

`data/profiles/<profil>/jobs_seen.json` mémorise pour chaque offre : date
de publication connue, `first_seen`, `last_seen`, sites, titre et société.

Une colonne `seen_status` est ajoutée au CSV :

- `nouvelle` : jamais vue ;
- `deja_vue` : déjà présente dans l'historique avec la même date de
  publication (ou une date plus ancienne) ;
- `repostee` : déjà vue, mais **republiée avec une date plus récente** —
  elle sera donc renvoyée.

Pour repartir de zéro (tout considérer comme nouveau), il suffit de
supprimer `data/profiles/<profil>/jobs_seen.json` (ou d'utiliser le bouton
dans l'interface). Le fichier est écrit de façon atomique ; s'il est
illisible, il est sauvegardé en `.corrompu-...` et l'historique repart à
vide.

Limites connues : si le titre change trop entre deux collectes (ex.
« Concept Artist (m|f|d) » puis « (h|f) »), l'offre est considérée comme
nouvelle ; une republication avec une date identique n'est pas détectée.

### Compteurs du panneau « Historique »

La carte **Historique** de l'interface affiche, pour le profil actif :

| Compteur | Source |
|---|---|
| Offres déjà vues | `jobs_seen.json` (taille du registre) |
| Nouvelles offres aujourd'hui | `jobs_seen.json` (`first_seen` = date du jour) |
| Envoyées vers Discord (+ aujourd'hui) | `data/run_history.jsonl` |
| Collectes effectuées (+ aujourd'hui) | `data/run_history.jsonl` |

`run_history.jsonl` est un **journal cumulatif** : `main.py` y ajoute une
ligne JSON à la fin de chaque collecte (profil, horodatage, offres trouvées,
nouvelles, repostées, envoyées à Discord, échecs). Contrairement à
`run_summary.json`, il n'est jamais vidé au lancement d'un nouveau lot : les
totaux restent donc justes. Une ligne illisible est ignorée sans casser les
suivantes. Avant la première collecte enregistrée dans ce journal, le panneau
affiche à titre indicatif le dernier `run_summary.json` du profil. Supprimer
l'historique des offres (`jobs_seen.json`) ne remet pas ces compteurs à zéro.

## Discord (étape 6)

Envoi des offres `nouvelle` et `repostee` via un **webhook** (pas de bot,
pas de mot de passe).

### Mise en place

1. Discord → clic droit sur le salon → **Modifier le salon** →
   **Intégrations** → **Webhooks** → **Nouveau webhook**.
2. Copier l'URL du webhook.
3. La coller dans le champ **URL du webhook** du profil, dans l'interface
   (ou dans `data/profiles/<profil>/discord_webhook.txt`). La variable
   d'environnement `DISCORD_WEBHOOK_URL` reste prioritaire si elle est
   définie.
4. Tester : bouton **Tester le webhook** dans le bloc Discord de l'interface
   (envoie « Hello from GalliJobs Search »), ou
   `python main.py --profile <profil> --discord-test`.

Chaque profil peut pointer vers un salon différent (un salon par
métier...). Le webhook est un secret : il n'est
jamais écrit dans le code, ni loggé en entier. S'il est exposé, supprimez-le
dans Discord et créez-en un autre.

Pour tracer le routage sans dévoiler le secret : le journal indique
l'**identifiant** du webhook utilisé (`Discord : webhook chargé depuis
discord_webhook.txt (id 1582070832060964969).`), jamais le jeton qui le
suit. Quand deux profils partagent la même URL, l'interface le signale sous
le champ du webhook : la pastille affiche **« partagé avec <profils> »** au
lieu de « configuré » — deux profils sur le même webhook envoient leurs
annonces dans le même salon.

### Mise en page

**Un message par offre** :

```
🔗 Annonce https://…                  ← dans le message : aperçu du site par Discord
🎯 Titre : Titre de l'offre (cliquable)
🏢 Entreprise : …
📍 Lieu : …
📄 Contrat : Temps plein / Contrat / Stage…
💰 Salaire : …
💻 Télétravail : Oui / Non / Partiel / NC
🌐 Source : Indeed, LinkedIn
⭐ Score : 91/100
📝 Descriptif :
Extrait de l'annonce (environ 800 caractères)… [Cliquez pour voir la suite]
```

Chaque information est sur **sa propre ligne** (pas en colonnes). Précisions :

- **Descriptif** : le libellé `📝 Descriptif :` est seul sur sa ligne et le
  texte commence en dessous. L'extrait est limité à
  `DISCORD_DESCRIPTION_MAX_CHARS` (800 caractères, soit un paragraphe).
  S'il est tronqué, il se termine par « … » puis par un lien
  **[Cliquez pour voir la suite](…)** vers l'annonce.
- **Lien** : l'URL brute est placée dans le message (hors embed) pour que
  Discord génère l'aperçu du site, comme un lien collé à la main. Le titre
  de l'offre reste cliquable.
- **Score** : affiché sur 100 (score brut ÷ 1,6, plafonné à 100) ; le score
  brut et son détail restent dans les colonnes `score` et `score_details`
  du CSV.
- **Contrat** : les plateformes n'exposent pas CDI/CDD ; traduction depuis
  `job_type` (Temps plein, Temps partiel, Contrat / Freelance, Stage,
  Intérim...). « Non précisé » si absent. Pour LinkedIn, le type est lu sur
  la fiche (« Type d'emploi » : Stage / Alternance, Temps plein, Intérim...).
- **Salaire** : montants fournis par la plateforme ; pour LinkedIn, la fiche
  n'en donne pas, il est déduit de la description quand elle cite un montant
  **avec sa période** (« 2 200 € brut mensuel », « 35 000 € / an »).
- **Télétravail** : `Partiel` si un type hybride est fourni, `Oui` si
  l'offre est marquée remote ou que l'annonce cite un télétravail complet
  (« 100 % télétravail », « intégralement en télétravail »), `Non` sinon,
  `NC` si l'information manque. La détection est celle du filtre métier
  (`filters.remote_mode_of`), l'affichage reste donc cohérent avec les
  offres retenues.
- **Lieu** : ville + région, sans code postal (non fourni par les sites ;
  Indeed renvoie un code interne, pas le département).
- **Descriptif** : extrait nettoyé du markdown/HTML, tronqué à 380
  caractères.
- **Pied de page** : `JobSpy · profil <profil> · publiée le <date>`. Le nom
  du profil indique de quel univers vient l'annonce, même si plusieurs
  profils postent dans le même salon.

### Règles d'envoi (`config.py`)

- seules les offres `nouvelle` et `repostee` sont envoyées (jamais les
  `deja_vue`) ; l'envoi Discord n'est pas une option désactivable dans
  l'interface ou le lancement web ;
- score minimum : `DISCORD_MIN_SCORE` (30 par défaut, réglable dans
  l'interface ; mets 0 pour tout envoyer) ;
- **aucune limite de nombre** : toutes les offres nouvelles/repostées
  au-dessus du score minimum partent, de la mieux notée à la moins bonne, avec
  une pause de `DISCORD_DELAY_SECONDS` (2 s) entre deux messages pour
  respecter la limite de débit Discord (30 messages/minute).

Si l'envoi échoue totalement (réseau, webhook invalide), l'historique
n'est **pas** sauvegardé : les offres seront retentées au prochain
passage. En cas d'échec partiel, les offres déjà parties sont mémorisées,
les autres restent visibles dans le CSV mais ne sont pas renvoyées. Une
erreur 429 (limite Discord) est retentée une fois automatiquement.

## Sources

### Via JobSpy
- **LinkedIn, Indeed, Glassdoor, HelloWork**. HelloWork est français et
  renvoie souvent une localisation avec le département.
- Les descriptions sont récupérées pour **Indeed, Glassdoor, HelloWork**
  (JobSpy), **Profil Culture, AFJV et ArtStation** (fiches ou
  API), **WTTJ** (résumé/profil/missions de l'API), **APEC** et **Jooble**
  (extraits). Les **offres LinkedIn retenues** font l'objet d'un fallback
  direct après filtrage, car JobSpy est souvent bloqué par un 429 sur les
  pages de détail.
- Un délai dépassé sur une fiche HelloWork (curl 28, ~15 s) ne bloque pas la
  collecte : ces échecs sont regroupés en **un seul avertissement par
  passage** (« fiches non téléchargées »), avec le nombre de fiches par site.
  La ligne brute de JobSpy pour chaque fiche n'est plus recopiée dans les
  journaux.

### Sources hors JobSpy (`custom_sources.py`)
- **Welcome to the Jungle (`wttj`)** : recherche via l'index Algolia public
  du site, filtrée sur les offres en France. Les descriptions sont
  reconstituées à partir du résumé, du profil et des missions renvoyés par
  Algolia (pas de requête sur chaque fiche).
- **Profil Culture (`profilculture`)** : parcours des pages de listes
  récentes puis lecture des fiches pour la description, le salaire et le
  télétravail. La pagination s'arrête à `HOURS_OLD` (et au plus
  `PROFILCULTURE_MAX_PAGES` pages).
- **AFJV (`afjv`)** : lecture du flux RSS récent (les 20 dernières
  annonces) **et de la page métier Infographie 2D/3D**, puis des fiches pour
  la description complète, la société, le contrat et la ville.
- **APEC (`apec`)** : appel de l'API JSON
  `/cms/webservices/rechercheOffre`, tri par date. Cette API est protégée par
  **DataDome** : le cookie `datadome` est lié à l'IP et à l'empreinte TLS/HTTP
  du navigateur, donc un cookie rejoué depuis `requests`/`curl_cffi` est
  refusé (`403`). GalliJobs ouvre donc par défaut un **navigateur silencieux**
  via Playwright (le navigateur par défaut de Windows, sinon Edge, Chrome ou
  Opera installé ; sinon Chromium ou Firefox
  avec `playwright install chromium`/`firefox`) : la fenêtre est **masquée**
  (le navigateur reste un vrai navigateur, non détecté comme headless) et
  exécute la requête dans
  le contexte JavaScript de la page ; la recherche aboutit et le cookie
  DataDome est conservé dans `data/apec_browser_profile/`. Si un captcha
  apparaît, relancez avec `APEC_BROWSER_SILENT=0` pour afficher la fenêtre et
  le valider. La description renvoyée par
  l'API est tronquée (environ 283 caractères) ; la fiche détaillée reste
  protégée par DataDome et n'est pas contournée. Le mode HTTP/cookie reste
  disponible avec `APEC_USE_BROWSER=0`.
  Si le navigateur ne démarre pas parce qu'un processus du profil est resté
  ouvert, GalliJobs ferme ces processus et **réessaie une fois** ; d'autres
  navigateurs sont essayés avant de basculer sur le repli HTTP (même reprise
  pour Jooble).
- **Jooble (`jooble`)** : recherche sur `fr.jooble.org` en utilisant
  `REFERENCE_CITY` comme lieu. Le site est protégé par **Cloudflare** :
  GalliJobs ouvre un **navigateur silencieux** via Playwright (fenêtre
  masquée) et lit les
  cartes de résultats ; le profil `data/jooble_browser_profile/` conserve la
  validation Cloudflare. Les descriptions
  correspondent à l'extrait affiché par Jooble dans les résultats.
- **ArtStation Jobs (`artstation`)** : API publique JSON
  `/api/v2/jobs/public/jobs.json`. La recherche utilise
  le paramètre `query` et pagine par 30 résultats. Les champs `title`,
  `description`, `company_name`, `recruitment_localities`, `work_remotely`,
  `job_type`, `salary_range` et `apply_link` sont convertis au schéma commun.
  Une erreur réseau passagère (DNS, connexion) est **réessayée une fois**
  avant d'abandonner la page.

Les offres de ces sources passent ensuite par le **même pipeline** :
déduplication, filtres métier, filtre de distance, scoring, historique et
Discord.

### Limites et pannes
- **APEC / DataDome** : par défaut GalliJobs utilise un vrai navigateur
  (le navigateur par défaut de Windows, sinon Edge, Chrome, Opera, Chromium ou
  Firefox via Playwright) pour
  obtenir un cookie DataDome valide et interroger l'API. La fenêtre est
  **masquée** (collecte silencieuse) ; ne fermez pas le
  processus du navigateur pendant la collecte. Si APEC est bloqué :
  1. relancez la collecte avec `APEC_BROWSER_SILENT=0` : la fenêtre s'affiche,
     validez le captcha si nécessaire, puis relancez normalement ;
  2. relancez la collecte : le profil `data/apec_browser_profile/` conserve
     le cookie ;
  3. si le blocage persiste, supprimez ce profil (il sera recréé) ou
     utilisez le mode HTTP de secours (`APEC_USE_BROWSER=0`) avec un cookie
     placé dans `data/apec_cookie.txt` ou la variable `APEC_COOKIE` (mode
     avancé, sans champ dans l'interface) ;
  4. en dernier recours, décochez APEC : les autres sources continuent.
  Les échecs APEC sont aussi repris dans le **Journal d'activité** du profil
  (bas des réglages) avec le message complet et les actions utiles.
  La collecte planifiée doit tourner dans une session Windows ouverte : un
  navigateur ne peut pas démarrer dans une session déconnectée, APEC est alors
  ignoré.
  Le cookie manuel n'est jamais écrit dans `settings.json` ni affiché dans
  les logs.
- **WTTJ** : les identifiants Algolia sont publics mais peuvent être
  renouvelés par le site ; en cas d'erreur 401/403, mettez à jour
  `WTTJ_ALGOLIA_APP_ID` / `WTTJ_ALGOLIA_API_KEY`.
- **Jooble / Cloudflare** : Jooble est protégé par Cloudflare et nécessite
  un vrai navigateur (pas headless), masqué par défaut. Si la
  vérification de sécurité persiste, relancez avec
  `JOOBLE_BROWSER_SILENT=0`, validez-la, puis relancez ; supprimez
  `data/jooble_browser_profile/` pour repartir d'un profil vierge. La source
  est ignorée pour le run si le navigateur ne démarre pas.
- **Profil Culture / AFJV** : le HTML peut évoluer ; les sélecteurs sont
  centralisés dans `custom_sources.py` et les tests couvrent le mapping.
- Ces collectes sont destinées à un **usage personnel** : respectez les
  conditions d'utilisation et les fichiers `robots.txt` de chaque site, et
  gardez une fréquence raisonnable.

## Planification des collectes

Un raccourci est créé pour chaque profil et écrit le résultat dans
`logs/collecte_<profil>.log` :

- `Collecte_<profil>.bat` (créé avec le profil ; sur une installation neuve,
  `Collecte_exemple.bat` est déjà présent) ;
- les profils personnels (exemple, autre, etc.) ne sont pas livrés :
  leurs scripts apparaissent quand vous les créez.

### Planificateur Windows (recommandé si le PC reste allumé)

**Depuis l'interface**, bloc **Planification** : chaque profil a sa propre
fréquence (en heures) ; aucune heure de départ n'est stockée. Cliquez sur
**Appliquer la fréquence** pour (re)programmer **la tâche Windows du profil
affiché** : elle démarre environ 1 minute plus tard, puis se répète 24 h/24.
Lorsque plusieurs profils sont programmés ensemble, ils sont décalés de
10 minutes les uns des autres. Les autres profils ne sont pas touchés : leur
tâche et leur chrono continuent.

Les tâches passent par `Lancer_collecte_cachee.vbs` : le script de collecte
garde sa console cachée (sa sortie continue d'alimenter
`logs/collecte_<profil>.log`) et **aucune fenêtre ne s'affiche** pendant une
collecte planifiée. Le passage reste visible dans le **Gestionnaire des
tâches** (onglet « Détails » : `python.exe`, ligne de commande
`main.py --profile <profil>`) et dans le Planificateur de tâches
(`GalliJobs Search - <profil>`).

La fréquence est enregistrée dans le `settings.json` du profil
(`"schedule": {"interval_hours": N}`). **Enregistrer les modifications**
applique automatiquement la fréquence si elle a changé ou si la tâche Windows
du profil manque ; le bouton **Appliquer la fréquence** permet de forcer une
reprogrammation. La carte **Fréquence** affiche la **fréquence
actuelle** du profil et la prochaine exécution réelle lue dans le
Planificateur de tâches Windows :

**Collecte manuelle : le chrono repart de zéro.** Un clic sur **Lancer une
recherche maintenant** recale la tâche Windows concernée : la prochaine
exécution planifiée devient **« maintenant + fréquence du profil »**.

- collecte **d'un seul profil** → seul son chrono est remis à zéro ;
- collecte **tous les profils** → chaque profil actif est recalé (décalage de
  10 minutes entre profils pour ne pas les lancer ensemble) ;
- seules les tâches **déjà programmées** sont recalées (une collecte manuelle
  ne crée pas de tâche pour un profil jamais planifié). La carte est
  rafraîchie immédiatement après le lancement.

Le panneau **Activité** indique si le passage a été *lancé depuis l'interface*
ou *par le planificateur Windows*, ainsi que la séquence des profils. Deux
collectes ne peuvent pas se chevaucher : un verrou (`data/collecte.lock`) fait
attendre la seconde (jusqu'à 15 min) puis l'ignore si la première dure trop
longtemps, avec une ligne explicite dans le journal.

**Vérifier qu'aucune collecte ne s'accumule.** Trois garde-fous sont en place
et contrôlables :

- les tâches Windows sont en **`MultipleInstancesPolicy = IgnoreNew`** : un
  déclenchement qui tombe pendant une collecte déjà en cours est **ignoré**,
  pas mis en file d'attente ;
- **`StartWhenAvailable = False`** : les exécutions manquées (PC éteint,
  veille) ne sont **pas rejouées** ; le Planificateur les compte simplement
  dans « exécutions manquées » ;
- le **verrou** `data/collecte.lock` empêche deux profils de tourner ensemble
  (le second attend, puis s'arrête après 15 min).

Commande de contrôle :

```powershell
python diagnose_schedule.py            # fenêtre de 6 h
python diagnose_schedule.py --hours 24
```

Elle affiche, pour chaque tâche, dernier/prochain lancement, fréquence,
**exécutions manquées**, politique d'instances, puis le verrou, les processus
`main.py` réellement vivants (actif / en attente) et un **verdict**
(`✅ pas d'accumulation` ou la liste des problèmes). La carte **Fréquence**
indique la prochaine collecte planifiée ; pour le détail des exécutions
manquées, de la politique d'instances et du démarrage sur batterie, utilisez
`diagnose_schedule.py`.

- **Planification en attente. ⚠️ Attention, veille inactive !** : la tâche de
  ce profil n'existe pas (ou a été supprimée) ; il faut cliquer sur
  **Appliquer la fréquence** ;
- **Fréquence actuelle : toutes les heures** (par exemple) : fréquence
  enregistrée pour le profil, suivie de « Prochaine recherche à HHhMM (dans …) ».

Chaque profil reçoit automatiquement son script `Collecte_<profil>.bat` à sa
création ; au démarrage, l'interface recrée ceux qui manquent. La fréquence
est lue dans la section `schedule` du `settings.json` du profil.

En ligne de commande :

```powershell
cd c:\GalliJobs_Search\JobAggregator
powershell -ExecutionPolicy Bypass -File .\Planifier_collecte.ps1

# Vérifier sans créer les tâches :
powershell -ExecutionPolicy Bypass -File .\Planifier_collecte.ps1 -WhatIf

# Forcer la même fréquence pour tous les profils :
powershell -ExecutionPolicy Bypass -File .\Planifier_collecte.ps1 -Heures 3

# Un seul profil (les autres tâches ne sont pas touchées) :
powershell -ExecutionPolicy Bypass -File .\Planifier_collecte.ps1 -Profils exemple

# Un seul profil en supprimant les tâches des autres profils :
powershell -ExecutionPolicy Bypass -File .\Planifier_collecte.ps1 -Profils exemple -Exclusif
```

Chaque profil garde sa propre fréquence (par exemple un profil toutes les
heures, un autre toutes les 3 heures). « Appliquer la fréquence » ne reprogramme
que le profil affiché : les autres gardent leur tâche et leur chrono. Le profil
affiché démarre ~1 minute après l'application ; lorsque le script programme
plusieurs profils ensemble, leurs départs sont décalés de 10 minutes pour ne
pas solliciter LinkedIn en même temps. Le script supprime aussi les tâches
sans profil correspondant.

Suppression :

```powershell
schtasks /Delete /TN "GalliJobs Search - exemple" /F
schtasks /Delete /TN "GalliJobs Search - exemple-2" /F
schtasks /Delete /TN "GalliJobs Search - exemple-3" /F
```

À savoir : le PC doit être allumé (et la session ouverte) pour que les
tâches s'exécutent ; si une collecte du même profil tourne encore, Windows
ne la relance pas. Chaque collecte envoie automatiquement sur Discord.

## Remarques

- La collecte peut prendre plusieurs minutes : les descriptions complètes sont
  téléchargées pour chaque offre (indispensable au scoring).
- Glassdoor peut échouer ou renvoyer peu de résultats selon l'heure :
  l'échec d'un site n'empêche pas les autres de fonctionner.
- LinkedIn renvoie souvent des erreurs 429 (limitation de débit) sur les
  pages de détail ; c'est pourquoi JobSpy n'est pas chargé de récupérer
  leurs descriptions. Les offres LinkedIn **retenues après filtrage** sont
  retentées par un fallback direct (`collector.enrich_missing_descriptions`)
  qui interroge la **fiche invitée**
  `linkedin.com/jobs-guest/jobs/api/jobPosting/<id>` : elle renvoie le bloc
  « À propos de l'offre d'emploi » (`div.show-more-less-html__markup`) sans
  passer par la page complète, qui répond presque toujours 429. Le parsing
  prévoit des replis (titre « À propos de l'offre d'emploi », données
  structurées `JobPosting` en JSON-LD). Les appels sont espacés d'au moins
  5 s, réessayés après 6 s puis 15 s en cas de 429/999, et la série est
  abandonnée pour le passage en cours après deux offres bloquées d'affilée.
  Si LinkedIn bloque malgré tout, l'offre reste collectée sans description.
  **Champs LinkedIn** : la fiche ne donne ni contrat, ni salaire, ni
  télétravail au moment de la collecte. Le fallback lit donc sur la fiche
  les critères « Type d'emploi » et en déduit le contrat : `Temps plein` →
  temps plein, `Temps partiel` → temps partiel, `Contrat` → CDD, `Intérim`
  → intérim, `Stage` → stage, `Freelance` → freelance. Un libellé **combiné**
  garde toutes ses familles : `Stage / Alternance` → stage **et** alternance,
  `Contrat / Freelance` → CDD **et** freelance ; l'offre est conservée dès
  que l'une des deux est autorisée par le profil. Il complète aussi, depuis la
  description récupérée, le **télétravail** (« intégralement en
  télétravail » → `Remote`) et le **salaire** lorsqu'un montant est cité avec
  sa période (`2 200 € brut mensuel` → 2 200 EUR / monthly). Un montant
  isolé n'est jamais retenu. Comme ces informations arrivent après le
  filtrage, le filtre métier est **rejoué** ensuite (« Filtrage après
  descriptions ») : une offre dont la description révèle un stage ou un
  intérim exclu est écartée avant l'envoi Discord.
  Indeed, Glassdoor, HelloWork, WTTJ, Profil Culture et AFJV fournissent les
  descriptions ; APEC fournit un extrait tronqué. Un 429 sur une recherche
  LinkedIn peut survenir **après** que JobSpy a déjà récupéré une partie des
  résultats : les termes suivants sont donc toujours interrogés. Le journal
  d'activité regroupe les messages d'un même site en **une seule ligne** par
  passage, tout en conservant le détail brut de JobSpy. Réessayez plus tard
  ou configurez `PROXIES` si le blocage persiste.
- APEC est protégé par DataDome : le mode navigateur (par défaut) est
  nécessaire, avec Edge, Chrome, Opera, Chromium ou Firefox. Si aucun
  navigateur ne démarre, la source est ignorée pour
  le run et le log indique la cause ; les autres sources continuent. Voir
  « APEC / DataDome ».
