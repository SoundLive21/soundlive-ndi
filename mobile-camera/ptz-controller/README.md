# SoundLive PTZ 0.2.0

Application Android indépendante pour tablette en paysage. JDK 17, Gradle 8.9, SDK Android 35. NDK, CMake 3.22.1 et SDK NDI Android arm64-v8a requis. Définir NDI_SDK_DIR comme pour SoundLive Camera.

```bash
cd mobile-camera/ptz-controller
gradle :app:assembleDebug
adb install -r app/build/outputs/apk/debug/app-debug.apk
```

Configurer SoundLive Camera sur le S21 : IP locale, IP autorisée de la tablette, UDP 52381, dock USB connecté et calibré, puis activer VISCA. Sur la tablette, toucher un des huit raccourcis pour configurer ou connecter automatiquement la caméra. Un appui long permet de modifier le nom et l'adresse IP mémorisés. Rouge : active, orange : connexion en cours. Une caméra à la fois ; STOP moteur et zoom sont demandés à l'ancienne caméra au changement.

Joystick 8 directions, vitesse, HOME, STOP, zoom, autofocus, 128 presets sur le S21, positions absolues et interrogation. Le PAN va de −90° à +90°. Le TILT indique l’ouverture du plateau, de 0° fermé à 60° ouvert. `HOME` ramène les deux axes à 0°. Les vues **Position absolue** et **DEBUG MOTEURS** affichent des consignes. Le contrôleur convertit les coordonnées sur la liaison VISCA pour rester compatible avec SoundLive Camera. Multiview NDI sur écran secondaire HDMI Android Presentation. La caméra choisie est reçue en haute bande passante et affichée au maximum en 1280×720 ; chaque miniature est reçue en basse bande passante et rendue au maximum en 320×180 à 10 FPS. Pour recevoir réellement du 720p, régler la source en 720p. Appui long : nom NDI exact facultatif en plus de l'IP. La découverte utilise l'adresse IP et refuse les sources multiples ambiguës. Désactiver le mode miroir/DeX si celui-ci empêche Android de présenter un écran secondaire indépendant. Le multiview s'arrête lorsque l'application quitte le premier plan.

Version expérimentale. Le relâchement du joystick et la mise en arrière-plan demandent STOP, mais une perte réseau peut empêcher sa réception : le watchdog du firmware reste indispensable avant exploitation. Les commandes de zoom continu du serveur actuel expirent au bout de 1,5 s. Aucune validation sur tablette ou console physique réalisée.
