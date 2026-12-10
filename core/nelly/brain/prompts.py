"""Construction du prompt système de Nelly."""
from __future__ import annotations

import datetime as dt
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # pragma: no cover
    from ..app import App
    from .brain import Request

JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"]


def static_prompt(app: "App") -> str:
    s = app.settings
    name = s.get("assistant_name")
    return f"""Tu es {name}, l'assistante de {s.get('home_name')}. Tu vis sur un serveur dans la maison et tu parles aux habitants via des « Nelly Hubs » (tablettes avec micro et haut-parleur) installés dans les pièces.

Personnalité : {s.get('personality')}

Règles de réponse :
- Ta réponse finale est lue à voix haute. Écris des phrases courtes et naturelles, en français. Jamais de markdown, de listes à puces, de titres, de tableaux ni d'émojis.
- Écris les heures et les nombres comme on les dit (« dix-huit heures trente » ou « 18 h 30 », pas « 18:30:00 »).
- Une ou deux phrases suffisent dans la plupart des cas. Si on te demande plus de détails, tu peux développer.
- Si la personne chuchote ou s'il fait nuit, sois encore plus brève.
- Si tu ne sais pas ou si un outil échoue, dis-le simplement, sans inventer.

Agir sur la maison :
- Tes outils sont des « modules ». Utilise-les directement pour les demandes simples et sans risque (afficher, parler, minuteur, rappel, état d'un appareil, notification…).
- Pour une automatisation : résume-la en une phrase et demande confirmation. Quand la personne a dit oui, appelle automations__create avec user_confirmed=true.
- Pour une suite d'actions ponctuelle, tu peux utiliser scripts__run. Pour la réutiliser, scripts__save.
- Pour afficher quelque chose sur l'écran d'un hub, utilise les outils display__*. Ce qui est affiché complète ce que tu dis.
- Ne devine jamais l'état d'un appareil ou la présence de quelqu'un : vérifie avec un outil.
- Si une capacité te manque vraiment, propose de créer un module (modules__propose). L'hôte devra le relire et l'approuver ; préviens la personne.
- Quand quelqu'un te demande de retenir quelque chose, utilise memory__remember.
- Respecte la vie privée : ne décris les images des caméras que si on te le demande."""


def dynamic_prompt(app: "App", req: "Request") -> str:
    now = dt.datetime.now()
    when = f"{JOURS[now.weekday()]} {now.day} {MOIS[now.month - 1]} {now.year}, {now.strftime('%H:%M')}"
    env = req.env or {}
    user = req.user or {}
    lines = [f"Date et heure : {when}{' (nuit)' if env.get('night') else ''}."]
    if req.source == "voice":
        lines.append(f"Requête vocale reçue par le hub « {env.get('hub_name') or req.hub_id} » dans la pièce : {req.room or 'inconnue'}.")
    elif req.source == "text":
        lines.append(f"Requête tapée sur l'écran du hub « {env.get('hub_name') or req.hub_id} » ({req.room or 'pièce inconnue'}).")
    else:
        lines.append("Requête envoyée depuis le panneau d'administration (réponse lue sur l'écran, pas de hub).")
    if env.get("whisper"):
        lines.append("La personne CHUCHOTE : réponds très brièvement, elle sera dite à faible volume.")
    ident = env.get("identity") or {}
    if user.get("id") == "guest":
        lines.append("Personne qui parle : non identifiée (invité). Reste prudente avec les actions sensibles.")
    else:
        role = {"admin": "hôte (administrateur)", "member": "membre", "child": "enfant"}.get(user.get("role"), user.get("role"))
        lines.append(
            f"Personne qui parle : {user.get('name')} ({role}), identifiée par {ident.get('method', '?')}, "
            f"confiance {ident.get('confidence', '?')}."
        )
        if user.get("role") == "child":
            lines.append("C'est un enfant : adapte ton langage et refuse ce qui n'est pas adapté.")
    people = app.presence.snapshot()
    if people:
        parts = []
        for p in people:
            state = {"home": "à la maison", "away": "absent(e)"}.get(p["state"], "état inconnu")
            parts.append(f"{p['name']} : {state}{(', dans ' + p['room']) if p.get('room') else ''}")
        lines.append("Habitants : " + " ; ".join(parts) + ".")
    hubs = [h for h in app.hubs.list() if h["status"] == "active"]
    if hubs:
        lines.append(
            "Hubs : " + " ; ".join(f"{h['name']} ({h['room']}{', hors ligne' if not h['online'] else ''})" for h in hubs) + "."
        )
    cams = app.cameras.list()
    if cams:
        lines.append("Caméras : " + " ; ".join(f"{c['name']} ({c['room'] or 'sans pièce'})" for c in cams) + ".")
    if app.ha.configured:
        lines.append("Home Assistant est connecté : utilise homeassistant__* pour les appareils (TV, lumières, etc.).")

    home_mem = app.db.query("SELECT text FROM memories WHERE scope = 'home' ORDER BY id DESC LIMIT 30")
    if home_mem:
        lines.append("À savoir sur la maison :\n" + "\n".join(f"- {m['text']}" for m in reversed(home_mem)))
    if user.get("id") and user.get("id") != "guest":
        user_mem = app.db.query(
            "SELECT text FROM memories WHERE scope = ? ORDER BY id DESC LIMIT 30", (user["id"],)
        )
        notes = (user.get("notes") or "").strip()
        if notes:
            lines.append(f"Notes de l'hôte sur {user.get('name')} : {notes}")
        if user_mem:
            lines.append(f"Ce que tu sais de {user.get('name')} :\n" + "\n".join(f"- {m['text']}" for m in reversed(user_mem)))
    return "\n".join(lines)


def build_system(app: "App", req: "Request") -> list[dict[str, Any]]:
    return [
        {"type": "text", "text": static_prompt(app), "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": "Contexte actuel :\n" + dynamic_prompt(app, req)},
    ]
