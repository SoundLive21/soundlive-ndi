# SoundLive PTZ 0.1.0

Application Android indépendante pour tablette en paysage. JDK 17, Gradle 8.9, SDK Android 35. Aucun SDK NDI ni NDK requis.

```bash
cd mobile-camera/ptz-controller
gradle :app:assembleDebug
adb install -r app/build/outputs/apk/debug/app-debug.apk
```

Configurer SoundLive Camera sur le S21 : IP locale, IP autorisée de la tablette, UDP 52381, dock USB connecté et calibré, puis activer VISCA. Sur la tablette, choisir un emplacement caméra (8 adresses mémorisables), saisir l'IP du S21 et connecter. Une caméra à la fois.

Joystick 8 directions, vitesse, HOME, STOP, zoom, autofocus, 128 presets sur le S21, positions absolues et interrogation. Profil spécifique SoundLive : 16 unités/degré, PAN -90/+90, TILT optique -10/+50. Positions de consigne et non mesures. Aucun retour vidéo dans ce premier contrôleur.

Version expérimentale. Le relâchement du joystick et la mise en arrière-plan demandent STOP, mais une perte réseau peut empêcher sa réception : le watchdog du firmware reste indispensable avant exploitation. Les commandes de zoom continu du serveur actuel expirent au bout de 1,5 s. Aucune validation sur tablette ou console physique réalisée.
