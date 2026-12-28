# SoundLive PTZ 0.2.0

Application Android indépendante pour tablette en paysage. JDK 17, Gradle 8.9, SDK Android 35. NDK, CMake 3.22.1 et SDK NDI Android arm64-v8a requis. Définir NDI_SDK_DIR comme pour SoundLive Camera.

```bash
cd mobile-camera/ptz-controller
gradle :app:assembleDebug
adb install -r app/build/outputs/apk/debug/app-debug.apk
```

Configurer SoundLive Camera sur le S21 : IP locale, IP autorisée de la tablette, UDP 52381, dock USB connecté et calibré, puis activer VISCA. Sur la tablette, toucher un des huit raccourcis pour configurer ou connecter automatiquement la caméra. Un appui long permet de modifier le nom et l'adresse IP mémorisés. Rouge : active, orange : connexion en cours. Une caméra à la fois ; STOP moteur et zoom sont demandés à l'ancienne caméra au changement.

Joystick 8 directions, vitesse, HOME, STOP, zoom, autofocus, 128 presets sur le S21, positions absolues et interrogation. Au-dessus du joystick, sélectionner Libre, ↔ (PAN seul), ↕ (TILT seul), ↗↙ ou ↖↘ (diagonales) : le déplacement tactile et la commande VISCA sont projetés sur la direction sélectionnée. L’axe actif est vert. Le changement de mode pendant un mouvement demande STOP ; il faut reprendre le joystick pour déplacer la caméra. Le verrouillage ne concerne pas HOME, les presets ni les positions absolues. Le PAN va de −90° à +90°. Le TILT indique l’ouverture du plateau, de 0° fermé à 60° ouvert. `HOME` : appui court pour rappeler la position PAN/TILT mémorisée (ou le HOME VISCA d’origine si aucune position n’est enregistrée) ; appui long pour enregistrer les angles actuels sans déplacer la caméra. La position reste mémorisée dans le contrôleur, séparément par adresse IP, même après redémarrage. Le zoom et les autres presets ne sont pas modifiés. Le bouton HOME bleu confirme immédiatement le début de l’enregistrement puis affiche les angles sauvegardés ou l’erreur. Le curseur bleu dans PAN/TILT règle et mémorise la vitesse maximale du joystick et des déplacements absolus/presets (PAN jusqu’à 60°/s, TILT jusqu’à 45°/s) ; le sélecteur propose LENT 30 %, MODÉRÉ 50 %, RAPIDE 100 % ; le curseur reste disponible pour un réglage fin. Les changements de direction et vitesse sont transmis dès que la commande précédente est terminée, sans attendre la répétition de 120 ms. Les vues **Position absolue** et **DEBUG MOTEURS** affichent des consignes. Le contrôleur convertit les coordonnées sur la liaison VISCA pour rester compatible avec SoundLive Camera. Multiview NDI sur écran secondaire HDMI Android Presentation. Une seule réception NDI est ouverte par source (IP et nom NDI exact), partagée entre grand écran, vignette et cadrage OCR. La qualité de réception est fixe pour toute la session (LOW par défaut, HD au choix en touchant le statut HDMI du PTZ ; repli HD si aucun flux LOW utilisable ne démarre). La sélection d’une caméra réaffecte la surface principale à la réception déjà ouverte, sans déconnecter la source. Une référence par caméra configurée maintient cette réception même si sa surface est temporairement recréée. Chaque surface dispose d’un rendu indépendant à file bornée sur la dernière image : le décodage NDI n’attend jamais le verrouillage de la surface Android. Le grand écran est affiché au maximum en 1280×720 ; chaque miniature est rendue au maximum en 320×180 à 10 FPS à partir du décodeur partagé. À la fermeture du multiview, ses références sont libérées et la dernière vue fermée libère la connexion. Le multiview indique les vignettes partagées, la qualité réelle de réception et le nombre de vues utilisant la connexion. Il distingue la recherche NDI, l’attente des trames et un affichage Android bloqué. Pour recevoir réellement du 720p, régler la source en 720p. Appui long : nom NDI exact facultatif en plus de l'IP. La découverte utilise l'adresse IP et refuse les sources multiples ambiguës. Désactiver le mode miroir/DeX si celui-ci empêche Android de présenter un écran secondaire indépendant. Le multiview s'arrête lorsque l'application quitte le premier plan.

Dans Options caméra, le commutateur RECONNAISSANCE OCR active/désactive uniquement l’OCR sur le téléphone, sans toucher au flux NDI ni aux zones de cadrage. Pour activer, au moins une zone doit déjà être enregistrée. Le bouton RECONNAISSANCE OCR devient vert quand la caméra sélectionnée confirme l’activation (état relu régulièrement, même quand l’OCR est changé depuis le téléphone).

