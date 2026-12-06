"""Takım rozetleri için kısa kod ve renkler (logo yok, sadece kulüp renkleri)."""

from __future__ import annotations

import hashlib

# ad -> (kısa kod, ana renk, ikinci renk)
TEAMS: dict[str, tuple[str, str, str]] = {
    "Fenerbahçe": ("FB", "#0b1f4b", "#ffed00"),
    "Beşiktaş": ("BJK", "#111111", "#ffffff"),
    "Galatasaray": ("GS", "#a90432", "#fdb912"),
    "Trabzonspor": ("TS", "#6d1a36", "#74b9e7"),
    "Gençlerbirliği": ("GB", "#c8102e", "#111111"),
    "İstanbul Başakşehir": ("İBF", "#f26522", "#0d2c54"),
    "Çorum FK": ("ÇOR", "#c8102e", "#111111"),
    "Samsunspor": ("SAM", "#e30613", "#ffffff"),
    "Göztepe": ("GÖZ", "#ffd200", "#c8102e"),
    "Çaykur Rizespor": ("RİZ", "#009a44", "#0067b1"),
    "Konyaspor": ("KON", "#00843d", "#ffffff"),
    "Gaziantep": ("GFK", "#c8102e", "#111111"),
    "Alanyaspor": ("ALN", "#f58220", "#00843d"),
    "Eyüpspor": ("EYP", "#6b2c91", "#ffd200"),
    "Amed SK": ("AMD", "#00843d", "#c8102e"),
    "Erzurumspor": ("ERZ", "#0067b1", "#ffffff"),
    "Kasımpaşa": ("KAS", "#002d72", "#ffffff"),
    "Kocaelispor": ("KOC", "#00843d", "#111111"),
}

_PALETTE = ["#2563eb", "#dc2626", "#16a34a", "#9333ea", "#ea580c", "#0891b2", "#be185d", "#4d7c0f"]


def _luminance(hex_color: str) -> float:
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i : i + 2], 16) / 255 for i in (0, 2, 4))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def team_style(name: str) -> dict:
    if name in TEAMS:
        code, c1, c2 = TEAMS[name]
    else:
        idx = int(hashlib.md5(name.encode()).hexdigest(), 16)
        c1 = _PALETTE[idx % len(_PALETTE)]
        c2 = "#ffffff"
        code = "".join(w[0] for w in name.split()[:3]).upper() if " " in name else name[:3].upper()
    fg = "#111111" if _luminance(c1) > 0.6 else "#ffffff"
    return {"code": code, "bg": c1, "accent": c2, "fg": fg}


def initials(name: str) -> str:
    parts = [p for p in name.replace(".", " ").replace("_", " ").split() if p]
    if not parts:
        return "?"
    if len(parts) == 1:
        return parts[0][:2].upper()
    return (parts[0][0] + parts[1][0]).upper()
