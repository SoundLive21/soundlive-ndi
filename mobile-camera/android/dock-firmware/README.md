# Firmware ESP32 intégré à Android

Copie du firmware V14 issu de NovalysDev/socle-portefeuille, révision 55019406fd3090c7d86cabd6f9bcff67cb568444 (branche feature/dock-v14-production). ESP32-S3 16 Mo, Arduino-ESP32 3.3.12, USB CDC + MIDI (TinyUSB). La copie évite de transmettre au CI les identifiants du dépôt privé du firmware.

PAN GPIO4, TILT GPIO5, mode réel, calibration non confirmée. L'armement reste interdit tant que les impulsions ne sont pas calibrées. Le binaire et son MD5 sont générés automatiquement à la construction de l'APK. Mettre à jour ensemble la source, la révision et la version attendue.