Version expérimentale. Le relâchement du joystick et la mise en arrière-plan demandent STOP, mais une perte réseau peut empêcher sa réception : le watchdog du firmware reste indispensable avant exploitation. Les commandes de zoom continu du serveur actuel expirent au bout de 1,5 s. Aucune validation sur tablette ou console physique réalisée.

Test de non-régression du partage et du changement de caméra (depuis la racine du dépôt, sans SDK NDI ni Android) :

```bash
g++ -std=c++17 -Wall -Wextra -Werror -pthread -Imobile-camera/tests/ptz-mock mobile-camera/tests/test_ptz_multiview.cpp -o /tmp/sl-ptz-test
/tmp/sl-ptz-test
```

Tests Java sans SDK Android/NDI (depuis la racine du dépôt) :

```bash
P=mobile-camera/ptz-controller/app/src/main/java/fr/soundlive/ptz
C=mobile-camera/android/app/src/main/java/fr/soundlive/camera
mkdir -p /tmp/sl-ptz-java
javac -d /tmp/sl-ptz-java "$P/JoystickAxis.java" "$P/ViscaClient.java" "$C/ViscaServer.java" mobile-camera/tests/JoystickAxisTest.java mobile-camera/tests/ScoreboardTransportTest.java
java -cp /tmp/sl-ptz-java fr.soundlive.ptz.JoystickAxisTest
java -cp /tmp/sl-ptz-java fr.soundlive.ptz.ScoreboardTransportTest
```

## Commandes PTZ 0.2.81

- Sélecteur de vitesse PTZ : LENT 30 %, MODÉRÉ 50 %, RAPIDE 100 %. Le curseur permet de personnaliser le pourcentage ; les valeurs VISCA sont arrondies aux niveaux disponibles. Le réglage est conservé.
- Verrouillage des axes : le bouton ∠ ouvre un angle de 0 à 180° (0/180 horizontal, 90 vertical, angles intermédiaires diagonales), avec suggestions et mémorisation de l'angle. Les directions et vitesses relatives des deux axes suivent la projection, dans les limites et la résolution VISCA.
- Le joystick affiche quatre pourcentages de course indépendants : gauche/droite depuis PAN 0°, haut/bas depuis TILT 30°. Les consignes actuelles du dock, et non le déplacement du doigt, alimentent les indicateurs. Bleu dès 33 %, orange dès 66 %, rouge dès 90 %, rouge clignotant uniquement sur la direction ayant atteint 100 %. « — » signifie qu'aucune consigne fiable n'est disponible. Les MG995 ne renvoient pas de position physique mesurée.
- HOME et P1–P8 mémorisent la vitesse avec la position, séparément par caméra dans le contrôleur. Le rappel utilise la vitesse mémorisée sans modifier le curseur global ; les anciennes positions sans vitesse utilisent le réglage PTZ actuel. Appui long sur un preset → Modifier la vitesse mémorisée permet d'ajuster seulement sa vitesse. Le détail du preset affiche la vitesse.
- Les boutons DEBUG MOTEURS et DEBUG ZOOM sont respectivement sous STOP et à gauche du curseur zoom.

### Affichage caméra et commandes PTZ

Dans les options de la caméra, le bouton Éteindre l’écran / Rallumer l’écran agit immédiatement et conserve la diffusion. Le double appui local sur l'écran noir rallume aussi la caméra. Le contrôleur relit son état. Nécessite une caméra SoundLive compatible.

Ordre des blocs à droite : Réglages image, Positions mémorisées, Mise au point, Zoom.

L'appui long sur un preset ouvre « Enregistrer la position actuelle » : cases à cocher PAN/TILT, zoom, mise au point et vitesse (selon les possibilités de la caméra). Une mise au point mémorisée rappelle la distance en manuel ; une option décochée reste inchangée. Les presets existants sont conservés.

Dans Options caméra : l'état ESP32 et les boutons « Reconnecter ESP32 » / « Réarmer les moteurs » fonctionnent avec les caméras Android SoundLive compatibles. L'armement réel nécessite la confirmation de calibration et d'alignement physique ; le résultat est relu sur la caméra. Les commandes ne coupent pas la diffusion NDI.

Le gros plan HDMI affiche la valeur de zoom réelle lue via VISCA, le rappel de preset de la console et les quatre valeurs de course PAN/TILT (consignes, pas de retour encodeur). Les indicateurs utilisent les mêmes seuils de couleur que le joystick, avec clignotement à 100 %. Aucune nouvelle réception NDI. Le titre PAN/TILT précède les boutons Vitesse, Home et Position absolue.
