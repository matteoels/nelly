# Feuille de route : applications téléphone et ordinateur

Objectif : que Nelly soit au courant de ce qui se passe sur **tous les appareils de la maison**
(téléphones, ordinateurs, tablettes) et puisse agir dessus, chaque appareil apportant ses
propres modules.

## Principe : un seul protocole, des « capacités »

Aujourd'hui, une tablette se connecte en WebSocket (`/ws/hub`), dit bonjour avec ses
`capabilities` (`mic`, `screen`, `speaker`) et reçoit des messages (`speak`, `display`, `form`…).

On généralise : **tout appareil** se connecte de la même façon et annonce ce qu'il sait faire.
Le serveur crée automatiquement les actions correspondantes pour Claude et les automatisations.

```json
{"type": "hello", "device_id": "phone-matteo", "kind": "phone", "owner": "matteo",
 "capabilities": ["notify", "location", "battery", "open_url", "clipboard", "form", "share_target"]}
```

| Capacité | Actions générées | Événements remontés |
| --- | --- | --- |
| `notify` | `phone.notify` (avec boutons de réponse) | `phone.notification_answered` |
| `location` | `phone.where` | `phone.arrived_home`, `phone.left_home` (géorepérage, plus fiable que le ping) |
| `battery` | `phone.battery` | `phone.battery_low`, `phone.charging` |
| `open_url` | `device.open_url` | — |
| `clipboard` | `device.copy` | — |
| `form` | `input.ask` sur le téléphone (ex : répondre à Nelly depuis le canapé) | — |
| `share_target` | — | `device.shared` (« Partager avec Nelly » un lien, une photo) |
| `media` | `pc.play`, `pc.pause`, `pc.volume` | `pc.now_playing` |
| `apps` (PC) | `pc.open_app`, `pc.lock`, `pc.sleep` | `pc.idle`, `pc.active` |
| `screen_share` (PC) | `pc.screenshot` (avec ton accord) | — |

## Étapes proposées

1. **Généraliser le serveur** : `hubs.py` devient `devices.py` (type d'appareil, propriétaire,
   capacités), et un registre de modules dynamiques par capacité. Les tablettes actuelles restent
   compatibles (un hub = un appareil `kind: hub`).
2. **Application téléphone (PWA d'abord)** : la même technologie que le hub, installable depuis
   le navigateur : notifications « push » (remplacent ntfy), formulaires, « Partager avec Nelly »,
   parler à Nelly depuis n'importe où (via Tailscale hors de la maison).
3. **Application téléphone native** (Android d'abord, Kotlin ou Flutter) : position et
   géorepérage en arrière-plan, batterie, raccourci « Hey Nelly », widget.
4. **Agent PC** (petit programme Python ou Tauri, Windows/Linux/macOS) : médias, applications,
   verrouillage, état d'activité, notifications de bureau.
5. **Nelly Hub dédié** (Raspberry Pi + micro multi-canaux + écran) : même protocole que la
   tablette, détection de direction du son.

## Sécurité

Chaque appareil est appairé comme un hub (code à valider dans le panneau), reçoit son propre
jeton révocable, et n'expose que les capacités que tu autorises appareil par appareil.
