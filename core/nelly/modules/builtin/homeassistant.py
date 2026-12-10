"""Appareils de la maison via Home Assistant (TV, lumières, enceintes, prises…)."""
from ..registry import ActionError, Ctx, Module

module = Module("homeassistant", "Piloter les appareils connectés via Home Assistant (TV, lumières, enceintes, volets, prises…)")


def _require(ctx: Ctx) -> None:
    if not ctx.app.ha.configured:
        raise ActionError("Home Assistant n'est pas configuré. L'hôte peut l'ajouter dans le panneau admin.")


@module.action(
    "search_entities",
    "Chercher des appareils (entités) par nom ou par domaine. Utilise-le avant d'agir pour trouver le bon entity_id.",
    params={
        "query": {"type": "string", "description": "Mot à chercher dans le nom, ex: 'salon', 'télé'"},
        "domain": {"type": "string", "description": "ex: light, switch, media_player, cover, climate"},
    },
)
async def search_entities(ctx: Ctx, query: str = "", domain: str = ""):
    _require(ctx)
    q = query.lower().strip()
    out = []
    for st in await ctx.app.ha.states():
        entity_id = st.get("entity_id", "")
        name = (st.get("attributes") or {}).get("friendly_name", entity_id)
        if domain and not entity_id.startswith(domain + "."):
            continue
        if q and q not in entity_id.lower() and q not in str(name).lower():
            continue
        out.append({"entity_id": entity_id, "name": name, "state": st.get("state")})
        if len(out) >= 40:
            break
    return out


@module.action("get_state", "Lire l'état d'un appareil.", params={"entity_id": {"type": "string"}}, required=["entity_id"])
async def get_state(ctx: Ctx, entity_id: str):
    _require(ctx)
    st = await ctx.app.ha.get_state(entity_id)
    if not st:
        raise ActionError(f"Entité introuvable : {entity_id}")
    attrs = st.get("attributes") or {}
    keep = {k: v for k, v in attrs.items() if k in {"friendly_name", "brightness", "volume_level", "media_title", "source", "temperature", "current_temperature", "current_position", "unit_of_measurement"}}
    return {"entity_id": entity_id, "state": st.get("state"), "attributes": keep}


@module.action(
    "call_service",
    "Agir sur un appareil via un service Home Assistant. Exemples : light.turn_on (data: brightness_pct, color_name), "
    "light.turn_off, switch.toggle, media_player.turn_on, media_player.volume_set (data: volume_level 0-1), "
    "media_player.select_source (data: source), cover.open_cover, climate.set_temperature (data: temperature).",
    params={
        "domain": {"type": "string"},
        "service": {"type": "string"},
        "entity_id": {"type": "string"},
        "data": {"type": "object", "description": "Paramètres supplémentaires du service"},
    },
    required=["domain", "service"],
)
async def call_service(ctx: Ctx, domain: str, service: str, entity_id: str = "", data: dict | None = None):
    _require(ctx)
    if domain in {"lock", "alarm_control_panel"} and not ctx.is_admin:
        raise ActionError("Seul l'hôte peut agir sur les serrures et l'alarme")
    payload = dict(data or {})
    if entity_id:
        payload["entity_id"] = entity_id
    await ctx.app.ha.call_service(domain, service, payload)
    return {"ok": True}
