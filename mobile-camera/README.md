# SoundLive Camera (nom provisoire)
Module mobile autonome pour SoundLive. Prototype du moteur C++ d'émission NDI® High Bandwidth. Le SDK propriétaire n'est pas inclus.
## État
Le moteur ci-dessous accepte des images BGRA orientées physiquement et du PCM float entrelacé. Les applications Android/iOS et le contrôleur PTZ Android sont disponibles en version de test. La reconnaissance du tableau sportif reste à valider sur appareil physique.
## Contrat d'intégration
- Android : CameraX, conversion YUV vers BGRA avec rotation, AudioRecord, NsdManager et permissions caméra/micro/réseau.
- iOS : AVFoundation, buffers BGRA, rotation physique, audio PCM, autorisation réseau local et Bonjour _ndi._tcp.
- Portrait 720x1280 / 1080x1920, paysage 1280x720 / 1920x1080 ; 25/30 FPS par défaut.
- Arrêt de l'envoi audio et de la capture micro lorsque désactivé.
- Source locale autonome, compatible OBS et régie par découverte NDI.
- Cycle de vie : arrêter les callbacks de capture avant de détruire le moteur.
## Compilation du moteur
CMake : fournir NDI_INCLUDE_DIR (Processing.NDI.Lib.h) et NDI_LIBRARY (bibliothèque adaptée à la cible). Compiler pour chaque ABI mobile avec sa toolchain. Aucun binaire SDK dans Git.
## Validation avant publication
Confirmer les conditions commerciales et le droit d'utiliser la marque dans le nom ; tester sur appareils physiques, OBS et régie, rotation, absence de micro, réseau sans Internet, déconnexion/reconnexion et température. Signature Apple nécessaire.
NDI® is a registered trademark of Vizrt NDI AB. https://ndi.video/

## Mobile agent and image quality (0.3)

- In Image, enable the optional UYVY path, or revert to BGRA for comparison. Requested resolution/FPS and real frames sent may differ. Test portrait, landscape, audio, color and latency before using 4K or 50/60 fps.
- To associate a camera, start NDI and open Agent. Register the **actual NDI host** shown there under Monitoring NDI → Ajouter un agent; paste the generated 64-character token in the app. Use the HTTPS URL of the régie, normally port 8766. For an isolated LAN, use the HTTPS IP and the trusted régie CA certificate (`base64 -w0 autorite-soundlive.cer` on Linux). The app does not bypass hostname or certificate validation. No HTTP fallback. Agent reports are sent only during active diffusion. Existing régie versions can receive basic statistics; deploy the updated tableau.py to display mobile camera metadata.
- iOS stores the token in Keychain; Android stores it in app-private preferences (backup disabled). Neither token is transmitted in clear text. CPU usage and unavailable counters are not estimated. The Android network rates refer to the application's UID, not all device traffic.

## Monitoring diagnostics (0.3.1+)

Open Agent, enable debug mode and use Test connection (signed discovery, no heartbeat). Enter the private IPv4 address as http://IP:8765 for authenticated LAN discovery, or the HTTPS origin. A successful discovery authenticates the token and retrieves the private CA; reports are always sent over verified HTTPS. The debug journal shows the actual NDI source, connection stage, response codes, FPS and tally. Copy the journal for troubleshooting. The in-memory journal is bounded to 160 lines; tokens, HMAC proofs and certificate bodies are not logged. HTTP is used only for the authenticated discovery challenge on private IPv4 addresses. Android explicitly selects the local Wi-Fi/Ethernet route for private IPs where available. On iOS, if ATS rejects local discovery, use the HTTPS origin and manually trusted CA.

Version 0.3.2 reports CPU time of the SoundLive Camera process (including native NDI threads), normalized by the available logical CPU count. This is not device-wide CPU usage. The first report has no CPU value until a second sample is available. iOS places the Agent button in the persistent top bar, including fullscreen.

## Reconnaissance du tableau sportif (expérimental)

Sur Android et iOS, la reconnaissance des sept segments et des chiffres
imprimés ou graphiques en police classique fonctionne localement sur les images
caméra non compressées. Aucun modèle d'IA ni accès Internet requis.
Il faut que l'application caméra reste au premier plan.

