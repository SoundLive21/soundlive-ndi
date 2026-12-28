# SoundLive ESP32-S3 — Dock PTZ

Branche dédiée au firmware et au logiciel embarqué ESP32. V17 dérivée des sources V14 importées de NovalysDev/socle-portefeuille, révision 55019406fd3090c7d86cabd6f9bcff67cb568444. Le code Arduino et le profil SOFT V3 sont réunis dans `dock_s21fe/dock_s21fe.ino` ; il n'existe pas de second binaire SOFT indépendant : la mise à jour SOFT écrit le profil/version en NVS après contrôle MD5.

## Configuration

- ESP32-S3, flash 16 Mo, USB CDC + MIDI (USB-OTG/TinyUSB).
- PAN GPIO4, −90 à +90 degrés ; TILT GPIO5, 0 à 60 degrés.
- Mode réel, PWM 50 Hz ; calibration moteur **non confirmée**. Aucun PWM à l'amorçage ; aucun armement avant calibration physique.
- Firmware V17, logiciel cible V3. La calibration est stockée en NVS et conservée au redémarrage.

Les servos ont une alimentation adaptée et une masse commune avec l'ESP32. Couper l'alimentation des moteurs et soutenir le plateau avant de programmer.

## Compilation et flash sous Ubuntu

Installer Arduino CLI, puis le core :

```bash
arduino-cli core update-index --additional-urls https://espressif.github.io/arduino-esp32/package_esp32_index.json
arduino-cli core install esp32:esp32@3.3.12 --additional-urls https://espressif.github.io/arduino-esp32/package_esp32_index.json
```

Compiler uniquement :

```bash
bash esp32/build-flash.sh build
```

Pour téléverser, mettre l'ESP32 en bootloader (BOOT maintenu, impulsion EN/RESET, relâcher BOOT), puis :

```bash
arduino-cli board list
bash esp32/build-flash.sh flash /dev/ttyACM0
```

Après redémarrage, utiliser le moniteur à 115200 bauds et envoyer `VERSION`, `SOFT_VERSION`, `STATUS`. Les valeurs attendues sont FIRM V17 et, après mise à jour logicielle dans Android, SOFT V3. STATUS doit indiquer NOT_CONFIGURED tant que les moteurs ne sont pas calibrés.

## Calibration depuis Android

Après MAJ FIRM V16 ou ultérieure, ouvrir Gestion ESP32 → Calibration moteurs. Retirer le téléphone, désaccoupler les palonniers et soutenir la mécanique. Accepter le désarmement, puis tester un seul servo à la fois, sans charge. Partir d'une impulsion nominale vérifiée et avancer par petits pas : le PWM est coupé après 1,8 s ou sur STOP PWM. Relever les impulsions correspondant à PAN −90°/+90° et TILT 0°/60°, sans forcer une butée. Les valeurs peuvent être inversées. Les bornes électriques 500–2500 µs ne sont pas des courses garanties. Enregistrer et vérifier le retour NVS, remonter puis aligner PAN 0° / TILT 30° avant ARM manuel. Une ancienne calibration absente ou invalide bloque toujours ARM.

Commandes : CAL_INFO, CAL_TEST PAN|TILT pulse_us, CAL_STOP, CAL_SET pan_min pan_max tilt_min tilt_max, CAL_CLEAR. Les essais, écritures et OTA restent interdits en état ARMÉ ; les essais sont temporisés indépendamment d'Android.

## Android

SoundLive Camera compile ces mêmes sources pour son APK via `mobile-camera/android/bundle-dock-firmware.sh`. Le firmware embarqué est le binaire d'application, accompagné de sa version, du MD5 et de sa provenance. La mise à jour FIRM est prioritaire sur SOFT et exige un désarmement confirmé. Toute nouvelle révision doit mettre à jour ensemble la version et les métadonnées attendues par le script et la validation APK.

## Diagnostic et repères MG995 (V16)

Gestion ESP32 → Diagnostic USB / moteurs : DIAG expose compteurs CDC/MIDI, réponses générées, calibration, armement et consignes PWM LEDC en µs. Une sortie à 0 µs est inactive, pas un servo absent. Les MG995 n'ont aucune télémétrie : présence, alimentation et angle réel ne sont pas connus. Aucun mouvement automatique à l'ouverture du diagnostic.

Calibration → Préremplir MG995 mesurés : 500 / 1500 / 2500 µs, PAN -90° à +90° ; TILT 0° à 60° centré à 1500 µs, limites proposées 1167 / 1833 µs par interpolation. Ces valeurs sont des propositions éditables ; vérifier les courses et le sens des deux axes selon le montage réel, inverser si besoin, puis confirmer et enregistrer. L'ESP vérifie la calibration en NVS et autorise ensuite ARM manuel après alignement physique. Aucun armement automatique.

## Réactivité PTZ (V17)

Le profil moteur utilise désormais des rampes de vitesse indépendantes de la longueur du trajet, avec un palier entre elles. Le démarrage d'une longue course n'est plus ralenti par sa durée totale. Les limites de vitesse, accélération, jerk en mouvement normal et les 0,6 s de freinage progressif restent inchangés. La calibration NVS est conservée ; vérifier l'alignement et réarmer manuellement après le redémarrage.
