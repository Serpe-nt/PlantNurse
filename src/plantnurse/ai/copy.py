"""The texts the ai package writes for members in code (i18n.md section 5 rule 9): one catalog.

Model-written texts are not here; they are English and go through `Translations`. What goes to the model
(the "Reply in ..." lines, the prompts) is English and lives with the code that sends it.
"""

from __future__ import annotations

from typing import Final

from plantnurse.i18n import Catalog

AI: Final = Catalog(
    "ai",
    en={
        "guard.water": "Note: the soil check says not to water yet.",
        "guard.feed": "Note: feeding is on hold for this plant right now.",
    },
    uk={
        "guard.water": "Примітка: перевірка ґрунту показує, що поливати ще рано.",
        "guard.feed": "Примітка: підживлення цієї рослини зараз призупинено.",
    },
)
