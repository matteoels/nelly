# Automatisations et scripts

## Le principe

Une automatisation est **écrite une fois** (par Claude quand tu la demandes, ou à la main dans le
panneau), puis **exécutée par le serveur tout seul**, sans appeler l'API : c'est instantané,
gratuit, et ça marche même si Internet est coupé.

La façon la plus simple de créer une automatisation est de la demander :

> « Nelly, envoie-moi une notification dès qu'une personne inconnue entre dans la maison. »

Nelly résume ce qu'elle a compris et demande ta confirmation avant de l'activer.

## Format

```json
{
  "name": "Accueil Matteo",
  "trigger": {"event": "user.arrived", "filter": {"user": "matteo"}},
  "conditions": [
    {"type": "compare", "left": "{event.away_seconds}", "op": ">", "right": 1800},
    {"type": "time_between", "from": "07:00", "to": "23:00"}
  ],
  "actions": [
    {"action": "talk.speak", "args": {"text": "Bienvenue Matteo !", "target": "all"}}
  ],
  "cooldown": 300
}
```

### Déclencheurs (`trigger`, un seul)

| Déclencheur | Exemple |
| --- | --- |
| Événement | `{"event": "person.unknown"}` · `{"event": "user.arrived", "filter": {"user": "matteo"}}` · `{"event": "ha.state_changed", "filter": {"entity_id": "binary_sensor.porte", "new": "on"}}` |
| Heure fixe | `{"time": "07:30", "days": ["mon", "tue", "wed", "thu", "fri"]}` |
| Une seule fois | `{"at": "2026-12-24T18:00"}` |
| Intervalle | `{"interval": 3600}` (secondes, minimum 60) |

### Événements

| Événement | Données |
| --- | --- |
| `user.arrived` | `user`, `user_name`, `away_seconds`, `via`, `room` |
| `user.left` | `user`, `user_name` |
| `user.seen` | `user`, `user_name`, `room`, `via` |
| `person.detected` | `camera`, `camera_name`, `room`, `user`, `user_name`, `known`, `is_entrance`, `snapshot` |
| `person.unknown` | `camera`, `camera_name`, `room`, `is_entrance`, `snapshot` |
| `motion.detected` | `camera`, `camera_name`, `room` |
| `voice.request` | `user`, `user_name`, `hub`, `room`, `text` |
| `hub.connected` / `hub.disconnected` | `hub` |
| `timer.finished` | `label`, `user` |
| `ha.state_changed` | `entity_id`, `name`, `old`, `new` |

Le **Journal** du panneau admin montre tous les événements en direct : pratique pour trouver
le bon filtre.

### Conditions (`conditions`, toutes doivent être vraies)

```json
{"type": "time_between", "from": "22:00", "to": "07:00"}
{"type": "weekday", "days": ["sat", "sun"]}
{"type": "night"}            {"type": "day"}
{"type": "compare", "left": "{event.room}", "op": "==", "right": "salon"}
{"type": "user_home", "user": "matteo"}      {"type": "user_away", "user": "matteo"}
{"type": "someone_home"}     {"type": "nobody_home"}
{"type": "ha_state", "entity_id": "light.salon", "state": "on"}
{"any": [ ... ]}             {"not": { ... }}
```

Opérateurs de `compare` : `==`, `!=`, `>`, `>=`, `<`, `<=`, `contains`, `in`.

### Actions (`actions`)

Chaque étape appelle une action de module (`module.action`) ou contrôle le déroulement :

```json
{"action": "notify.send", "args": {"user": "matteo", "message": "…", "snapshot": "{event.snapshot}"}}
{"wait": 30}
{"if": [{"type": "night"}], "then": [ ... ], "else": [ ... ]}
{"script": "mode_cinema"}
{"set": {"compteur": 1}}
{"stop": true}
```

Dans les textes, `{event.xxx}` est remplacé par une donnée de l'événement, `{now.time}` par
l'heure, `{vars.nom}` par un résultat enregistré avec `"save_as": "nom"`.

**Cibles des hubs** (`target`) : `current` (le hub ou la pièce de l'événement), `all`, un nom de
pièce (`salon`), `user:matteo` (là où se trouve Matteo), ou le nom d'un hub.

`cooldown` : temps minimum (secondes) entre deux exécutions, pour éviter les rafales.

## Exemples

### Alerte personne inconnue avec photo

```json
{
  "name": "Alerte inconnu",
  "trigger": {"event": "person.unknown"},
  "actions": [
    {"action": "notify.send", "args": {
      "user": "matteo", "title": "Personne inconnue",
      "message": "Quelqu'un d'inconnu est vu par la caméra {event.camera_name}",
      "snapshot": "{event.snapshot}", "priority": 4}},
    {"action": "display.show_camera", "args": {"camera": "{event.camera}", "target": "all", "duration": 60}}
  ],
  "cooldown": 300
}
```

### Accueil personnalisé généré par l'IA

```json
{
  "name": "Accueil vivant",
  "trigger": {"event": "user.arrived"},
  "conditions": [{"type": "compare", "left": "{event.away_seconds}", "op": ">", "right": 3600}],
  "actions": [{"action": "talk.say_generated", "args": {
    "prompt": "Accueille {event.user_name} qui rentre à la maison en une phrase chaleureuse. Dis qui est déjà là.",
    "target": "all"}}]
}
```

### Réveil en semaine

```json
{
  "name": "Réveil",
  "trigger": {"time": "07:00", "days": ["mon", "tue", "wed", "thu", "fri"]},
  "conditions": [{"type": "user_home", "user": "matteo"}],
  "actions": [
    {"action": "talk.play_sound", "args": {"sound": "chime", "target": "chambre"}},
    {"action": "talk.say_generated", "args": {"prompt": "Souhaite le bonjour à Matteo et donne la météo du jour à Bruxelles en deux phrases.", "target": "chambre"}}
  ]
}
```

## Scripts

Un script est une suite d'étapes réutilisable (même format que `actions`). Nelly en écrit quand
tu lui demandes une routine :

> « Nelly, crée un mode cinéma : baisse les lumières du salon, allume la télé et mets le hub en
> silencieux. »

Elle l'enregistre (`scripts.save`) et tu pourras dire « Nelly, lance le mode cinéma ». Les
scripts sont visibles dans le panneau → Automatisations.
