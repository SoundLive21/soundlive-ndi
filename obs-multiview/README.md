# SoundLive NDI Multiview — 0.2.0

Module natif pour **OBS Studio 32**, Windows 11 x64 et Ubuntu 24.04 x86_64,
ainsi que **OBS Studio 33.0.3** sous Ubuntu 26.04 x86_64. Son affichage est indépendant de la
scène Programme : aucune scène ou source OBS n'est créée, modifiée ou supprimée.

## Installation des artefacts

Dans GitHub > Actions > **OBS 32 - SoundLive NDI Multiview**, sélectionner une
exécution réussie et télécharger l'artefact de sa plateforme. Décompresser
l'ensemble dans un dossier vide.

Prérequis : OBS Studio 32 et NDI Runtime 6 x64 installés. On peut conserver
DistroAV ; il est nécessaire pour identifier les sources NDI déjà configurées
dans OBS et pour les indicateurs TALLY, mais pas pour la découverte ou la
réception réseau. Aucun SDK n'est nécessaire sur la machine de régie.

### Windows 11

Fermer OBS. Dans PowerShell **administrateur**, depuis le dossier décompressé :

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\install-windows.ps1
```

Si OBS est installé ailleurs, ajouter `-ObsRoot "D:\Applications\obs-studio"`.
Le script ne copie que la DLL du multiview dans le répertoire des plugins OBS.
Pour désinstaller, ajouter `-Uninstall` au même appel.

### Ubuntu 24.04

Fermer OBS, ouvrir un terminal dans le dossier décompressé :

```bash
bash install-ubuntu.sh
```

Désinstaller : `bash install-ubuntu.sh --uninstall`.
Le script installe uniquement le module dans le répertoire des plugins OBS de
l'utilisateur. Installer le runtime NDI 6 Linux séparément (libndi.so.6 dans un
chemin accessible au chargeur, ou NDI_RUNTIME_DIR_V6).

### OBS 33.0.3 — Ubuntu 26.04

Télécharger l'artefact OBS33, le décompresser, fermer OBS et lancer :

```bash
bash install-ubuntu-obs33.sh
```

Le nouvel installateur utilise le dossier XDG_DATA_HOME d'OBS 33. Pour un
OBS Flatpak, utiliser `bash install-ubuntu-obs33.sh --flatpak` : le binaire
natif n'est pas garanti compatible avec Flatpak et le script vérifie les
bibliothèques dans le sandbox avant de tenter l'installation. Le mode Snap
n'est pas pris en charge. L'ancien binaire du multiview est sauvegardé.

## Utilisation

- Dans OBS, menu **Outils > SoundLive NDI Multiview**.
- Au premier démarrage, ouverture automatique en plein écran sur le troisième
  moniteur selon l'ordre détecté par Qt. Si le moniteur n'est pas branché, le
  lancement automatique attend sa disponibilité. Le menu permet toujours une
  ouverture manuelle en fenêtre. Choisir le moniteur par son nom dans la barre
  de commandes ; sa sélection est conservée.
- **LOW** (par défaut) : demande NDI de basse bande passante.
- **HIGH** : NDI haute bande passante / pleine résolution de la source.
- **AUTO** : LOW dans la mosaïque, HIGH sur la caméra agrandie.
- **Mosaïque** : double-clic sur une caméra pour l'agrandir ou revenir à la mosaïque.
- **Régie** : deux grandes images en haut, avec la caméra sélectionnée à gauche
  et le retour NDI de la sortie DistroAV à droite. Cliquer sur une vignette
  sélectionne une caméra sans modifier le Programme OBS. Les vignettes restent
  toutes accessibles en bas. Le mode, la caméra et le choix de sortie sont conservés.
- **Sortie programme** : choisir Automatique (détection de la sortie principale
  DistroAV de cette machine d'après son nom) ou sélectionner explicitement le flux
  NDI de sortie. Il s'agit d'une réception NDI réelle ; si la sortie DistroAV est
  arrêtée ou non découverte, le retour indique l'absence de signal. Le retour
  est exclu de la mosaïque pour éviter un doublon. En AUTO, caméra sélectionnée
  et retour programme demandent HIGH, les autres caméras demandent LOW, sauf
  réglages de qualité individuels. Aucune action sur le direct ou les scènes.
- Clic droit : qualité individuelle LOW, HIGH, ou suivre la qualité globale.
  Une qualité individuelle explicite est prioritaire, même en AUTO.
- **Sources OBS uniquement** : ne montre que les sources DistroAV (identifiant
  `ndi_source`) réglées dans la collection OBS en cours. Par défaut : toutes les
  sources découvertes sur le réseau, plus les sources OBS enregistrées.
- Rouge : source NDI visible dans le Programme OBS ; vert : source visible
  dans l'Aperçu en mode Studio. Rouge prioritaire ; orange : absence de vidéo
  hors Programme/Aperçu. Les groupes et scènes imbriquées sont parcourus.
- L'afficheur ne transmet jamais son propre TALLY ni son audio vers OBS ou vers
  les caméras. Pendant une transition, le TALLY affiché est celui des scènes
  courantes, pas une analyse image par image de la transition.
- **F11** : plein écran/fenêtre ; **Échap** : retour mosaïque puis sortie du
  plein écran ; **M** : masquer/afficher les commandes.
- Les sources réseau disparues sont retirées après cinq secondes de grâce.
  Les sources configurées dans OBS restent affichées pendant une coupure.
  Un signal sans image pendant trois secondes est marqué perdu.
- Les réglages de qualité, par caméra, écran, filtre et lancement sont
  mémorisés dans la configuration du module. Fermer la fenêtre arrête les
  récepteurs vidéo ; la rouvrir redémarre la réception.
- Jusqu'à 32 sources simultanées ; au-delà, le statut indique la limite.
  Les vignettes gardent leurs proportions, y compris les caméras portrait.

**Bande passante :** les modes LOW et HIGH modifient réellement le réglage
de bande passante des récepteurs NDI indépendants. LOW ne fixe pas une
résolution précise : le flux de prévisualisation dépend de l'émetteur. Pour
le changement de mode, le récepteur est recréé ; une brève coupure d'image
est possible. Des récepteurs supplémentaires consomment du réseau et du CPU.
Sur un switch 1 Gbit/s, démarrer en LOW ou AUTO, particulièrement avec plusieurs
caméras NDI HX/Full NDI. Les images sont limitées à environ 30 traitements/s,
les copies de vignettes à 960×540 et les images agrandies à 1920×1080.
Les informations affichées représentent la résolution et la cadence
nominale du flux reçu (pas une mesure de latence réseau ou de débit).

## Compilation

Les workflows compilent avec les headers et les bibliothèques d'OBS **32.0.0** ou **33.0.3**
et les en-têtes NDI 6. Les binaires ne contiennent ni runtime NDI, ni Qt,
ni DLL/libobs d'OBS. Ils utilisent les dépendances installées avec l'OBS hôte.

Pour une compilation locale, installer CMake 3.28+, un compilateur C++17,
le kit de développement OBS 32 (libobs et obs-frontend-api), le Qt6 compatible
avec son OBS et les en-têtes du SDK NDI 6. Exemple générique :

```bash
cmake -S obs-multiview -B obs-multiview/build \
  -DCMAKE_PREFIX_PATH="/chemin/obs32-dev;/chemin/Qt6" \
  -DNDI_SDK_INCLUDE_DIR="/chemin/NDI SDK/include" \
  -DCMAKE_BUILD_TYPE=Release
