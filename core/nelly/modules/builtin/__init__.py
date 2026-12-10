"""Modules intégrés. Chaque fichier expose une variable `module`."""

TARGET = {
    "type": "string",
    "description": (
        "Où agir : 'current' (le hub qui a reçu la demande, par défaut), 'all' (tous les hubs), "
        "un nom de pièce (ex: 'salon'), 'user:<prénom>' (là où se trouve la personne) ou le nom d'un hub."
    ),
}
