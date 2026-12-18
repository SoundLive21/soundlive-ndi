# Mise à jour ESP32 V9 simulation

Cet utilitaire Android utilise le dock USB pour passer de FIRM V8 à la V9 de simulation, puis vérifie la version et le mode après redémarrage. SoundLive Camera peut reprendre le contrôle USB une fois l’utilitaire fermé. La simulation laisse les sorties PWM coupées.

Pour compiler sous Windows, utiliser Gradle 8.9, le SDK Android 35, les Build Tools 35.0.0 et le core Arduino ESP32 3.3.12. Récupérer le dépôt firmware `NovalysDev/socle-portefeuille` sur la branche `feature/dock-v9-simulation`, puis exécuter depuis ce dossier.

```powershell
.\prepare-firmware.ps1 -FirmwareRepo C:\chemin\vers\socle-portefeuille
gradle :app:assembleDebug
```
