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



## SoundLive Replay 0.3.0 — expérimental

Cette branche ajoute un replay vidéo seul au mode Régie. Elle ne modifie pas
les applications caméra, le PTZ, le mixage OBS ni les installations existantes.

### Préparer OBS

1. Créer une scène OBS nommée exactement **SoundLive Replay**.
2. Ajouter la source **SoundLive Replay (vidéo seule)**, la laisser visible,
   puis utiliser Transformer → Ajuster à l'écran. Elle sort en 1280 × 720.
3. Ajouter le bandeau REPLAY et, si souhaité, le calque de score actuel.
4. Le son doit rester indépendant : utiliser l'entrée USB de l'Ui24 comme
   périphérique audio global OBS, ou la même source audio existante dans toutes
   les scènes (y compris Replay). Ne pas créer un deuxième mix audio. Vérifier
   le casque et les niveaux en conditions de test.
5. Ouvrir Outils → SoundLive NDI Multiview et choisir Régie.

### Utilisation

- Cocher REPLAY. Les huit premières sources caméra configurées dans OBS
  (ordre alphabétique), ou les huit premières découvertes si aucune n'est
  configurée, passent en HIGH sur les récepteurs existants du multiview.
  Le retour programme sélectionné n'est jamais enregistré.
- Choisir une durée de buffer entre 15 et 120 s et un plafond de 25, 50 ou
  60 images/s. Le plafond ne crée pas d'images absentes de la caméra.
- Laisser le buffer se remplir. La durée réellement disponible est affichée.
- Cliquer CAPTURER (5/10/15/30 s) : fige une action multiangle. Les caméras
  sans image récente sont exclues. Une nouvelle capture remplace la précédente.
- Choisir l'angle, la vitesse, le curseur temporel et APERÇU. PAUSE / APERÇU
  permet de reprendre. Le bouton DIFFUSER bascule le programme OBS sur la
  scène dédiée à partir de la position de lecture. La lecture revient à la
  scène précédente à la fin, ou via DIRECT. Un changement manuel de scène
  interrompt le replay sans reprendre le contrôle de l'antenne.
- Choisir un autre angle durant la lecture : le temps relatif est conservé.
  Les trous importants déclenchent un retour direct plutôt que de laisser
  le programme sur une image figée. Désarmer REPLAY libère le buffer.
  Fermer ou masquer le multiview, ou quitter le mode Régie, le désarme.

### Limites et validation requise

- Aucun nouveau récepteur NDI n'est créé par le Replay. **Le multiview et
  DistroAV restent néanmoins des récepteurs distincts** : cette V1 préserve
  le nombre de connexions actuel, mais n'unifie pas ces deux consommateurs.
  Le passage de LOW à HIGH augmente le débit existant. Ne pas confondre
  « pas de connexion supplémentaire » et « pas de débit supplémentaire ».
- Compression JPEG indépendante (720p, qualité 80) sur un thread par caméra,
  sans encodeur GPU pour le moment. Les files d'attente sont bornées et les
  images abandonnées par le compresseur comptées. Le compteur ne mesure pas
  les pertes réseau ni celles de la caméra.
- Le tampon est limité à 96 Mio compressés par angle (768 Mio pour huit);
  une action figée peut retenir jusqu'à autant en plus; ajouter la RAM des
  images brutes/transitoires et des autres composants d'OBS. La durée
  effective peut donc être inférieure à la durée sélectionnée. Le diagnostic
  affiché ne mesure pas la RAM système ni le GPU.
- Synchronisation sur l'horloge monotone de réception du PC, pas sur les
  horodatages de capture synchronisés des smartphones. Des écarts entre
  angles sont possibles selon la latence de chaque caméra.
- Les changements de scène OBS, la disponibilité de l'encodeur JPEG de Qt
  et la charge avec 2 puis 4 puis 8 appareils doivent être testés sur Windows
  et Ubuntu avant un match. Commencer en 720p25 et vérifier l'audio global
  Ui24, le retour direct, la perte de signal et le contrôle manuel de scènes.
- Pas encore de liste de highlights, export MP4, télécommande PTZ, NVENC,
  ni de synchronisation matérielle. Ne pas utiliser cette branche expérimentale
  en production sans validation.

## Replay distant 0.4.0 — essai sur deux postes

Sur le PC OBS : ouvrir le Multiview, sélectionner Régie et choisir la sortie
programme DistroAV (celle déjà utilisée pour le retour réel). Créer la scène
SoundLive Replay comme en 0.3.0. Choisir 720p / 10 i/s pour commencer, puis
cliquer CONTRÔLE REPLAY DISTANT et choisir l'IPv4 du réseau régie (pas 127.0.0.1
pour un autre PC). Le lien avec code aléatoire est copié dans le presse-papiers.
L'accès distant est désactivé au démarrage ; le port TCP 8775 doit être
accessible uniquement depuis le réseau local de production.

