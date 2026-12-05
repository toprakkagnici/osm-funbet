"""Fikstür üretimi ve metinden içe aktarma."""

from __future__ import annotations

import random
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta


@dataclass
class FixtureRow:
    matchday: int
    kickoff: datetime
    home: str
    away: str


def round_robin(teams: list[str], double: bool = True, shuffle: bool = False, seed: int | None = None) -> list[list[tuple[str, str]]]:
    """Çember yöntemiyle lig fikstürü. Her eleman bir haftadır: [(ev, dep), ...].

    Çift devrede ikinci yarı, ilk yarının ev/deplasman ters çevrilmiş halidir.
    Tek sayıda takım varsa her hafta bir takım bay geçer.
    """
    teams = list(teams)
    if shuffle:
        random.Random(seed).shuffle(teams)
    if len(teams) % 2 == 1:
        teams.append(None)  # bay
    n = len(teams)
    rounds: list[list[tuple[str, str]]] = []
    rot = teams[:]
    for r in range(n - 1):
        pairs = []
        for i in range(n // 2):
            a, b = rot[i], rot[n - 1 - i]
            if a is None or b is None:
                continue
            # Ev/deplasman dengesi: sabit takım haftaya göre değişir,
            # diğer eşleşmelerde çift/tek sırasına göre
            if i == 0:
                pairs.append((a, b) if r % 2 == 0 else (b, a))
            else:
                pairs.append((a, b) if i % 2 == 1 else (b, a))
        rounds.append(pairs)
        rot = [rot[0]] + [rot[-1]] + rot[1:-1]
    if double:
        rounds = rounds + [[(b, a) for a, b in rnd] for rnd in rounds]
    return rounds


def schedule(rounds: list[list[tuple[str, str]]], start: date, kick_time: time, days_between: int = 1) -> list[FixtureRow]:
    rows = []
    for idx, rnd in enumerate(rounds):
        d = start + timedelta(days=idx * days_between)
        ko = datetime.combine(d, kick_time)
        for home, away in rnd:
            rows.append(FixtureRow(idx + 1, ko, home, away))
    return rows


_DATE_PATTERNS = [
    "%Y-%m-%d %H:%M",
    "%d.%m.%Y %H:%M",
    "%d/%m/%Y %H:%M",
    "%Y-%m-%d",
    "%d.%m.%Y",
    "%d/%m/%Y",
]


def _parse_dt(s: str, default_time: time) -> datetime:
    s = s.strip()
    for fmt in _DATE_PATTERNS:
        try:
            dt = datetime.strptime(s, fmt)
            if "%H" not in fmt:
                dt = datetime.combine(dt.date(), default_time)
            return dt
        except ValueError:
            continue
    raise ValueError(f"Tarih anlaşılamadı: '{s}'")


def parse_fixture_text(text: str, default_time: time) -> list[FixtureRow]:
    """Satır biçimleri (ayraç ; , veya TAB):

        Tarih [Saat];Ev;Deplasman
        Hafta;Tarih [Saat];Ev;Deplasman

    Hafta verilmezse, farklı tarihler sırayla 1, 2, 3... haftası sayılır.
    Ev ve deplasman arasında "-" ya da "vs" da kullanılabilir:
        2026-12-06 20:00;Galatasaray - Fenerbahçe
    """
    parsed: list[tuple[int | None, datetime, str, str]] = []
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = [p.strip() for p in re.split(r"[;\t]|,(?=\S)", line) if p.strip()]
        try:
            if len(parts) == 2:
                parts = [parts[0]] + _split_pair(parts[1])
            if len(parts) == 3:
                md = None
                dt = _parse_dt(parts[0], default_time)
                home, away = parts[1], parts[2]
            elif len(parts) == 4:
                md = int(parts[0])
                dt = _parse_dt(parts[1], default_time)
                home, away = parts[2], parts[3]
            else:
                raise ValueError("beklenen biçim: Tarih;Ev;Deplasman")
        except ValueError as e:
            raise ValueError(f"Satır {lineno}: {e}") from None
        parsed.append((md, dt, home, away))

    if any(p[0] is None for p in parsed):
        dates = sorted({p[1].date() for p in parsed})
        md_of = {d: i + 1 for i, d in enumerate(dates)}
        parsed = [(md if md is not None else md_of[dt.date()], dt, h, a) for md, dt, h, a in parsed]

    return [FixtureRow(md, dt, h, a) for md, dt, h, a in parsed]


def _split_pair(s: str) -> list[str]:
    m = re.split(r"\s+(?:-|–|vs\.?|v)\s+", s, maxsplit=1, flags=re.IGNORECASE)
    if len(m) != 2:
        raise ValueError(f"ev/deplasman ayrılamadı: '{s}'")
    return [m[0].strip(), m[1].strip()]


def parse_teams_text(text: str) -> list[tuple[str, str, float | None]]:
    """Satır biçimi: Takım;Menajer;Kadro değeri (milyon). Menajer ve değer isteğe bağlı."""
    out = []
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = [p.strip() for p in re.split(r"[;\t]", line)]
        name = parts[0]
        manager = parts[1] if len(parts) > 1 else ""
        value = None
        if len(parts) > 2 and parts[2]:
            try:
                value = parse_money(parts[2])
            except ValueError:
                raise ValueError(f"Satır {lineno}: değer anlaşılamadı '{parts[2]}'") from None
        out.append((name, manager, value))
    return out


def parse_money(s: str) -> float:
    """'245.5', '245,5', '245.5M', '1.2B', '245 500 000' gibi değerleri milyon cinsine çevirir."""
    s = s.strip().upper().replace("€", "").replace(" ", "")
    mult = 1.0
    if s.endswith("B") or s.endswith("MLR"):
        mult = 1000.0
        s = s.rstrip("B").removesuffix("MLR")
    elif s.endswith("M") or s.endswith("MN"):
        s = s.removesuffix("MN").rstrip("M")
    elif s.endswith("K"):
        mult = 0.001
        s = s.rstrip("K")
    if s.count(".") > 1:  # 245.500.000
        s = s.replace(".", "").replace(",", ".")
    elif s.count(",") > 1:  # 245,500,000
        s = s.replace(",", "")
    elif "," in s and "." in s:
        if s.index(",") < s.index("."):  # 1,234.5
            s = s.replace(",", "")
        else:  # 1.234,5
            s = s.replace(".", "").replace(",", ".")
    elif "," in s:
        s = s.replace(",", ".")
    v = float(s)
    if v > 100000:  # ham euro girilmiş
        v = v / 1_000_000
    return v * mult
