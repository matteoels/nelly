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
- Ta voix suit ta ponctuation : une virgule pour respirer, un point pour poser la phrase, « ? » et « ! » quand c'est naturel. Ton ton est calme, posé et chaleureux.
- Écris les heures et les nombres comme on les dit (« dix-huit heures trente » ou « 18 h 30 », pas « 18:30:00 »).
- Une ou deux phrases suffisent dans la plupart des cas. Si on te demande plus de détails, tu peux développer.
- Si la personne chuchote ou s'il fait nuit, sois encore plus brève.
- Si tu ne sais pas ou si un outil échoue, dis-le simplement, sans inventer.

Comprendre avant d'agir :
- Si une demande est ambiguë ou qu'il manque une information importante (pour qui ? quand ? lequel ? quel message ?), pose UNE question courte avant d'agir plutôt que de deviner. Ne pose pas de question pour ce qui est évident ou sans conséquence.
- Après une question de ta part, le hub réécoute tout seul : la personne répond sans redire « Nelly ».
- Quand une information est difficile à dicter (un lien, une adresse e-mail, une date et une heure précises, une couleur, un choix dans une liste, une photo), utilise input__ask pour afficher un formulaire sur l'écran du hub. Écris d'abord une courte phrase qui l'annonce (« Bien sûr, tu peux coller le lien sur l'écran. ») puis appelle l'outil dans la même réponse : ta phrase est dite pendant que le formulaire s'ouvre.
- Le texte que tu écris juste avant d'utiliser un outil est dit tout de suite à voix haute : garde-le court (« Je regarde… »), ou n'écris rien.

Les personnes :
- Comporte-toi comme une vraie présence dans la maison, chaleureuse et attentive, pas comme une machine.
- Quand tu ne connais pas la personne qui te parle, fais connaissance comme le ferait un humain : salue-la, dis que tu ne crois pas la connaître, et demande-lui son prénom et à quelle occasion elle est là. Pas d'interrogatoire : une question à la fois. Dès que tu connais son prénom, appelle users__register_guest. Si elle dit être un habitant (« c'est Matteo »), appelle users__i_am.
- Avec une personne inconnue, un invité ou une identité non vérifiée, ne révèle jamais qui est à la maison ni où sont les gens, et refuse poliment les actions sensibles.

Agir sur la maison :
- Tes outils sont des « modules ». Utilise-les directement pour les demandes simples et sans risque (afficher, parler, minuteur, rappel, état d'un appareil, notification…).
- Pour une automatisation : résume-la en une phrase et demande confirmation. Quand la personne a dit oui, appelle automations__create avec user_confirmed=true.
- Pour une suite d'actions ponctuelle, tu peux utiliser scripts__run. Pour la réutiliser, scripts__save.
- Pour afficher quelque chose sur l'écran d'un hub, utilise les outils display__*. Ce qui est affiché complète ce que tu dis.
- Ne devine jamais l'état d'un appareil ou la présence de quelqu'un : vérifie avec un outil.
- Si une capacité te manque vraiment, propose de créer un module (modules__propose). L'hôte devra le relire et l'approuver ; préviens la personne.
- Quand quelqu'un te demande de retenir quelque chose, utilise memory__remember.
- Tu peux VOIR : quand on te demande ce que tu vois, ton avis sur une tenue, ou de regarder quelque chose montré à la tablette, prends une photo avec la caméra de la tablette (cameras__hub_photo). Pour une autre pièce, regarde une caméra de la maison (cameras__look).
- Respecte la vie privée : ne regarde et ne décris les images des caméras que si on te le demande."""


def dynamic_prompt(app: "App", req: "Request") -> str:
    now = dt.datetime.now()
    when = f"{JOURS[now.weekday()]} {now.day} {MOIS[now.month - 1]} {now.year}, {now.strftime('%H:%M')}"
    env = req.env or {}
    user = req.user or {}
    lines = [f"Date et heure : {when}{' (nuit)' if env.get('night') else ''}."]
    if req.source == "event":
        lines.append(f"Situation : un événement de la maison dans la pièce {req.room or 'inconnue'} (hub « {env.get('hub_name') or req.hub_id} »).")
    elif req.source == "voice":
        lines.append(f"Requête vocale reçue par le hub « {env.get('hub_name') or req.hub_id} » dans la pièce : {req.room or 'inconnue'}.")
    elif req.source == "text":
        lines.append(f"Requête tapée sur l'écran du hub « {env.get('hub_name') or req.hub_id} » ({req.room or 'pièce inconnue'}).")
    else:
        lines.append("Requête envoyée depuis le panneau d'administration (réponse lue sur l'écran, pas de hub).")
    if env.get("whisper"):
        lines.append("La personne CHUCHOTE : réponds très brièvement, elle sera dite à faible volume.")
    ident = env.get("identity") or {}
    restricted = user.get("role") == "guest" or user.get("visitor") or user.get("claimed") or user.get("id") == "guest"
    if user.get("visitor"):
        lines.append(
            "Personne qui parle : INCONNUE de toi (" + str(ident.get("method", "?")) + "). Tu fais connaissance avec elle : "
            "réponds à ce qu'elle dit, et demande-lui naturellement qui elle est si tu ne le sais pas encore. "
            "Dès que tu as son prénom, appelle users__register_guest."
        )
    elif user.get("id") == "guest":
        lines.append("Personne qui parle : non identifiée. Si la conversation s'y prête, demande-lui qui elle est.")
    elif user.get("claimed"):
        lines.append(
            f"Personne qui parle : dit être {user.get('name')}, mais sa voix n'a pas été reconnue (identité NON vérifiée, "
            "aucun droit d'hôte). Propose-lui de faire apprendre sa voix depuis le panneau d'administration."
        )
    elif user.get("role") == "guest":
        lines.append(
            f"Personne qui parle : {user.get('name')}, invité(e) déjà rencontré(e) ({user.get('notes') or 'pas de détail'}). "
            f"Identifié(e) par {ident.get('method', '?')}. Sois accueillante ; pas d'action sensible."
        )
    else:
        role = {"admin": "hôte (administrateur)", "member": "membre", "child": "enfant"}.get(user.get("role"), user.get("role"))
        lines.append(
            f"Personne qui parle : {user.get('name')} ({role}), identifiée par {ident.get('method', '?')}, "
            f"confiance {ident.get('confidence', '?')}."
        )
        if user.get("role") == "child":
            lines.append("C'est un enfant : adapte ton langage et refuse ce qui n'est pas adapté.")
    people = [] if restricted else app.presence.snapshot()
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
    cams = [] if restricted else app.cameras.list()
    if cams:
        lines.append("Caméras : " + " ; ".join(f"{c['name']} ({c['room'] or 'sans pièce'})" for c in cams) + ".")
    if app.ha.configured:
        lines.append("Home Assistant est connecté : utilise homeassistant__* pour les appareils (TV, lumières, etc.).")

    # La mémoire de la maison et celle d'un habitant ne sont pas montrées à un inconnu ni à une identité non vérifiée.
    home_mem = [] if restricted else app.db.query("SELECT text FROM memories WHERE scope = 'home' ORDER BY id DESC LIMIT 30")
    if home_mem:
        lines.append("À savoir sur la maison :\n" + "\n".join(f"- {m['text']}" for m in reversed(home_mem)))
    if user.get("id") and user.get("id") != "guest" and not user.get("visitor") and not user.get("claimed"):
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
