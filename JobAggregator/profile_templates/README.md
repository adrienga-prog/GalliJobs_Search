# Modèles de profils livrés

Ce dossier est **versionné** : il contient les profils d'exemple livrés avec
GalliJobs Search. Il ne contient **aucune donnée personnelle**.

- `exemple/settings.json` est copié au premier démarrage d'une installation
  neuve vers `JobAggregator/data/profiles/exemple/`. Le profil est **vierge** :
  aucun terme de recherche, aucun mot-clé (autorisé ou interdit) et aucun
  scoring. Seuls les réglages génériques sont livrés (quelques sites fiables,
  France, filtres contrat/durée/télétravail par défaut, fréquence 24 h).
- Le profil créé est un profil **normal** : il peut être renommé, dupliqué,
  désactivé ou supprimé depuis l'interface, comme n'importe quel autre profil.
  L'application impose simplement qu'il reste au moins un profil.
- Après suppression, il n'est **pas recréé** : un marqueur
  (`data/.profiles_initialized`) conserve le fait que l'initialisation a déjà
  eu lieu.

Pour livrer un nouveau modèle, ajoutez un dossier ici (par exemple
`mon-modele/settings.json`). Les profils réellement utilisés restent dans
`JobAggregator/data/profiles/`, exclu de Git : ils ne sont jamais publiés.