Sur le PC tactile : ouvrir ce lien dans un navigateur récent. Cliquer
OUVRIR MULTIVIEW, déplacer la fenêtre sur le second écran, puis cliquer
PLEIN ÉCRAN. Garder la commande sur l'écran tactile. Aucun OBS ni SDK NDI
supplémentaire à installer. L'interface de commande n'affiche pas la vidéo :
seule la fenêtre Multiview récupère la mosaïque. On peut réouvrir le lien
depuis le bouton REPLAY DISTANT ACTIF · LIEN sur le PC OBS.

En mode semi-automatique (par défaut), PROPOSER REPLAY fige la position et
l'angle ; le bouton local DIFFUSER · PRÊT autorise la diffusion.
DIRECT annule la proposition ou termine le replay. Le réalisateur peut
toujours changer de scène OBS manuellement. Cocher Diffusion distante
automatique sur le PC OBS autorise le contrôleur à diffuser directement.
Depuis la régie web, le réalisateur peut aussi cliquer sur VALIDER REPLAY
(plugin 0.4.23 ou ultérieur). La validation utilise le raccourci interne OBS
SoundLiveReplay.Approve via WebSocket ; aucun nouveau flux NDI ni token Replay.
Ce raccourci n’agit que sur un replay en attente de validation.
La fin du clip entraîne le retour direct même si le navigateur se déconnecte.
Fermer le multiview OBS arrête le serveur et le buffer ; le minimiser laisse
le moteur actif tant que le serveur distant est activé.

Le moteur génère une seule mosaïque 720p/1080p (5/10/15/25 i/s maximum),
compressée en JPEG en arrière-plan, avec prévisualisation replay, retour
programme et jusqu'à huit caméras. Le navigateur demande uniquement les
images nouvelles. Pas de nouveau récepteur NDI sur le poste distant ni dans
le moteur ; le débit JPEG dépend des images. H.264/NVENC, WebSocket, véritable
client natif, stockage de plusieurs actions et sélection automatique de
l'écran externe sont des évolutions ultérieures. Le retour programme nécessite
la sortie NDI DistroAV déjà configurée. Le nombre de connexions NDI
DistroAV + Multiview de la version 0.3 n'est pas réduit par cette mise à jour.

Sécurité : le serveur est arrêté par défaut, écoute une seule IPv4 privée
choisie explicitement et nécessite un code aléatoire renouvelé à chaque
activation pour la vidéo et les commandes. Le transport HTTP n'est pas
chiffré : uniquement sur un LAN de régie de confiance et isolé, jamais de
redirection du port sur Internet ni de partage du lien. Arrêter le serveur
après utilisation.

## Replay distant 0.4.1 — commande tactile et aperçu multicaméra

- Capture rapide des 5, 10, 15, 20, 30, 45 ou 60 dernières secondes (limitée
  par le buffer configuré et les images réellement disponibles).