1. Associer l'agent de la caméra dans **Monitoring NDI** (identité de l'émetteur
   et jeton), configurer l'agent HTTPS et autoriser la tablette dans VISCA.
2. Démarrer temporairement le flux NDI pour cadrer le tableau. Dans PTZ Controller,
   sélectionner la caméra, puis **RECONNAISSANCE OCR**.
3. Choisir Domicile, Extérieur, Chronomètre ou Période, tracer la zone autour de
   tous les emplacements des chiffres (y compris les chiffres momentanément
   éteints). Régler le nombre de chiffres, le canal, le seuil et l'inversion.
   Pour les scores en police classique, le nombre est un maximum ; une zone
   configurée à 3 chiffres peut afficher 5, 25 ou 125. **Canal : Automatique
   (contraste)** est proposé par défaut pour les nouvelles zones : le moteur
   choisit le canal luminance/RVB, la polarité claire/sombre et le seuil adaptatif.
   Les anciens profils gardent leur canal manuel. Pour utiliser le nouveau
   canal, mettre à jour le PTZ (0.2.67+) et les caméras (Android 0.3.42+ /
   iOS 0.3.37+). En manuel, Inverser désigne les chiffres foncés sur fond
   clair. Le seuil 1–254 sépare le fond des chiffres ; le mode Police classique
   essaie les deux polarités et calcule le seuil automatiquement.
   Le menu **Lecture** permet de choisir **Automatique**, **7 segments** ou
   **Police classique** pour chaque zone. Verrouiller le type pour les scores
   graphiques évite de tenter une reconnaissance à sept segments sur une police
   classique. Les anciens profils restent en mode automatique.
   Le chronomètre comporte 3 ou 4 chiffres (M:SS ou MM:SS). Inclure les deux points
   si le tableau en comporte. Privilégier un cadrage frontal et serré.
   Si la caméra filme le tableau de biais, choisir **Perspective tableau** :
   déplacer ses quatre coins dans l'ordre haut gauche, haut droit, bas droit,
   bas gauche, puis **Valider les coins**. Le PTZ redresse l'aperçu ; tracer
   ensuite les zones dans ce nouveau repère. Pour une zone isolée oblique,
   choisir **Quadrilatère zone**, déplacer ses quatre poignées et valider.
   Ce quadrilatère peut se combiner avec le redressement global. Un nouveau
   rectangle remplace le quadrilatère de la zone. Modifier une perspective
   existante conserve les zones dans le repère du tableau ; l'activer pour
   la première fois ou la retirer impose de redessiner les zones (confirmation).
   Pour un cadrage précis, utiliser les boutons **− / +** ou pincer l'aperçu
   jusqu'à 5× ; déplacer la vue à deux doigts et revenir à la vue entière
   avec **1×**. Le zoom de calibration est uniquement visuel : les coordonnées
   des zones et la diffusion NDI restent inchangées.
   Le profil conserve les coins et l'orientation. Compatible avec les anciens
   profils rectangulaires ; la perspective nécessite PTZ 0.2.68+,
   Android 0.3.43+ ou iOS 0.3.38+. Le moteur ne transforme que les coordonnées
   des échantillons OCR : aucun changement de diffusion NDI ni flux supplémentaire.
4. Activer la reconnaissance et enregistrer sur la caméra. Vérifier les valeurs
   dans la fenêtre PTZ. Les profils peuvent être enregistrés/chargés localement
   sur la tablette ; les zones appliquées sont conservées sur la caméra.
5. Avec la régie compatible, ajouter des calques **Tableau sportif** aux
   overlays, choisir le nom de l'agent et le champ associé, puis valider.

La diffusion NDI peut être stoppée après le cadrage : la reconnaissance et
l'envoi authentifié via l'agent continuent tant que la caméra reste active.
Une perte de lecture intermittente conserve la dernière valeur confirmée au
maximum 5 secondes pour les scores et la période, 1,5 seconde pour le chronomètre,
uniquement si les images restent récentes. Le temps n'est jamais extrapolé. Une
absence d'images de 1,2 seconde, un changement portrait/paysage ou une coupure
réseau rendent les valeurs indisponibles dans le diagnostic de la caméra (—).
La régie conserve cependant en mémoire chaque dernière valeur valide reçue pour
les overlays OBS, jusqu'à la prochaine lecture valide, au redémarrage de la
régie ou à la suppression / réassociation de l'agent. Tout déplacement, zoom ou
changement d'objectif impose de vérifier le cadrage.

