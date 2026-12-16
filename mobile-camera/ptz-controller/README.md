# SoundLive PTZ 0.1.1

Application Android indépendante pour tablette en paysage. JDK 17, Gradle 8.9, SDK Android 35. Aucun SDK NDI ni NDK requis.

```bash
cd mobile-camera/ptz-controller
gradle :app:assembleDebug
adb install -r app/build/outputs/apk/debug/app-debug.apk
```

Configurer SoundLive Camera sur le S21 : IP locale, IP autorisée de la tablette, UDP 52381, dock USB connecté et calibré, puis activer VISCA. Sur la tablette, toucher un des huit raccourcis pour configurer ou connecter automatiquement la caméra. Un appui long permet de modifier le nom et l'adresse IP mémorisés. Rouge : active, orange : connexion en cours. Une caméra à la fois ; STOP moteur et zoom sont demandés à l'ancienne caméra au changement.

Joystick 8 directions, vitesse, HOME, STOP, zoom, autofocus, 128 presets sur le S21, positions absolues et interrogation. Profil spécifique SoundLive : 16 unités/degré, PAN -90/+90, TILT optique -10/+50. Positions de consigne et non mesures. Aucun retour vidéo dans ce premier contrôleur.

Version expérimentale. Le relâchement du joystick et la mise en arrière-plan demandent STOP, mais une perte réseau peut empêcher sa réception : le watchdog du firmware reste indispensable avant exploitation. Les commandes de zoom continu du serveur actuel expirent au bout de 1,5 s. Aucune validation sur tablette ou console physique réalisée.