- Curseur tactile large, temps restant en gros caractères (relatif à la fin
  de l'action capturée), déplacements ±1/5 s et image par image. APERÇU /
  PAUSE conserve le même instant pour tous les angles.
- La mosaïque distante affiche tous les angles au même instant de la
  séquence, la caméra sélectionnée en grand et le retour programme réel
  indépendamment. Une image absente est signalée sans montrer du direct à
  sa place. Changer d'angle pendant l'aperçu ne redémarre pas la séquence.
- DIRECT annule l'action et retourne toutes les prévisualisations au direct ;
  la fin d'un aperçu conserve l'action jusqu'à DIRECT ou une nouvelle capture.
- Les vignettes sont décodées à leur taille d'affichage à la demande à partir
  des JPEG déjà mémorisés. Il n'y a pas de nouvelle connexion NDI. La
  synchronisation dépend des horodatages de réception des caméras.

## 0.4.2 — transition GO REPLAY (optionnelle)

L'archive fournit un Stinger sans son, 1920 × 1080, 60 i/s, 1,2 s avec
transparence. Le fichier se trouve dans `soundlive-ndi-multiview/data/GO-Replay-1080p60.webm`.

Une seule configuration dans OBS, sur le PC de réalisation :
1. Installer le plugin puis ouvrir OBS. Dans Transitions de scène, ajouter
   une transition de type **Stinger** (Transition stinger), nom exact **GO REPLAY**.
2. Choisir le WebM fourni dans un dossier permanent, régler le type de
   point de transition sur Temps, et sa valeur à **600 ms**. Désactiver
   le monitoring audio ; choisir le fondu audio enchaîné (crossfade).
3. Revenir ensuite à la transition habituelle du réalisateur.

Le moteur reconnaît le stinger nommé GO REPLAY si son fichier existe et
son point est réglé à 600 ms. Il l'applique temporairement à la scène cible
à l'entrée et à la sortie du replay, puis restaure les paramètres de
transition privés de cette scène. La transition habituelle du réalisateur
n'est pas modifiée. Si la configuration est absente, le replay conserve
la transition OBS habituelle. Les commandes DIRECT pendant le stinger
d'entrée attendent sa fin. Le replay démarre au point de coupe (600 ms).
Le son du direct doit rester global dans OBS (Ui24 USB) et le stinger n'a
pas de piste audio. Vérifier ce comportement hors diffusion avant usage.

## 0.4.3 — retour au direct en mode Studio

Après la transition de retour, si OBS a remis la scène SoundLive Replay vide en aperçu, le module restaure une scène de prévisualisation valide (celle préparée avant le replay, ou le programme si elle n'existe plus). Une autre prévisualisation valide choisie par le réalisateur reste intacte. Tester en mode Studio avec CAM 1 au programme et CAM 2 en aperçu, en fin de replay naturelle, par DIRECT et avec un changement manuel de scène. GO REPLAY ne change pas.

## 0.4.4 — télécommande tactile

Les commandes DIFFU (ou PROPOSER en mode validation réalisateur) et DIRECT sont au-dessus de la position. La mosaïque du deuxième écran suit les déplacements du curseur sans relâcher le doigt. Les requêtes de position sont cadencées à 70 ms minimum et coalescées ; DIRECT reste prioritaire. Raccourcis sur la page de commandes uniquement : Espace (aperçu/pause), D (diffuser/proposer), L (direct), 1 à 8 (caméra), flèches gauche/droite (−/+ 1 s), Maj + flèches (−/+ 5 s), virgule/point (image précédente/suivante), C (capturer la dernière durée utilisée, 10 s initialement). Pas de deuxième réception NDI. Actualiser le navigateur après installation du plugin sur le PC OBS.

## 0.4.5 — libellés complets

Boutons **DIFFUSION REPLAY** (ou **PROPOSER REPLAY** si validation réalisateur) et **REVENIR DIRECT**. Les boutons de sélection sont générés automatiquement pour chaque caméra disponible dans le replay capturé : huit angles disponibles donnent huit boutons, sur deux lignes de quatre sur la télécommande.

## 0.4.6 — clavier AZERTY

Les touches de sélection d'angle acceptent les chiffres 1 à 8 (pavé numérique ou rangée supérieure) et les caractères AZERTY & é " ' ( - è _ sans appuyer sur Maj. Les touches physiques Digit1 à Digit8 sont également reconnues. Les autres raccourcis ne changent pas.


## 0.4.7 — changement d’angle à l’antenne

Les boutons de caméra et les raccourcis 1–8 / AZERTY restent actifs pendant la diffusion. Le changement utilise le même point de lecture, la même vitesse et la même scène OBS, sans stinger supplémentaire ni flux NDI supplémentaire. Si une image du nouvel angle manque à cet instant, l’angle courant reste diffusé. La sélection est verrouillée pendant une proposition non validée ou un retour direct en attente. Tester les changements d’angle pendant le ralenti, notamment au milieu et à la fin de la séquence.

## 0.4.8 — commandes tactiles en bas

La barre de diffusion reste en bas de l’écran : DIFFUSION REPLAY et REVENIR DIRECT au-dessus du curseur de position. Les captures, angles, vitesses et pas image se trouvent au-dessus. La sélection des angles à l’antenne de la 0.4.7 est conservée.

## 0.4.9 — raccourcis clavier Replay

Sur le pupitre web, ↑ avance d’une image, ↓ recule d’une image. Entrée diffuse (ou propose en mode validation réalisateur) le replay préparé, puis revient au direct (ou annule une proposition) lorsque le replay est actif/prêt. Maintenir Entrée enfoncée ne redéclenche pas la commande ; une nouvelle pression attend l’état confirmé par OBS. Les autres raccourcis restent disponibles.


## 0.4.10 — pupitre tactile et clavier

Les raccourcis sont interceptés avant la navigation native des boutons et du curseur, sur le pupitre web et dans le panneau Replay OBS (lorsqu’il a le focus). ↑ image suivante, ↓ image précédente, Entrée diffusion/retour direct, X capture 5 s, C capture 10 s, V capture 15 s. En mode validation réalisateur, Entrée sur le pupitre distant propose/annule le replay ; dans OBS, Entrée valide un replay prêt. Les commandes tactiles restent disponibles.


## 0.4.12 — relancer et naviguer à l’antenne

**RELANCER REPLAY** (R) repositionne la même action au début. Si elle est à
l’antenne, la lecture reprend sans transition ni changement de scène OBS.
Depuis le direct, ce bouton diffuse de nouveau l’action (ou la propose en mode
validation réalisateur). La dernière capture reste disponible après le retour
direct, jusqu’à une nouvelle capture ou la désactivation du replay.

Le curseur reste actif à l’antenne : pendant le glissement, le programme suit
les images choisies et la lecture est suspendue ; au relâchement, elle reprend
si elle était en cours. Les angles du multiview suivent la même position.
Les boutons de pas image et de déplacement en secondes mettent le replay en
pause ; **REPRENDRE** (Espace sur le pupitre web) reprend la lecture. Le réalisateur
peut toujours revenir au direct, y compris pendant une pause, avec Entrée ou
REVENIR DIRECT. Le retour automatique en fin d’action et la restauration de
l’aperçu OBS restent activés.

## 0.4.13 — fenêtre Replay indépendante

Le plein écran du multiview Replay n’est plus une fenêtre possédée par la fenêtre principale OBS. Un changement de scène, une reprise du focus de la régie ou un rafraîchissement du tally ne doit plus ramener Replay devant le multiview OBS natif. Ouvrez volontairement Outils → SoundLive NDI Multiview pour le remettre au premier plan. Le contrôle distant, la capture et la diffusion continuent lorsque la fenêtre est recouverte.

## 0.4.14 — quatre caméras et retour OBS local

- En mode Régie, choisir **Programme OBS local (recommandé)** dans Sortie
  programme. Le programme final (habillages, transitions et replay compris)
  est capturé directement par libobs en maximum 960 × 540 et 15 images/s
  pour la surveillance ; aucun retour NDI DistroAV n'est ouvert dans ce mode.
  Une sélection NDI manuelle reste disponible. L'ancien mode automatique vide
  est migré vers le programme local. Fermer le multiview avant de modifier
  les paramètres vidéo OBS si OBS demande d'arrêter les sorties actives.
- Lorsque le replay est armé, seuls les flux caméras configurés dans OBS
  (jusqu'à huit) alimentent le buffer HIGH ; les autres flux découverts ne
  consomment pas de réception supplémentaire. Sans caméra configurée, la
  découverte réseau reste possible si « Sources OBS uniquement » est décoché.
  Les noms NDI courts sont résolus uniquement lorsqu'ils sont non ambigus.
- Les buffers par caméra apparaissent dans le diagnostic. Une caméra nouvelle
  ou sans suffisamment d'images ne raccourcit plus toute l'action. Un angle
  non capturé ou une image manquante est signalé distinctement dans la
  mosaïque ; les boutons restent limités aux angles disponibles. Une réception
  bloquée est relancée après huit secondes sans image valide.
- Les aperçus directs sont redimensionnés et limités à environ 15 i/s pendant
  l'enregistrement replay. Le buffer et le ralenti gardent la cadence
  configurée (25/50/60 i/s selon la source). Le lien distant attend réellement
  la nouvelle mosaïque JPEG ; il ne redemande plus en boucle une image identique.
  Une coupure réseau laisse la dernière mosaïque visible, clairement signalée
  comme figée. Recharger le navigateur du poste tactile.
- Test conseillé : 4 sources NDI 720p25 dans une collection OBS, buffer 30 s
  à 25 i/s, mosaïque distante 720p 10–15 i/s. Attendre 15 s, capturer 10 s,
  changer d'angle, naviguer puis diffuser et revenir au direct. Débrancher
  une caméra puis la reconnecter : les autres angles doivent rester
  disponibles. Aucun changement de scène ni de qualité de diffusion OBS
  n'est demandé par le retour programme local.

## 0.4.15 — pupitre Replay tactile pleine largeur

La télécommande web occupe toute la largeur du navigateur, y compris sur un
écran 1920 × 1080. Trois groupes sur écran large : captures, caméras/angles,
navigation et vitesse. Les grands boutons DIFFUSION REPLAY, RELANCER REPLAY
et REVENIR DIRECT restent en bas, au-dessus du curseur tactile. En écran
plus étroit les groupes se réorganisent sans colonne horizontale défilante.

Les raccourcis sont indiqués directement sur leurs boutons :

- X / C / V : capture 5 / 10 / 15 s ;
- 1–8, pavé numérique ou touches AZERTY & é " ' ( - è _ : sélection de l’angle ;
- ↑ / ↓ : image suivante / précédente ; ← / → : déplacement 1 s,
  avec Maj 5 s ; Espace : lecture/pause ;
- F / G / H / J : vitesse 25 / 50 / 75 / 100 % ;
- Entrée : diffusion/proposition puis retour direct ; D : diffusion,
  L : direct, R : relancer.

Le bouton PLEIN ÉCRAN indique désormais l’état réel et permet de quitter le
plein écran. Les libellés de lecture et diffusion peuvent changer sans
effacer les indications clavier. Le multiview distant et les paramètres
du buffer de la version précédente sont conservés. Installer le plugin
sur le PC OBS et recharger la page web du poste Replay.


## 0.4.16 — angles partiels et diagnostic de signal

- Une interruption brève ne supprime plus tout le début de la capture.
  Les angles couvrant une partie de l'action (au moins 0,5 s en commun)
  restent disponibles sur la même chronologie que les autres.
- Une image enregistrée peut être conservée pendant 600 ms de temps source
  au maximum ; au-delà de 250 ms, la mosaïque indique IMAGE FIGÉE.
  Une absence plus longue est signalée à sa position réelle. Aucun flux
  direct ni image future ne remplace un angle absent. Le changement d'angle
  vers une position indisponible à l'antenne est refusé ; une rupture réelle
  de l'angle diffusé conserve le retour direct de sécurité.
- Le diagnostic distingue les secondes réellement enregistrées, la cadence
  moyenne du buffer, les abandons du compresseur et l'état de réception NDI.
  Vérifier ces mesures caméra par caméra. Si une caméra perd le signal
  uniquement lorsque le replay est armé, tester à 720p25, buffer 30 s,
  mosaïque 720p10 et fermer les récepteurs NDI inutiles.
  Le replay partage les récepteurs du multiview ; il n'en ouvre aucun de plus.


## 0.4.17 — capture locale OBS et relais PTZ (bêta)

- Préparer les caméras en dehors du direct : une **source DistroAV unique**
  par caméra, qualité HIGH, comportement Toujours active. Le bouton
  PRÉPARER CAMÉRAS OBS propose ce réglage avec confirmation ; il est bloqué
  pendant l’enregistrement, le stream ou un replay à l’antenne.
- Cocher Caméras OBS locales (bêta) dans SoundLive Multiview. Le filtre vidéo
  transparent observe les images asynchrones DistroAV sans jamais prendre
  la frame hors de la file OBS ni modifier son contenu. Le mode ne crée
  aucun récepteur NDI caméra et ne force pas les compteurs d’activation/tally.
  Si l'image est indisponible, vérifier la source dans OBS et son comportement.
  Décocher le mode pour revenir au récepteur indépendant historique ;
  le changement de mode exige l'arrêt du replay et efface son buffer.
- Les buffers sont limités par durée (64/128/256/512 Mio par caméra) et par
  un budget global réglable (512 à 4096 Mio, 1024 par défaut). Le clip
  conservé, les trames temporaires et OBS lui-même consomment de la mémoire
  supplémentaire. Vérifier la durée réelle, elle dépend de la taille des JPEG.
- Cocher Relais NDI vers PTZ pour publier les images OBS, **vidéo seulement**,
  sur le réseau sous « PC OBS (SL RELAY - identité NDI d'origine) ».
  Une émission par caméra à 720p maximum / 15 i/s pour la surveillance,
  encodage/réseau indépendant du filtre et du compresseur replay. Les clients
  NDI se connectent à OBS, et non aux téléphones ; le contrôle VISCA reste
  direct. Les relais sans client ne traitent qu'une image d'amorçage par seconde.
  Les aperçus distants Replay et le retour programme OBS local restent inchangés.
- PTZ Android 0.2.75 : appuyer sur HDMI (qualité), choisir RELAIS OBS LOW ou
  HD, saisir l'IPv4 du PC OBS. Le nom NDI d'origine doit être renseigné pour
  chaque caméra, le mode relais ne se rabat jamais sur son flux direct.
  L'aperçu OCR passe aussi par le relais si ce mode est choisi ; une caméra
  OCR doit donc être ajoutée à OBS pour être relayée. La lecture OCR et VISCA
  restent sur la caméra. Le mode NDI direct est toujours disponible.
- Diagnostic : comparer i/s entrée OBS, abandons capture, i/s buffer,
  abandons compresseur, mémoire et clients relais. Les sources OBS dupliquées
  (créées séparément pour une même caméra) sont signalées ; utiliser
  Ajouter existante dans les scènes pour conserver une réception unique.
