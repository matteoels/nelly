# Modules

Un **module** est un ensemble d'**actions**. Chaque action est à la fois :

- un **outil** que Claude peut utiliser pendant une conversation (`talk__speak`) ;
- une étape possible d'une **automatisation** ou d'un **script** (`talk.speak`).

## Modules intégrés

| Module | Actions | Rôle |
| --- | --- | --- |
| `talk` | `speak`, `announce`, `play_sound`, `say_generated`, `stop` | parler, annoncer, sons |
| `display` | `show_text`, `show_card`, `show_list`, `show_image`, `show_camera`, `show_web`, `show_clock`, `clear` | écran des hubs |
| `device` | `list_hubs`, `set_volume`, `reload` | gérer les hubs |
| `notify` | `send` | notification sur téléphone (ntfy), photo de caméra possible |
| `clock` | `now`, `set_timer`, `set_reminder`, `list`, `cancel` | heure, minuteurs, rappels |
| `memory` | `remember`, `forget`, `list` | mémoire durable (maison / personne) |
| `automations` | `create`, `list`, `get`, `update`, `enable`, `delete`, `run` | automatisations |
| `scripts` | `run`, `save`, `run_saved`, `list`, `delete` | séquences d'actions |
| `cameras` | `list`, `look`, `hub_photo`, `who_is_home`, `where_is` | caméras de la maison, photo par la tablette, présence |
| `homeassistant` | `search_entities`, `get_state`, `call_service` | TV, lumières, enceintes… |
| `input` | `ask` | formulaire sur l'écran du hub (texte, lien, date, heure, couleur, choix, photo…) et attente de la réponse |
| `users` | `list`, `whoami`, `register_guest`, `i_am`, `enroll_voice` | habitants, invités, voix |
| `modules` | `list`, `propose`, `enable` | gérer et proposer des modules |
| `system` | `status`, `new_conversation` | état de Nelly |

Chaque module peut être désactivé dans le panneau (Modules). Certaines actions sont réservées à
l'hôte (rôle administrateur). Les actions **sensibles** (caméras, présence, automatisations,
scripts, création de modules) sont refusées aux invités, aux inconnus et aux identités non
vérifiées.

## Formulaires sur la tablette (`input.ask`)

Quand une information est difficile à dicter, Nelly ouvre un formulaire sur l'écran du hub et
**attend** la réponse avant de continuer :

> « Nelly, envoie un lien à Lisa. » → « Bien sûr, tu peux coller le lien sur l'écran. » → le
> formulaire s'ouvre → tu colles le lien → Valider → « C'est envoyé sur le téléphone de Lisa. »

Types de champs : `text`, `textarea`, `number`, `range` (curseur), `date`, `time`, `datetime`,
`color`, `select` (un choix), `multiselect`, `boolean` (case à cocher), `url`, `email`, `phone`,
`image` (photo prise avec la tablette ou choisie dans la galerie, que Claude peut voir et
envoyer en notification), `user` (choisir un habitant).

Le formulaire se ferme avec Annuler, le bouton stop, « Nelly, annule », ou après 3 minutes.

## Nelly crée ses propres modules

Quand une capacité manque, Nelly peut écrire un module :

> « Nelly, j'aimerais que tu puisses me donner le prix du bitcoin. »

1. Nelly appelle `modules.propose` avec la description, les actions, les permissions et le code.
2. Tu reçois une notification. Le module apparaît dans le panneau → **Modules**, avec son code.
3. **Relis le code**, puis **Approuver et installer** (ou Refuser).
4. Le module est actif immédiatement, sans redémarrage.

Sécurité : chaque appel tourne dans un processus séparé avec un délai maximum, et le module ne
peut appeler que les actions Nelly listées dans ses `permissions`. Mais ce n'est pas un bac à
sable complet (le code peut lire des fichiers et accéder au réseau) : **ne valide que du code
que tu comprends**.

## Écrire un module à la main

Crée un dossier dans `/opt/nelly/data/modules/<nom>/` avec deux fichiers.

`module.json` :

```json
{
  "name": "meteo_locale",
  "description": "Météo de Bruxelles via Open-Meteo",
  "version": "1.0.0",
  "actions": [
    {
      "name": "maintenant",
      "description": "Température et vent actuels à Bruxelles",
      "params": {"unite": {"type": "string", "enum": ["celsius", "fahrenheit"]}},
      "required": []
    }
  ],
  "permissions": ["display.show_card"],
  "timeout": 20
}
```

`module.py` — une fonction par action, du même nom :

```python
import httpx

def maintenant(nelly, unite="celsius"):
    r = httpx.get(
        "https://api.open-meteo.com/v1/forecast",
        params={"latitude": 50.85, "longitude": 4.35, "current_weather": True, "temperature_unit": unite},
        timeout=10,
    )
    meteo = r.json()["current_weather"]
    nelly.call("display.show_card", title="Météo à Bruxelles",
               body=f"{meteo['temperature']}°, vent {meteo['windspeed']} km/h")
    return meteo
```

- Le paramètre `nelly` (facultatif) donne accès à `nelly.call(action, **args)`,
  `nelly.log(message)` et `nelly.context` (`user`, `room`, `hub`, `source`).
- La fonction retourne un résultat JSON (dict, liste, texte, nombre) : c'est ce que Claude reçoit.
- Les fonctions `async def` sont acceptées.
- Bibliothèques disponibles : la bibliothèque standard de Python et `httpx`.

Puis panneau → Modules → **Recharger les modules personnalisés**.

## Ajouter un module intégré (développement)

Crée `core/nelly/modules/builtin/<nom>.py` :

```python
from ..registry import Ctx, Module
from . import TARGET

module = Module("exemple", "Ce que fait le module")

@module.action(
    "dire_bonjour",
    "Description lue par Claude : quand et comment utiliser cette action.",
    params={"prenom": {"type": "string"}, "target": TARGET},
    required=["prenom"],
)
async def dire_bonjour(ctx: Ctx, prenom: str, target: str = "current"):
    hubs = ctx.app.hubs.resolve(target, ctx)
    await ctx.app.speech.say(f"Bonjour {prenom} !", hubs)
    return {"ok": True}
```

Il est chargé automatiquement au démarrage. `ctx` donne accès à tous les services (`ctx.app`),
à l'utilisateur (`ctx.user`), au hub et à la pièce de la demande.