Limites : sept segments lumineux ou sombres, ou chiffres graphiques dans des
polices classiques, alignés sur une même ligne, avec correction de perspective
manuelle. Un angle extrême ou des chiffres masqués ne peuvent pas être récupérés. Les chiffres doivent être suffisamment séparés et lisibles ; les
polices ornementales ou ambiguës peuvent nécessiter une adaptation. Tester la luminosité, la cadence et l'exposition sur les tableaux LED
réels avant toute diffusion.

Test du moteur indépendant du SDK NDI :
```sh
g++ -std=c++17 -pthread native/scoreboard.cpp tests/test_scoreboard.cpp -o /tmp/sl-score-test
/tmp/sl-score-test
```

La lecture adaptative délimite les chiffres et utilise le contraste de couleur
pour les afficheurs LED. Un contrôle de deux niveaux d'intensité du premier
plan permet de distinguer des segments faiblement visibles des segments
réellement lumineux pour éviter les faux 8 ; une correction doit être stable
sur plusieurs seuils, sans interdire un véritable 88. Le seuil manuel reste utilisable, avec un seuil
adaptatif en secours. Pour les chiffres rouges sur fond gris, sélectionner
Rouge. Les chiffres allumés très étroits et centrés (1) sont également pris
en charge. Le moteur vérifie l'accord entre plusieurs seuils voisins et repère
les deux points du chronomètre avant de segmenter les chiffres, même lorsqu'ils
se touchent et donnent un trait compact. En cas d'échec de l'analyse fine,
une seconde lecture utilise la grille 32 × 24 de l'aperçu du diagnostic PTZ.
Le lecteur des polices classiques isole les composantes connexes, compare les
silhouettes aux motifs fixes de chiffres et vérifie les espaces fermés (par
exemple 5 contre 6). Il accepte les deux polarités et rejette les ambiguïtés entre
plusieurs seuils. Les scores graphiques rejettent notamment les glyphes soudés,
les contours trop flous et les 8 dont les deux espaces fermés ne sont pas
correctement répartis. Une lecture ambiguë ne doit pas remplacer la valeur
précédente ; en mode automatique, une lecture graphique confirmée et distincte
du lecteur à sept segments verrouille ce type de lecture jusqu'au prochain
cadrage/enregistrement de la configuration. Les changements de score graphique
verrouillé nécessitent quatre images concordantes. Les motifs raster intégrés
proviennent de polices libres ; ils
ne constituent pas un modèle entraîné. Aucun apprentissage ni service distant
n'est utilisé.

Sous Android, en cas de problème après activation de la reconnaissance :
```sh
adb -s IP:5555 logcat -d -s SoundLiveOCR:I
```
Le journal indique le nombre d'images capturées et analysées par le moteur,
l'orientation, les candidats, les seuils utilisés et les valeurs confirmées.

Sur la caméra Android ou iOS, le bouton **Démarrer OCR / Arrêter OCR**
commande la reconnaissance indépendamment du bouton NDI et conserve les zones
enregistrées depuis PTZ. Une zone doit être enregistrée avant le démarrage.
Le bouton suit aussi l'état modifié à distance par PTZ.
À partir des versions Android 0.3.41 et iOS 0.3.36, une calibration enregistrée
mais désactivée pendant les essais NDI est réactivée une seule fois après la
mise à jour. Une caméra sans zone reste inactive. Les arrêts manuels suivants
restent mémorisés, même après redémarrage.

