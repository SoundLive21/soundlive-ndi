# SoundLive Camera (nom provisoire)
Module mobile autonome pour SoundLive. Prototype du moteur C++ d'émission NDI® High Bandwidth. Le SDK propriétaire n'est pas inclus.
## État
Le moteur ci-dessous accepte des images BGRA orientées physiquement et du PCM float entrelacé. Les applications Android/iOS, la capture native et les builds ne sont pas encore implémentés.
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