cmake --build obs-multiview/build --config Release --parallel
ctest --test-dir obs-multiview/build -C Release --output-on-failure
cmake --install obs-multiview/build --config Release --prefix obs-multiview/package
```

Les tests de la disposition et de la politique LOW/HIGH/AUTO ne nécessitent
aucune installation OBS ou NDI :

```bash
cmake -S obs-multiview -B obs-multiview/test-build -DSOUNDLIVE_MULTIVIEW_TEST_ONLY=ON
cmake --build obs-multiview/test-build
ctest --test-dir obs-multiview/test-build --output-on-failure
```

## Validation sur une régie

1. OBS 32, DistroAV et deux sources (S21/iPad) ; démarrer sans troisième écran.
2. Connecter un troisième moniteur, vérifier la fenêtre dédiée et changer
   d'écran dans la liste ; relancer OBS et vérifier la mémorisation.
3. Démarrer/arrêter une caméra ; vérifier découverte, retrait et reconnexion.
4. Passer LOW/HIGH/AUTO et agrandir une caméra ; vérifier la résolution affichée
   et que la résolution de la source Programme OBS reste inchangée.
5. Activer/désactiver le mode Studio, tester les scènes imbriquées et les
   sources masquées ; vérifier les couleurs.
6. Fermer et rouvrir le multiview ; vérifier l'absence de réception persistante
   dans les statistiques réseau et l'absence de changement de scène OBS.
7. Tester 4, 6, 9 et 16 flux, surveiller CPU et réseau avant une prestation.

Le premier essai réel du plugin dans OBS avec des émetteurs NDI et plusieurs
écrans reste indispensable avant son utilisation en production.