Pendant la diffusion, le diagnostic de performance affiche les cadences
du capteur Android (callbacks Camera2), de capture (images remises à
l'application), d'émission NDI et de limitation logicielle. iOS indique
aussi les images abandonnées par AVFoundation. Envoi = durée de l'appel
vidéo complet (conversion éventuelle et SDK NDI), moyenne/maximale ;
OCR max = durée maximale de la soumission au worker, pas de son décodage.
Ces métriques ne changent ni la cadence demandée ni le moteur OCR.

Diagnostic détaillé (caméra Android/iOS et PTZ à jour) : après avoir enregistré
la zone sur la caméra, sélectionner la zone puis **Diagnostic OCR** dans PTZ.
Le diagnostic affiche un recadrage du canal utilisé jusqu'à 256 × 160 pixels,
sans déformer la zone ni agrandir artificiellement la capture source, avec
256 niveaux de gris. Le nombre et l'âge des images, les candidats et le seuil
effectif, le canal effectivement utilisé et la polarité restent visibles. Il s'agit d'un aperçu, pas de la grille interne
du décodeur. L'aperçu détaillé n'est calculé qu'à la demande, sur une image suivante.
L'instantané est transmis par pages au contrôleur
VISCA déjà autorisé ; il n'est ni enregistré ni envoyé au serveur de régie.
Avec une ancienne caméra ou un aperçu détaillé indisponible, PTZ revient
à l'aperçu 32 × 24 et le signale. La reconnaissance reste inchangée. Sur iOS et Android, l'émission NDI passe
avant l'OCR. Le traitement OCR utilise un seul worker natif de priorité
inférieure ; si celui-ci est occupé, les nouvelles images OCR sont ignorées
sans mettre en attente la vidéo. OCR désactivé : pas de copie ni de traitement.

Pour les tableaux avec des chiffres de largeur variable (par exemple un 1
très fin suivi d'un 0), le moteur recherche désormais les véritables espaces
entre les chiffres avant de lire les segments. Un cadrage de toute la valeur
avec le nombre de chiffres exact suffit ; les séparations ambiguës ne sont
pas utilisées pour inventer des valeurs.

### Diagnostic Android : capture et émission NDI

Android sépare la capture CameraX de l’envoi NDI : une seule image en attente est conservée et remplacée si le SDK prend du retard. Le SDK transmet en mode asynchrone avec deux tampons dédiés si son API v2 est détectée à la compilation (sinon l’envoi synchrone reste isolé sur le thread dédié) ; les FPS NDI mesurent les soumissions au SDK, pas les images effectivement reçues par OBS. Le compteur « Images remplacées » et le temps « SDK en attente » permettent d’identifier la pression sur l’émission. Le mode d’envoi iOS n’est pas modifié.

Test simulé (racine du dépôt) :

```bash
g++ -std=c++17 -Wall -Wextra -Werror -pthread -DSL_NDI_HAS_ASYNC_VIDEO_V2=1 -Imobile-camera/tests/sender-mock -Imobile-camera/native mobile-camera/native/sender.cpp mobile-camera/tests/test_android_sender.cpp -o /tmp/sl-android-sender-test
/tmp/sl-android-sender-test
# Compatibilité : SDK sans API asynchrone v2
g++ -std=c++17 -Wall -Wextra -Werror -pthread -DSL_NDI_MOCK_NO_ASYNC=1 -Imobile-camera/tests/sender-mock -Imobile-camera/native mobile-camera/native/sender.cpp mobile-camera/tests/test_android_sender.cpp -o /tmp/sl-android-sender-fallback-test
/tmp/sl-android-sender-fallback-test
```

### Écran noir (Android et iOS)

Le bouton ⏻ de la caméra masque l'affichage en noir et réduit la luminosité sans verrouiller l'appareil ni arrêter NDI, VISCA ou l'agent. Double appui sur l'écran noir pour le rallumer. La même commande est accessible dans Options PTZ de la caméra (état relu automatiquement, extension VISCA privée 0x7e/0x64). Mettre à jour la caméra et le contrôleur PTZ ; aucun changement du firmware ESP32.

Presets sélectifs : depuis un appui long sur P1–P8, choisir les paramètres à mémoriser (PAN/TILT et vitesse si dock connecté, zoom, mise au point si optique compatible). La mise au point mémorise la distance/position actuelle de la lentille, puis la rappelle en mode manuel. Les paramètres décochés ne changent pas au rappel. Les anciens presets restent lisibles. Le stockage sélectif est effectué sur la caméra.

Depuis les Options PTZ, « Reconnecter ESP32 » rouvre le port USB sélectionné et confirme STATUS. « Réarmer les moteurs » nécessite une confirmation d'alignement physique ; si le dock est déjà armé au repos, seul le droit de pilotage est restauré, sans nouvelle commande ARM. Les commandes sont refusées pendant les opérations de maintenance ; les permissions USB Android restent locales. NDI et VISCA restent actifs. Aucun changement de firmware ESP32.
