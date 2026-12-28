# GalliJobs Search

GalliJobs Search rassemble les offres d'emploi de plusieurs sites, les filtre
selon vos critères, les score, puis envoie les nouvelles offres sur votre
Discord.

C'est une veille automatique : vous définissez une fois vos recherches, le
programme interroge les sites à votre place, écarte le bruit et vous prévient
uniquement des annonces qui vous correspondent.

> **Windows 10/11**, Python 3.10+. Interface et données 100 % locales, aucun
> compte sur les sites n'est nécessaire. La collecte s'appuie sur la
> bibliothèque open-source [JobSpy](https://github.com/speedyapply/JobSpy)
> (licence MIT) pour LinkedIn, Indeed, Glassdoor et HelloWork.

**Sommaire** — [Présentation](#présentation) · [Installation](#installation) ·
[Démarrage](#démarrage) · [Profils](#profils) · [Recherche](#recherche) ·
[Filtres et scoring](#filtres-et-scoring) · [Planification](#planification) ·
[Discord](#discord) · [Collecte](#collecte) · [Journaux](#journaux) ·
[Backoffice](#backoffice) · [Fichiers](#fichiers)

## Présentation

Fini les dizaines d'onglets ouverts chaque matin : décrivez vos recherches une
fois, et GalliJobs Search fait le tour des sites pour vous. Il écarte les
annonces hors sujet, garde les plus pertinentes et vous les envoie sur Discord
dès qu'elles paraissent.

Chaque collecte suit le même chemin, sans intervention :

1. vos termes de recherche partent sur tous les sites sélectionnés ;
2. les doublons d'une plateforme à l'autre sont éliminés ;
3. vos filtres s'appliquent (mots-clés, contrat, durée, télétravail, distance,
   exclusions) ;
4. chaque offre restante reçoit une note selon votre barème (titre,
   description, malus) ;
5. les nouvelles offres au-dessus du score minimum arrivent sur Discord.

- **Un profil par recherche** : un métier ou un univers par profil, chacun ses
  réglages, son historique et son webhook
  Discord.
- **Très peu de bruit** : mots-clés autorisés et interdits, contrat, durée,
  télétravail, distance et score minimum : seules les annonces qui vous
  correspondent vraiment arrivent.
- **Aucun doublon sur Discord** : une annonce déjà envoyée n'est pas renvoyée ;
  seules les offres nouvelles — ou republiées avec une date plus récente —
  arrivent.
- **Tout reste sur votre PC** : l'interface et les données sont locales.

## Installation

Double-cliquez sur `GalliJobs_Search_INSTALL.bat` (à la racine du dépôt) et
laissez-vous guider : l'installateur crée l'environnement Python isolé
(`.venv`) et installe les dépendances.

### Télécharger depuis GitHub

1. Ouvrez la page du dépôt :
   [github.com/adrienga-prog/GalliJobs_Search](https://github.com/adrienga-prog/GalliJobs_Search).
2. Cliquez sur le bouton vert **Code**, puis sur **Download ZIP**.
   
3. Extrayez l'archive (clic droit → **Extraire tout…**), par exemple dans
   `C:\GalliJobs_Search`.
4. Double-cliquez sur `GalliJobs_Search_INSTALL.bat` et suivez les étapes.

Mise à jour : elle est **proposée**, pas imposée. L'interface lit le fichier
`VERSION` du dépôt à chaque démarrage puis toutes les heures ; quand une
version plus récente paraît, un bandeau l'annonce avec **Installer maintenant**
(et **Plus tard**). L'installation s'exécute dans une **fenêtre de console**
visible (progression et sortie de l'installateur), puis l'icône redémarre. La
pastille **Mise à jour** du header affiche la version
installée : un clic vérifie tout de suite le dépôt et dit si le programme est
à jour, ou pourquoi la vérification a échoué. Aucune installation n'est
automatique : c'est toujours toi qui cliques. Mise à jour manuelle équivalente :
archive récente + son `GalliJobs_Search_INSTALL.bat` → **Mettre à jour**, ou
`git pull` dans une installation Git.

### Mises à jour

- **Proposition** : bandeau en haut de la page, *Installer maintenant* ou
  *Plus tard* (report de six heures). Rien ne s'installe sans ce clic.
- **Vérification** : à chaque démarrage (sans attendre) puis toutes les heures.
  La pastille du header permet de vérifier à la demande et de lire la dernière
  vérification ou l'erreur réseau dans son infobulle.
- **Jamais pendant une collecte** : la mise à jour attend la fin du passage en
  cours. Un dossier Git avec des modifications locales n'est jamais écrasé.
- **Données conservées** : profils, historiques, webhooks, journaux et
  environnement Python restent en place ; seuls les fichiers du programme sont
  remplacés.
- **Journaux** : `logs/update.log` (chaque étape de l'installation et la
  sortie de l'installateur), `logs/interface.log` et le journal de débogage
  `logs/debug.log`, qui suit le processus de l'interface (vérifications,
  erreurs réseau). Un **journal permanent** `logdev_temp/gallijobs.log`, à la
  racine de l'installation, enregistre tout (niveau technique) sans réglage :
  c'est celui à ouvrir quand l'interface ne répond plus.
- **État** : `JobAggregator\data\update\` (propre à l'installation, donc deux
  copies du programme ne se gênent pas).

À la fin, lancez `Demarrer_interface.bat` (ou le raccourci **GalliJobs
Search**) : une icône apparaît dans la zone de notification et l'interface
s'ouvre sur `http://127.0.0.1:8000`.

Désinstallation : raccourci **Désinstaller GalliJobs Search** sur le Bureau,
menu Démarrer → **GalliJobs Search** → **Désinstaller**, ou
`GalliJobs_Search_UNINSTALL.bat`.

## Démarrage

1. Double-cliquez sur `Demarrer_interface.bat` : l'interface démarre sans
   fenêtre, affiche une icône dans la zone de notification et la page s'ouvre
   dans le navigateur.
2. Double-cliquez sur l'icône pour ouvrir les réglages (clic droit : pause,
   reprise, quitter).
3. Choisissez un profil, renseignez vos critères, puis cliquez sur
   **Enregistrer les modifications**.
4. Cliquez sur **Lancer une recherche maintenant (ce profil uniquement)** pour
   une première collecte.

Démarrage automatique à l'ouverture de session : lancez
`Installer_demarrage_interface.ps1`.

## Profils

Un profil représente un métier ou un univers de recherche, avec ses propres
réglages, son historique et son webhook Discord.
Une installation neuve contient un profil `exemple` : une recherche type
boulanger (termes, mots-clés autorisés et interdits, malus, scoring) à
adapter ou à supprimer.

- **+ Nouveau** : crée un profil vierge.
- **Favoris** : accès rapide depuis le haut de la page.
- **Exporter / Importer** : **Exporter** ouvre un tableau des profils (une case
  à cocher par profil, avec « Tout sélectionner ») et enregistre dans un fichier
  JSON les réglages et le webhook Discord des profils cochés (un seul profil =
  un fichier de profil ; plusieurs = un export groupé, réimportable tel quel) ;
  **Importer** crée les profils depuis un tel fichier (nom suffixé si le profil
  existe déjà). L'historique, les CSV et le cookie APEC ne sont pas inclus.
- **Supprimer** : déplace le profil dans `data/profiles/.trash` (il peut être
  récupéré).
- **Actif / Inactif** : un profil inactif est exclu de « tous les profils » et
  sa tâche planifiée est supprimée.

## Recherche

- **Sources** : LinkedIn, Indeed, Glassdoor, HelloWork, Welcome to the Jungle,
  Profil Culture, AFJV, APEC, Jooble et ArtStation Jobs.
- **Termes de recherche** : un par ligne. Ils sont envoyés aux sites pour
  trouver des annonces.
- **Pays** : champ géographique. Il sert de localisation pour toutes les
  sources et choisit le site national d'Indeed et de Glassdoor.
- **Ville de référence** et **distance max** : rayon de 0 à 2 000 km autour de
  cette ville ; les offres en télétravail complet ne sont pas concernées.
- **Ancienneté max** : nombre de jours pendant lesquels une offre est encore
  recherchée.
- **Exclusions géographiques** : DOM-TOM, France métropolitaine, Corse ou
  international (3 cases maximum).

## Filtres et scoring

Les termes trouvent les annonces ; les **mots-clés** filtrent ensuite les
annonces collectées (titre, entreprise et description). Les termes sont
toujours autorisés et affichés en gris : inutile de les recopier. Les blocs
**Filtre de pertinence** et **Scoring** sont facultatifs : un profil neuf
démarre avec des listes vides.

- **Mots-clés supplémentaires** : un par ligne (la liste peut rester vide), en
  deux exemplaires — **Titre** et **description**. Un mot-clé trouvé dans le
  titre suffit à garder l'offre ; dans la description, il en faut au moins
  deux. **Générer les mots-clés** propose des variantes à partir des termes et
  des offres déjà collectées, sans connexion Internet : les intitulés vont au
  titre, les outils, permis et le vocabulaire des annonces à la description.
  Une ligne de plusieurs mots est une **expression complète** : elle doit
  figurer telle quelle dans l'annonce, jamais un de ses mots seul, les articles
  définis, partitifs et contractés étant ignorés (« pilote de drone » vaut
  « pilote drone »). Chaque liste de mots-clés et chaque liste de scoring a sa
  case **Expressions complètes uniquement** : cochée, elle ignore les lignes
  qui ne sont qu'un morceau d'un terme de recherche (« opérateur » ne vaut plus
  sans « drone ») et empêche les générateurs de découper une expression en mots
  isolés.
- **Mots-clés interdits** : rejettent une offre dès qu'un mot apparaît, avec
  une liste pour le **Titre** (elle vise aussi l'entreprise) et une pour la
  description.
- **Contrat, durée, télétravail** : filtres indulgents — une offre sans mention
  est conservée.
- **Scoring** : une ligne `mot-clé: points` par critère, dans le titre, la
  description ou en malus (`nucléaire: -50`). Un malus s'écrit avec un signe
  moins ; la forme sans deux-points (`nucléaire -50`) et le moins
  typographique des exemples (`−50`) sont lus de la même façon. Les malus ont
  eux aussi leur liste **titre** et leur liste **description**, chacune ne
  cherche que dans son champ. **Générer un scoring** remplit le barème à
  partir des termes ; les malus restent à saisir à la main. Une ligne
  illisible est signalée à l'enregistrement : rien n'est effacé.

## Planification

- **Fréquence** : nombre d'heures entre deux collectes, propre à chaque profil.
- **Appliquer la fréquence** : crée ou met à jour la tâche Windows du profil,
  qui démarre une minute plus tard puis tourne 24 h/24. Enregistrer applique
  aussi la fréquence si elle a changé.
- Chaque profil a sa tâche `GalliJobs Search - <profil>` ; plusieurs profils
  programmés ensemble sont décalés de 10 minutes.
- Une collecte manuelle remet le chrono du profil à zéro ; deux collectes ne se
  chevauchent jamais.

> Le bloc Fréquence affiche la prochaine exécution réelle. Pour un contrôle
> complet : `python diagnose_schedule.py`.

## Discord

### Créer un webhook

1. Ouvrez Discord et allez dans le serveur où envoyer les offres (un webhook ne
   peut pas être créé dans une conversation privée).
2. Survolez le salon de texte voulu, puis cliquez sur l'icône ⚙️ (ou clic droit
   sur le salon → **Modifier le salon**).
3. Ouvrez l'onglet **Intégrations** → **Webhooks**, puis cliquez sur
   **Nouveau webhook**.
4. Donnez-lui un nom (par exemple **GalliJobs**), vérifiez le salon, puis
   cliquez sur **Copier l'URL du webhook**.
5. Dans GalliJobs Search, collez cette URL dans **URL du webhook Discord (ce profil)**.
6. Cliquez sur **Enregistrer les modifications**, puis sur **Tester le
   webhook** : un message de test doit apparaître dans le salon.

> Il faut la permission « Gérer les webhooks » sur le serveur. Si l'onglet
> **Webhooks** n'apparaît pas, demandez cette permission à l'administrateur.
> L'URL du webhook est un secret : ne la partagez pas. En cas de fuite,
> supprimez le webhook dans Discord et créez-en un nouveau.

Ensuite, un message par offre nouvelle (ou repostée) au-dessus du **score
minimum**, de la mieux notée à la moins bonne. Une offre déjà envoyée n'est
**pas renvoyée** à la collecte suivante : seules les annonces nouvelles — ou
republiées avec une date plus récente — arrivent dans le salon. La **pause
entre messages** évite la limitation Discord. Le webhook est propre au profil ;
sans webhook, la collecte continue sans envoi.

> Guide officiel :
> [Créer un webhook Discord](https://support.discord.com/hc/fr/articles/228383668).

## Collecte

- **Enregistrer les modifications** : bandeau vert en bas, dès qu'un réglage
  change.
- **Lancer une recherche maintenant** : ce profil, ou tous les profils l'un
  après l'autre.
- **Activité serveur** : étapes en cours, durée et journal ; le panneau s'ouvre
  automatiquement au démarrage.
- **Résumé** : offres trouvées, doublons, rejets, nouvelles offres et envois
  Discord, par profil.
- **Arrêter** : stoppe la collecte en cours ; **Relancer** redémarre l'interface
  locale.

> Une collecte complète prend plusieurs minutes.

## Journaux

- **Journal d'activité** (en bas des réglages) : propre au profil, 500 dernières
  entrées (annonces, envois Discord, erreurs). Cliquez sur une ligne pour le
  détail ; **Supprimer (ce journal)** vide le profil courant.
- **Journal de débogage** (pastille en haut) : un clic **télécharge le fichier**
  (`galliJobs-debug.log`) : le journal est activé au besoin et le fichier est
  créé s'il n'existe pas encore. La pastille ne reste pas allumée, l'infobulle
  rappelle l'état ; **Maj+clic** désactive le journal. Messages détaillés dans
  `logs/debug.log`.

## Backoffice

La pastille **Backoffice** ouvre `/admin` : l'aperçu de l'interface à gauche,
l'édition à droite.

- **✏️ Texte** : cliquez sur un titre, un libellé ou un bouton, modifiez son
  texte, puis **Appliquer**.
- **🎨 Couleur** : cliquez sur une zone pour voir les couleurs et les variables
  appliquées, puis changez-les en direct.
- **Thème** : le menu **Sombre / Clair** choisit le thème affiché dans l'aperçu
  **et** celui que vous éditez : les deux thèmes ont leurs propres couleurs,
  indépendantes (par exemple un fond sombre et un fond clair très différents).
- **Enregistrer** écrit `data/ui_theme.json` (`colors` pour le sombre,
  `colors_light` pour le clair) ; **Réinitialiser tout** retrouve l'interface
  d'origine.
- **Accès réservé** : le backoffice et l'enregistrement du thème ne répondent
  qu'à l'appareil dont une carte réseau porte l'adresse MAC autorisée. Depuis
  toute autre machine, la pastille **Backoffice** n'apparaît pas dans le bandeau
  et la page répond 403.

## Fichiers

La carte **Historique** affiche les compteurs du profil : offres déjà vues,
nouvelles offres, envois Discord, collectes et dernière collecte. Elle peut être
vidée (profil courant ou tous les profils).

| Fichier | Contenu |
|---|---|
| `data/profiles/<profil>/settings.json` | Réglages du profil. |
| `jobs_seen.json` | Offres déjà vues et envoyées. |
| `activity.jsonl` | Journal d'activité du profil. |
| `jobs_raw.csv` / `jobs_deduped.csv` / `jobs_filtered.csv` | Offres collectées, dédupliquées puis retenues (UTF-8, lisibles dans Excel). |
| `data/run_history.jsonl` | Historique cumulé des collectes. |
| `logs/aggregator.log` / `logs/debug.log` | Journaux du pipeline. |

---

GalliJobs Search — manuel utilisateur également disponible dans l'interface
(pastille **Aide**, page `web/manual.html`). Documentation technique et
architecture : [`JobAggregator/README.md`](JobAggregator/README.md).

Propulsé par [JobSpy](https://github.com/speedyapply/JobSpy) (licence MIT).
