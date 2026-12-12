#!/usr/bin/env python3
"""
Generuje finalne diagramy dokumentacji Courser (PNG).

Wymaga Graphviz CLI (`dot`) w PATH:
  macOS:  brew install graphviz
  Ubuntu: sudo apt install graphviz
oraz Pillow (ikony): pip install pillow

Użycie:
  python3 generate.py
  python3 generate.py --out ./out
"""

from __future__ import annotations

import argparse
import functools
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

# Wspólna paleta — te same kolory / style we wszystkich diagramach.
C = {
    "bg": "#F7F8FA",
    "ink": "#111827",
    "muted": "#6B7280",
    "line": "#9CA3AF",
    "card": "#FFFFFF",
    "border": "#D1D5DB",
    "cluster": "#E5E7EB",
    "navy": "#1F2937",
    "teal": "#0F766E",
    "teal_bg": "#ECFDF5",
    "blue": "#1D4ED8",
    "blue_bg": "#EFF6FF",
    "amber": "#B45309",
    "amber_bg": "#FFFBEB",
    "brown": "#9A3412",
    "brown_bg": "#FFF7ED",
    "violet": "#5B21B6",
    "violet_bg": "#F5F3FF",
    "slate": "#475569",
    "slate_bg": "#F1F5F9",
    "red": "#B91C1C",
    "red_bg": "#FEF2F2",
}

# Wspólne atrybuty grafu (spójna „objętość” i odstępy).
GRAPH_BASE = {
    "bgcolor": C["bg"],
    "fontname": "Helvetica",
    "fontsize": "20",
    "labelloc": "t",
    "pad": "0.6",
    "ranksep": "1.15",
    "nodesep": "0.75",
}


def require_dot() -> str:
    path = shutil.which("dot")
    if not path:
        print("ERROR: nie znaleziono Graphviz `dot` w PATH.", file=sys.stderr)
        print("Instalacja: brew install graphviz  |  sudo apt install graphviz", file=sys.stderr)
        sys.exit(1)
    return path


_SPLIT_RE = re.compile(r"@split:(\w+)@")


def card_bg(name: str, tint: str) -> str:
    """Tło karty: tint nad linią nagłówka, biel pod nią.

    Komórka z własnym BGCOLOR jest prostokątem malowanym na łuku ramki STYLE="rounded"
    i ścina rogi — dlatego kolor nagłówka daje gradient ze skokiem na tle całej tabeli
    (przycinany do zaokrąglenia). Pozycję skoku uzupełnia resolve_card_splits().
    """
    return f'BGCOLOR="{tint};@split:{name}@:{C["card"]}" GRADIENTANGLE="270"'


def resolve_card_splits(dot_bin: str, source: str, engine: str) -> str:
    """Mierzy w pierwszym przebiegu (-Tjson), gdzie leży linia nagłówka każdej karty."""
    if not _SPLIT_RE.search(source):
        return source
    probe = _SPLIT_RE.sub("0.5", source)
    result = subprocess.run([dot_bin, f"-K{engine}", "-Tjson"], input=probe.encode("utf-8"), capture_output=True)
    if result.returncode != 0:
        print(result.stderr.decode("utf-8", errors="replace"), file=sys.stderr)
        raise RuntimeError("Nie udało się zmierzyć nagłówków kart")
    fracs: dict[str, float] = {}
    for obj in json.loads(result.stdout).get("objects", []):
        ops = obj.get("_ldraw_", [])
        start = next((i for i, op in enumerate(ops) if op.get("op") == "C" and "stops" in op), None)
        if start is None:
            continue
        top, bottom = ops[start]["p0"][1], ops[start]["p1"][1]
        outline = next(op for op in ops[start:] if op.get("op") in ("B", "b"))
        xs = [p[0] for p in outline["points"]]
        width = max(xs) - min(xs)
        # Linia nagłówka = pierwszy wypełniony prostokąt na całą szerokość karty.
        for op in ops[start:]:
            if op.get("op") != "P":
                continue
            px = [p[0] for p in op["points"]]
            py = [p[1] for p in op["points"]]
            if max(px) - min(px) >= 0.9 * width:
                fracs[obj["name"]] = (top - (max(py) + min(py)) / 2) / (top - bottom)
                break
    return _SPLIT_RE.sub(lambda m: f"{fracs.get(m.group(1), 0.3):.4f}", source)


def render(dot_bin: str, source: str, output: Path, *, engine: str = "dot") -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    cmd = [dot_bin, f"-K{engine}", "-Tpng", "-Gdpi=180", f"-o{output}"]
    result = subprocess.run(
        cmd,
        input=source.encode("utf-8"),
        capture_output=True,
    )
    if result.returncode != 0:
        print(result.stderr.decode("utf-8", errors="replace"), file=sys.stderr)
        raise RuntimeError(f"Nie udało się wyrenderować {output.name}")
    print(f"  ✓ {output}")


def render_plantuml(source: str, output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        ["plantuml", "-tpng", "-Sdpi=140", "-pipe"],
        input=source.encode("utf-8"),
        capture_output=True,
    )
    if result.returncode != 0 or not result.stdout.startswith(b"\x89PNG"):
        print(result.stderr.decode("utf-8", errors="replace"), file=sys.stderr)
        raise RuntimeError(f"PlantUML nie wyrenderował {output.name}")
    output.write_bytes(result.stdout)
    print(f"  ✓ {output}")


def pad_square_white(path: Path) -> None:
    """Dopełnia obraz białym tłem do kwadratu, bez skalowania treści."""
    from PIL import Image

    img = Image.open(path).convert("RGB")
    side = max(img.size)
    if img.size == (side, side):
        return
    canvas = Image.new("RGB", (side, side), "white")
    canvas.paste(img, ((side - img.width) // 2, (side - img.height) // 2))
    canvas.save(path, dpi=(140, 140))


def graph_attrs(**extra: str) -> str:
    attrs = {**GRAPH_BASE, **extra}
    return ",\n    ".join(f'{k}="{v}"' for k, v in attrs.items())


def html_lines(text: str) -> str:
    """HTML labels ignore \\n — use <BR/> instead."""
    return text.replace("\\n", "\n").replace("\n", "<BR/>")


def box(
    name: str,
    title: str,
    subtitle: str,
    *,
    fill: str,
    border: str,
    width: float = 2.6,
    title_color: str | None = None,
) -> str:
    """Jednolity kafelek komponentu."""
    title_color = title_color or C["ink"]
    return f'''{name} [
      shape=plaintext
      label=<
        <TABLE BORDER="0" CELLBORDER="2" CELLSPACING="0" CELLPADDING="14"
               COLOR="{border}" BGCOLOR="{fill}" WIDTH="{int(width * 72)}">
          <TR><TD ALIGN="CENTER"><FONT COLOR="{title_color}" POINT-SIZE="13"><B>{html_lines(title)}</B></FONT></TD></TR>
          <TR><TD ALIGN="CENTER" BGCOLOR="{C["card"]}">
            <FONT COLOR="{C["muted"]}" POINT-SIZE="11">{html_lines(subtitle)}</FONT>
          </TD></TR>
        </TABLE>
      >
    ];'''


def flow_step(name: str, title: str, detail: str, *, fill: str, border: str) -> str:
    return f'''{name} [
      shape=plaintext
      label=<
        <TABLE BORDER="0" CELLBORDER="2" CELLSPACING="0" CELLPADDING="12"
               COLOR="{border}" BGCOLOR="{fill}">
          <TR><TD ALIGN="LEFT"><FONT COLOR="{C["ink"]}" POINT-SIZE="12"><B>{html_lines(title)}</B></FONT></TD></TR>
          <TR><TD ALIGN="LEFT" BGCOLOR="{C["card"]}">
            <FONT COLOR="{C["muted"]}" POINT-SIZE="10">{html_lines(detail)}</FONT>
          </TD></TR>
        </TABLE>
      >
    ];'''


def rule_card(name: str, text: str) -> str:
    return f'''{name} [
      shape=plaintext
      label=<
        <TABLE BORDER="0" CELLBORDER="2" CELLSPACING="0" CELLPADDING="11"
               COLOR="{C["border"]}" BGCOLOR="{C["card"]}">
          <TR><TD ALIGN="LEFT"><FONT COLOR="{C["ink"]}" POINT-SIZE="11">{html_lines(text)}</FONT></TD></TR>
        </TABLE>
      >
    ];'''


def actor_node(name: str, label: str) -> str:
    """Klasyczny aktor UML (piktogram + podpis)."""
    return f'''{name} [
      shape=plaintext
      label=<
        <TABLE BORDER="0" CELLBORDER="0" CELLSPACING="0" CELLPADDING="2">
          <TR><TD ALIGN="CENTER"><FONT POINT-SIZE="28" COLOR="{C["navy"]}">●</FONT></TD></TR>
          <TR><TD ALIGN="CENTER"><FONT POINT-SIZE="14" COLOR="{C["navy"]}">╱│╲</FONT></TD></TR>
          <TR><TD ALIGN="CENTER"><FONT POINT-SIZE="14" COLOR="{C["navy"]}">│</FONT></TD></TR>
          <TR><TD ALIGN="CENTER"><FONT POINT-SIZE="14" COLOR="{C["navy"]}">╱ ╲</FONT></TD></TR>
          <TR><TD ALIGN="CENTER"><FONT POINT-SIZE="11" COLOR="{C["ink"]}"><B>{html_lines(label)}</B></FONT></TD></TR>
        </TABLE>
      >
    ];'''


def use_case(name: str, label: str, *, color: str | None = None) -> str:
    stroke = color or C["teal"]
    return (
        f'{name} [label=<{html_lines(label)}>, shape=ellipse, style="filled", '
        f'fillcolor="{C["card"]}", color="{stroke}", fontcolor="{C["ink"]}", '
        f'fontname="Helvetica", fontsize=11, margin="0.15,0.1"];'
    )


def _port(raw: str) -> str:
    cleaned = "".join(ch if ch.isalnum() else "_" for ch in raw.strip().lower())
    return cleaned.strip("_") or "col"


def table(
    name: str,
    title: str,
    rows: list[tuple[str, str]],
    *,
    header: str | None = None,
) -> str:
    header = header or C["navy"]
    body_rows: list[str] = []
    for col, typ in rows:
        port = _port(col.split()[0] if col else "col")
        body_rows.append(
            f'<TR><TD ALIGN="LEFT" PORT="{port}" BGCOLOR="{C["card"]}">'
            f'<FONT COLOR="{C["ink"]}">{col}</FONT></TD>'
            f'<TD ALIGN="LEFT" BGCOLOR="{C["card"]}">'
            f'<FONT COLOR="{C["muted"]}">{typ}</FONT></TD></TR>'
        )
    body = "\n".join(body_rows)
    return f'''{name} [label=<
<TABLE BORDER="0" CELLBORDER="1" CELLSPACING="0" CELLPADDING="6" COLOR="{C["border"]}" BGCOLOR="{C["card"]}">
  <TR><TD COLSPAN="2" BGCOLOR="{header}" PORT="title"><FONT COLOR="white"><B>{title}</B></FONT></TD></TR>
  {body}
</TABLE>>];'''



# ---------------------------------------------------------------------------
# Ikony (rysowane Pillow → PNG; osadzane w etykietach HTML przez <IMG>)
# ---------------------------------------------------------------------------

ICON_DIR = Path(__file__).resolve().parent / "icons"

# Rodzaj klasyfikatora UML -> (litera w kółku, kolor) — jak w IDE / PlantUML.
UML_KINDS = {
    "entity": ("C", "#16A34A"),
    "enumeration": ("E", "#D97706"),
    "record": ("R", "#7C3AED"),
    "service": ("S", "#334155"),
}


def _hex(color: str) -> tuple[int, int, int]:
    color = color.lstrip("#")
    return tuple(int(color[i:i + 2], 16) for i in (0, 2, 4))


@functools.cache
def make_icons() -> dict[str, str]:
    """Rysuje płaskie ikony (biały glif na kolorowym zaokrąglonym kwadracie)."""
    from PIL import Image, ImageDraw, ImageFont

    ICON_DIR.mkdir(parents=True, exist_ok=True)
    S, W = 256, (255, 255, 255, 255)

    def base(accent: str):
        img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle((8, 8, S - 8, S - 8), radius=60, fill=_hex(accent) + (255,))
        return img, d, _hex(accent) + (255,)

    def database(d, a):
        d.rectangle((70, 76, 186, 180), fill=W)
        d.ellipse((70, 154, 186, 206), fill=W)
        d.ellipse((70, 50, 186, 102), fill=W)
        d.arc((70, 50, 186, 102), 0, 180, fill=a, width=8)
        d.arc((70, 92, 186, 144), 0, 180, fill=a, width=8)
        d.arc((70, 128, 186, 180), 0, 180, fill=a, width=8)

    def volume(d, a):
        d.rounded_rectangle((50, 78, 206, 178), radius=22, fill=W)
        d.line((50, 128, 206, 128), fill=a, width=8)
        d.ellipse((164, 142, 182, 160), fill=a)
        d.ellipse((164, 96, 182, 114), fill=a)
        d.line((74, 105, 140, 105), fill=a, width=8)
        d.line((74, 151, 140, 151), fill=a, width=8)

    def migration(d, a):
        d.rounded_rectangle((70, 40, 186, 216), radius=14, fill=W)
        for y in (76, 102, 128):
            d.line((94, y, 162, y), fill=a, width=9)
        d.line((128, 150, 128, 192), fill=a, width=10)
        d.polygon([(108, 176), (148, 176), (128, 200)], fill=a)

    def server(d, a):
        for top in (46, 104, 162):
            d.rounded_rectangle((52, top, 204, top + 48), radius=12, fill=W)
            d.ellipse((70, top + 16, 86, top + 32), fill=a)
            d.line((112, top + 24, 182, top + 24), fill=a, width=8)

    def image(d, a):
        d.rounded_rectangle((46, 62, 210, 194), radius=14, fill=W)
        d.polygon([(64, 178), (110, 116), (142, 156), (166, 130), (194, 178)], fill=a)
        d.ellipse((156, 82, 182, 108), fill=a)

    def shield(d, a):
        d.polygon([(128, 38), (204, 64), (200, 136), (128, 218), (56, 136), (52, 64)], fill=W)
        d.ellipse((110, 92, 146, 128), fill=a)
        d.rectangle((120, 118, 136, 164), fill=a)

    def window(d, a):
        d.rounded_rectangle((42, 56, 214, 200), radius=16, fill=W)
        d.line((42, 94, 214, 94), fill=a, width=8)
        for x in (66, 88, 110):
            d.ellipse((x - 7, 69, x + 7, 83), fill=a)
        d.line([(112, 120), (84, 146), (112, 172)], fill=a, width=10, joint="curve")
        d.line([(144, 120), (172, 146), (144, 172)], fill=a, width=10, joint="curve")

    def globe(d, a):
        d.ellipse((48, 48, 208, 208), outline=W, width=14)
        d.ellipse((98, 48, 158, 208), outline=W, width=10)
        d.line((48, 128, 208, 128), fill=W, width=10)
        d.arc((60, 70, 196, 110), 180, 360, fill=W, width=8)
        d.arc((60, 146, 196, 186), 0, 180, fill=W, width=8)

    spec = {
        "database": (database, C["navy"]),
        "volume_pg": (volume, C["navy"]),
        "volume_media": (volume, C["violet"]),
        "migration": (migration, C["slate"]),
        "server_user": (server, C["blue"]),
        "server_quiz": (server, C["teal"]),
        "image": (image, C["violet"]),
        "shield": (shield, C["amber"]),
        "window": (window, C["red"]),
        "globe": (globe, C["ink"]),
    }
    paths: dict[str, str] = {}
    for name, (draw, accent) in spec.items():
        img, d, a = base(accent)
        draw(d, a)
        out = ICON_DIR / f"{name}.png"
        img.resize((128, 128), Image.LANCZOS).save(out, dpi=(72, 72))
        paths[name] = str(out)

    for name, accent in (("table_teal", C["teal"]), ("table_brown", C["brown"]),
                         ("table_amber", C["amber"]), ("table_blue", C["blue"]),
                         ("table_navy", C["navy"])):
        img, d, a = base(accent)
        d.rounded_rectangle((44, 58, 212, 198), radius=14, fill=W)
        d.rectangle((44, 92, 212, 100), fill=a)
        for y in (130, 162):
            d.line((44, y, 212, y), fill=a, width=6)
        d.line((112, 100, 112, 198), fill=a, width=6)
        out = ICON_DIR / f"{name}.png"
        img.resize((128, 128), Image.LANCZOS).save(out, dpi=(72, 72))
        paths[name] = str(out)

    font = None
    for candidate, index in (("/System/Library/Fonts/Helvetica.ttc", 1),
                             ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 0)):
        try:
            font = ImageFont.truetype(candidate, 150, index=index)
            break
        except OSError:
            continue
    if font is None:
        font = ImageFont.load_default(size=150)
    for letter, accent in UML_KINDS.values():
        img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.ellipse((12, 12, S - 12, S - 12), fill=_hex(accent) + (255,))
        d.text((S / 2, S / 2 + 4), letter, fill=W, font=font, anchor="mm")
        out = ICON_DIR / f"kind_{letter}.png"
        img.resize((128, 128), Image.LANCZOS).save(out, dpi=(72, 72))
        paths[f"kind_{letter}"] = str(out)
    return paths


@functools.cache
def legend_glyph(kind: str) -> str:
    """Próbka linii do legendy (notacja ER / UML), rysowana Pillow."""
    from PIL import Image, ImageDraw

    ICON_DIR.mkdir(parents=True, exist_ok=True)
    k = 4
    w, h, mid = 120 * k, 24 * k, 12 * k
    color, line_style, left, right = {
        "er_one_many": (C["ink"], "solid", "one", "many"),
        "er_opt_many": (C["ink"], "solid", "opt", "many"),
        "cascade": (C["ink"], "solid", None, None),
        "set_null": (C["ink"], "dashed", None, None),
        "no_action": (C["ink"], "dotted", None, None),
        "composition": (C["slate"], "solid", "diamond", None),
        "association": (C["slate"], "solid", None, "vee"),
        "dependency": (C["slate"], "dashed", None, "vee"),
        "id_ref": (C["line"], "dashed", None, "vee"),
    }[kind]
    rgb = _hex(color) + (255,)
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    lw = 2 * k
    x0, x1 = 6 * k, w - 6 * k
    if line_style == "solid":
        d.line((x0, mid, x1, mid), fill=rgb, width=lw)
    else:
        dash, gap = (10 * k, 6 * k) if line_style == "dashed" else (2 * k, 5 * k)
        x = x0
        while x < x1:
            d.line((x, mid, min(x + dash, x1), mid), fill=rgb, width=lw)
            x += dash + gap
    r = 4 * k
    if left == "one":
        for x in (x0 + 4 * k, x0 + 9 * k):
            d.line((x, mid - 7 * k, x, mid + 7 * k), fill=rgb, width=lw)
    if left == "opt":
        d.line((x0 + 4 * k, mid - 7 * k, x0 + 4 * k, mid + 7 * k), fill=rgb, width=lw)
        d.ellipse((x0 + 9 * k, mid - r, x0 + 9 * k + 2 * r, mid + r), fill=(255, 255, 255, 255), outline=rgb, width=lw)
    if left == "diamond":
        d.polygon([(x0, mid), (x0 + 9 * k, mid - 6 * k), (x0 + 18 * k, mid), (x0 + 9 * k, mid + 6 * k)], fill=rgb)
    if right == "many":
        tip = x1
        for dy in (-8 * k, 0, 8 * k):
            d.line((tip - 12 * k, mid, tip, mid + dy), fill=rgb, width=lw)
        d.ellipse((tip - 22 * k, mid - r, tip - 22 * k + 2 * r, mid + r), fill=(255, 255, 255, 255), outline=rgb, width=lw)
    if right == "vee":
        d.line((x1 - 10 * k, mid - 6 * k, x1, mid), fill=rgb, width=lw)
        d.line((x1 - 10 * k, mid + 6 * k, x1, mid), fill=rgb, width=lw)
    out = ICON_DIR / f"legend_{kind}.png"
    img.resize((w // k * 2, h // k * 2), Image.LANCZOS).save(out, dpi=(72, 72))
    return str(out)


def legend_card(name: str, rows: list[tuple[str, str]], *, extra_rows: str = "") -> str:
    body = "".join(
        f'<TR><TD WIDTH="60" HEIGHT="12" FIXEDSIZE="TRUE"><IMG SRC="{legend_glyph(kind)}" SCALE="TRUE"/></TD>'
        f'<TD ALIGN="LEFT"><FONT POINT-SIZE="10" COLOR="{C["ink"]}">{text}</FONT></TD></TR>'
        for kind, text in rows
    )
    return f'''{name} [shape=plaintext, label=<
<TABLE BORDER="1" STYLE="rounded" COLOR="{C["border"]}" CELLBORDER="0" CELLSPACING="4" CELLPADDING="2" BGCOLOR="{C["card"]}">
  <TR><TD COLSPAN="2" ALIGN="LEFT"><FONT POINT-SIZE="11" COLOR="{C["muted"]}"><B>LEGENDA</B></FONT></TD></TR>
  {body}
  {extra_rows}
</TABLE>>];'''


def arch_card(
    name: str,
    icon: str,
    title: str,
    subtitle: str,
    lines: list[str],
    *,
    accent: str,
    tint: str,
    badge: str = "",
    width: int = 250,
) -> str:
    """Nowoczesny kafelek: ikona w rogu, tytuł, obraz Dockera, plakietka portu, lista cech."""
    badge_html = (
        f'<TD ALIGN="RIGHT" VALIGN="TOP">'
        f'<TABLE BORDER="0" CELLBORDER="0" CELLPADDING="3" CELLSPACING="0" BGCOLOR="{accent}" STYLE="rounded">'
        f'<TR><TD><FONT COLOR="white" POINT-SIZE="13"><B> {badge} </B></FONT></TD></TR></TABLE></TD>'
        if badge else '<TD></TD>'
    )
    body = "".join(
        f'<TR><TD ALIGN="LEFT" CELLPADDING="2"><FONT POINT-SIZE="18" COLOR="{C["ink"]}">'
        f'<FONT COLOR="{accent}">●</FONT>  {line}</FONT></TD></TR>'
        for line in lines
    )
    return f'''{name} [
      shape=plaintext
      label=<
        <TABLE BORDER="1" STYLE="rounded" COLOR="{accent}" CELLBORDER="0" CELLSPACING="0" CELLPADDING="0" {card_bg(name, tint)} WIDTH="{width}">
          <TR><TD CELLPADDING="9" ALIGN="LEFT">
            <TABLE BORDER="0" CELLBORDER="0" CELLSPACING="0" CELLPADDING="0">
              <TR>
                <TD WIDTH="30" HEIGHT="30" FIXEDSIZE="TRUE"><IMG SRC="{icon}" SCALE="TRUE"/></TD>
                <TD WIDTH="9"></TD>
                <TD ALIGN="LEFT" BALIGN="LEFT">
                  <FONT POINT-SIZE="18" COLOR="{C["ink"]}"><B>{title}</B></FONT><BR/>
                  <FONT POINT-SIZE="13" COLOR="{C["muted"]}">{subtitle}</FONT>
                </TD>
                <TD WIDTH="12"></TD>
                {badge_html}
              </TR>
            </TABLE>
          </TD></TR>
          <TR><TD HEIGHT="3" BGCOLOR="{accent}"></TD></TR>
          <TR><TD CELLPADDING="9" ALIGN="LEFT">
            <TABLE BORDER="0" CELLBORDER="0" CELLSPACING="1" CELLPADDING="0">{body}</TABLE>
          </TD></TR>
        </TABLE>
      >
    ];'''


def pill(text: str, color: str) -> str:
    """Etykieta krawędzi w kształcie „pigułki”."""
    return (
        f'<<TABLE BORDER="1" COLOR="{color}" STYLE="rounded" CELLBORDER="0" CELLPADDING="3" '
        f'CELLSPACING="0" BGCOLOR="{C["card"]}"><TR><TD>'
        f'<FONT POINT-SIZE="14" COLOR="{color}"><B>{html_lines(text)}</B></FONT></TD></TR></TABLE>>'
    )


# ---------------------------------------------------------------------------
# 1. Architektura systemu
# ---------------------------------------------------------------------------

def system_architecture() -> str:
    # Zgodne z docker-compose.yml, frontend/nginx.conf, gateway application.yml, media/nginx.conf.
    # Odczyt danych płynie w dół: baza/wolumeny → serwisy → gateway / nginx → przeglądarka.
    ic = make_icons()

    def layer(name: str, title: str, body: str) -> str:
        return f'''
  subgraph cluster_{name} {{
    label=<<FONT POINT-SIZE="16" COLOR="{C["muted"]}"><B>{title}</B></FONT>>;
    labeljust="l";
    color="{C["border"]}";
    style="rounded,dashed";
    penwidth=1.2;
    bgcolor="#FFFFFF";
    margin=22;
{body}
  }}'''

    data = layer("data", "DANE", f'''
    {arch_card("liquibase", ic["migration"], "courser-liquibase", "Liquibase · liquibase/liquibase:4.33.0",
               ["migracje przed serwisami"],
               accent=C["slate"], tint=C["slate_bg"], badge="jednorazowo")}
    {arch_card("pgdata", ic["volume_pg"], "courser-postgres-data", "wolumen bazy",
               ["dane PostgreSQL"],
               accent=C["navy"], tint=C["slate_bg"], width=230)}
    {arch_card("postgres", ic["database"], "courser-postgres", "PostgreSQL 16 · courserdb",
               ["baza courserdb"],
               accent=C["navy"], tint=C["slate_bg"], badge="5433→5432")}
    {arch_card("mediavol", ic["volume_media"], "courser-media-data", "wolumen mediów",
               ["pliki obrazów"],
               accent=C["violet"], tint=C["violet_bg"], width=230)}
    {{ rank=same; pgdata; postgres; mediavol }}
    pgdata -> postgres -> mediavol [style=invis];''')

    app = layer("app", "USŁUGI", f'''
    {arch_card("user", ic["server_user"], "courser-user-service", "user-service · Spring Boot",
               ["konta i statystyki"],
               accent=C["blue"], tint=C["blue_bg"], badge=":8082")}
    {arch_card("quiz", ic["server_quiz"], "courser-quiz", "quiz-service · Spring Boot",
               ["quizy i ranking"],
               accent=C["teal"], tint=C["teal_bg"], badge=":8081")}
    {arch_card("media", ic["image"], "courser-media", "nginx:1.27-alpine",
               ["serwuje obrazy"],
               accent=C["violet"], tint=C["violet_bg"], badge=":80")}
    {{ rank=same; user; quiz; media }}
    user -> quiz -> media [style=invis];''')

    edge = layer("edge", "WEJŚCIE", f'''
    {arch_card("gateway", ic["shield"], "courser-gateway", "Spring Cloud Gateway",
               ["JWT i trasy /api"],
               accent=C["amber"], tint=C["amber_bg"], badge="8080")}
    {arch_card("frontend", ic["window"], "courser-frontend", "nginx + Angular SPA",
               ["/api i /media"],
               accent=C["red"], tint=C["red_bg"], badge="4200→80")}''')

    client = layer("client", "PRZEGLĄDARKA", f'''
    {arch_card("browser", ic["globe"], "Przeglądarka", "poza Compose · Angular SPA",
               ["JWT i quizy gościa"],
               accent=C["ink"], tint=C["slate_bg"])}''')

    e = lambda text, color: f'label={pill(text, color)}, color="{color}"'

    return f'''
digraph SystemArchitecture {{
  graph [
    {graph_attrs(
        ranksep="0.75",
        nodesep="0.6",
        splines="spline",
        pad="0.5",
        newrank="true",
        bgcolor="#FFFFFF",
    )},
    label=<<FONT POINT-SIZE="20" COLOR="{C["ink"]}"><B>Courser — architektura systemu</B></FONT>>
  ];
  node [fontname="Helvetica"];
  edge [fontname="Helvetica", fontsize=13, color="{C["line"]}", penwidth=2, arrowsize=0.8];
{data}
{app}
{edge}
{client}

  {{ rank=min; liquibase }}
  {{ rank=max; browser }}

  liquibase -> postgres [{e("migracje · seed", C["slate"])}];
  pgdata -> postgres [dir=none, style=dotted, constraint=false, color="{C["navy"]}"];

  postgres -> user [{e("JDBC", C["blue"])}];
  postgres -> quiz [{e("JDBC", C["teal"])}];
  mediavol -> media [{e("odczyt plików", C["violet"])}];
  quiz -> mediavol [style=dashed, constraint=false, {e("zapis uploadu", C["violet"])}];

  user -> gateway [{e("/api/users/**", C["amber"])}];
  quiz -> gateway [{e("/api/quizzes/**", C["amber"])}];

  gateway -> frontend [{e("/api/**", C["red"])}];
  media -> frontend [{e("/media/**", C["red"])}];
  frontend -> browser [penwidth=2.6, {e("HTTP :4200 · SPA · API · obrazy", C["ink"])}];
}}
'''


# ---------------------------------------------------------------------------
# 2. Schemat bazy (notacja „kurzej stopki”)
# ---------------------------------------------------------------------------

def er_table(
    name: str,
    title: str,
    cols: list[tuple[str, str, str, bool]],
    *,
    accent: str,
    tint: str,
    icon: str,
    notes: list[str] | None = None,
) -> str:
    """Tabela ER: wszystkie kolumny. Porty: <kolumna>_w (wejście FK), <kolumna>_e (wyjście PK)."""
    del accent, tint, icon, notes
    rows = []
    for keys, col, typ, _not_null in cols:
        weight = ("<B>", "</B>") if "PK" in keys else ("", "")
        rows.append(
            f'<TR>'
            f'<TD PORT="{col}_w" ALIGN="LEFT">&nbsp;</TD>'
            f'<TD PORT="{col}_e" ALIGN="LEFT">'
            f'<TABLE BORDER="0" CELLBORDER="0" CELLSPACING="0" CELLPADDING="0"><TR>'
            f'<TD ALIGN="LEFT"><FONT POINT-SIZE="10" COLOR="{C["ink"]}">{weight[0]}{col}{weight[1]}</FONT></TD>'
            f'<TD ALIGN="LEFT" WIDTH="12"></TD>'
            f'<TD ALIGN="LEFT"><FONT POINT-SIZE="9" COLOR="{C["muted"]}">{typ}</FONT></TD>'
            f'</TR></TABLE>'
            f'</TD>'
            f'</TR>'
        )
    return f'''{name} [label=<
<TABLE BORDER="1" STYLE="rounded" COLOR="{C["ink"]}" CELLBORDER="0" CELLSPACING="2" CELLPADDING="3" BGCOLOR="#FFFFFF">
  <TR><TD COLSPAN="2" ALIGN="LEFT"><FONT POINT-SIZE="12" COLOR="{C["ink"]}"><B>{title}</B></FONT></TD></TR>
  {"".join(rows)}
</TABLE>>];'''


def fk_edge(parent: str, child: str, col: str, *, color: str, on_delete: str, nullable: bool = False) -> str:
    del color, on_delete
    return (
        f'{parent}:id_e:e -> {child}:{col}_w:w [dir=both, '
        f'arrowtail={"teeodot" if nullable else "teetee"}, arrowhead=crowodot, '
        f'style=solid, color="{C["ink"]}"];'
    )


def domain_cluster(name: str, title: str, color: str, tint: str, body: str) -> str:
    return f'''subgraph cluster_{name} {{
    label=<<FONT POINT-SIZE="11" COLOR="{color}"><B>{title}</B></FONT>>;
    labeljust=l; style="rounded,dashed"; color="{color}"; bgcolor="{tint}"; penwidth=1.2; margin=14;
    {body}
  }}'''


def _er_tables() -> dict[str, str]:
    """Wspólne definicje tabel ER (stan po Liquibase 021, zgodny z courserdb)."""
    ic = make_icons()
    T = lambda key, color, tint: dict(accent=C[color], tint=C[tint], icon=ic[f"table_{key}"])  # noqa: E731
    return {
        "users": er_table("users", "users", [
            ("PK", "id", "BIGINT IDENTITY", True),
            ("", "username", "VARCHAR(255)", True),
            ("UQ", "email", "VARCHAR(255)", True),
            ("", "password", "VARCHAR(255) · BCrypt", True),
            ("", "accent_color", "VARCHAR(16) = 'coral'", True),
            ("", "created_at", "TIMESTAMP", False),
        ], notes=["email zapisywany w lower case", "UQ INDEX (lower(username))", "bez kolumny role"], **T("blue", "blue", "blue_bg")),
        "refresh": er_table("refresh", "refresh_sessions", [
            ("PK", "id", "UUID", True),
            ("FK", "user_id", "BIGINT", True),
            ("", "family_id", "UUID", True),
            ("UQ", "token_hash", "VARCHAR(64) · SHA-256", True),
            ("", "created_at", "TIMESTAMP", True),
            ("", "last_used_at", "TIMESTAMP", True),
            ("", "expires_at", "TIMESTAMP", True),
        ], notes=["IDX (expires_at) · IDX (family_id)", "family_id łączy rotowane klucze"], **T("blue", "blue", "blue_bg")),
        "daily": er_table("daily", "user_daily_statistics", [
            ("PK FK", "user_id", "BIGINT", True),
            ("PK", "activity_date", "DATE", True),
            ("", "completed_quizzes", "BIGINT = 0", True),
            ("", "checked_questions", "BIGINT = 0", True),
            ("", "effectiveness_sum", "BIGINT = 0", True),
            ("", "effectiveness_count", "BIGINT = 0", True),
        ], **T("navy", "navy", "slate_bg")),
        "summary": er_table("summary", "user_quiz_summary", [
            ("PK FK", "user_id", "BIGINT", True),
            ("PK FK", "quiz_id", "BIGINT", True),
            ("", "completed_count", "BIGINT = 0", True),
        ], **T("navy", "navy", "slate_bg")),
        "retry": er_table("retry", "user_statistics_retry_keys", [
            ("PK FK", "user_id", "BIGINT", True),
            ("PK", "request_id", "UUID", True),
            ("", "created_at", "TIMESTAMPTZ", True),
        ], notes=["IDX (created_at) · usuwane po 7 dniach"], **T("navy", "navy", "slate_bg")),
        "quizzes": er_table("quizzes", "quizzes", [
            ("PK", "id", "BIGINT IDENTITY", True),
            ("", "title", "VARCHAR(255)", True),
            ("", "guest_import_source_title", "VARCHAR(255)", False),
            ("FK", "owner_user_id", "BIGINT", True),
            ("FK", "ranking_version_id", "UUID", False),
            ("", "scoring_mode", "DEFAULT | CUSTOM", True),
            ("", "allow_negative_score", "BOOLEAN = false", True),
            ("", "points_per_correct", "DOUBLE ≥ 0", True),
            ("", "incorrect_penalty", "DOUBLE ≥ 0", True),
            ("", "penalty_mode", "FRACTION | POINTS | PERCENT", True),
            ("", "random_question_order", "BOOLEAN = false", True),
            ("", "show_correct_answers", "BOOLEAN = true", True),
        ], notes=["guest_import_source_title: dedupe migracji gościa po importTitle"], **T("teal", "teal", "teal_bg")),
        "questions": er_table("questions", "questions", [
            ("PK", "id", "BIGINT IDENTITY", True),
            ("FK", "quiz_id", "BIGINT", True),
            ("", "content", "TEXT", False),
            ("", "image_key", "VARCHAR(160)", False),
        ], notes=["kolejność: JPA @OrderBy id", "image_key → plik w wolumenie mediów", "bez BYTEA / image_filename"], **T("teal", "teal", "teal_bg")),
        "answers": er_table("answers", "answers", [
            ("PK", "id", "BIGINT IDENTITY", True),
            ("FK", "question_id", "BIGINT", True),
            ("", "content", "TEXT", False),
            ("", "correct", "BOOLEAN", True),
            ("", "points", "DOUBLE", False),
        ], notes=["kolejność: JPA @OrderBy id", "points używane w trybie CUSTOM"], **T("teal", "teal", "teal_bg")),
        "share": er_table("share", "quiz_share_codes", [
            ("PK", "id", "BIGINT IDENTITY", True),
            ("UQ", "code", "VARCHAR(10)", True),
            ("", "shared_title", "VARCHAR(255)", True),
            ("FK", "ranking_version_id", "UUID", True),
            ("FK", "created_by_user_id", "BIGINT", True),
            ("", "created_at", "TIMESTAMP", True),
            ("", "expires_at", "TIMESTAMP", False),
        ], notes=["shared_title: tytuł zamrożony przy tworzeniu kodu"], **T("amber", "amber", "amber_bg")),
        "versions": er_table("versions", "quiz_ranking_versions", [
            ("PK", "id", "UUID", True),
            ("", "snapshot_json", "TEXT", True),
            ("", "content_hash", "VARCHAR(64) · SHA-256", True),
            ("", "has_logged_import", "BOOLEAN = false", True),
            ("", "created_at", "TIMESTAMP = now()", True),
        ], **T("brown", "brown", "brown_bg")),
        "attempts": er_table("attempts", "quiz_ranking_attempts", [
            ("PK", "id", "UUID", True),
            ("FK", "ranking_version_id", "UUID", True),
            ("FK", "user_id", "BIGINT", True),
            ("", "client_session_id", "UUID", True),
            ("", "started_at", "TIMESTAMP", True),
            ("", "completed_at", "TIMESTAMP", False),
            ("", "score_scaled", "INTEGER", False),
            ("", "max_score_scaled", "INTEGER", False),
            ("", "duration_ms", "BIGINT", False),
            ("", "position", "INTEGER", False),
        ], notes=["UQ (ranking_version_id, user_id, client_session_id) · ukończenie: completed_at IS NOT NULL"], **T("brown", "brown", "brown_bg")),
        "entries": er_table("entries", "quiz_ranking_entries", [
            ("PK", "id", "BIGINT IDENTITY", True),
            ("FK", "ranking_version_id", "UUID", True),
            ("FK", "user_id", "BIGINT", True),
            ("", "score_scaled", "INTEGER", True),
            ("", "max_score_scaled", "INTEGER", True),
            ("", "duration_ms", "BIGINT", True),
            ("", "completed_at", "TIMESTAMP", True),
        ], notes=["UQ (ranking_version_id, user_id) · top 5 na wersję"], **T("brown", "brown", "brown_bg")),
    }


def _same_rank(nodes: list[str]) -> str:
    joined = "; ".join(nodes)
    chain = " -> ".join(nodes)
    return f"{{ rank=same; {joined}; }}\n  {chain} [style=invis];"


def database_schema(*, landscape: bool = False, part: str = "all") -> str:
    """ERD w PlantUML. Układ liczy silnik PlantUML, nie ręczne rzędy."""
    del landscape
    tables: dict[str, list[tuple[str, str, str, bool]]] = {
        "users": [
            ("PK", "id", "BIGINT IDENTITY", True),
            ("", "username", "VARCHAR(255)", True),
            ("UQ", "email", "VARCHAR(255)", True),
            ("", "password", "VARCHAR(255), BCrypt", True),
            ("", "accent_color", "VARCHAR(16) = coral", True),
            ("", "created_at", "TIMESTAMP", False),
        ],
        "refresh_sessions": [
            ("PK", "id", "UUID", True),
            ("FK", "user_id", "BIGINT", True),
            ("", "family_id", "UUID", True),
            ("UQ", "token_hash", "VARCHAR(64), SHA-256", True),
            ("", "created_at", "TIMESTAMP", True),
            ("", "last_used_at", "TIMESTAMP", True),
            ("", "expires_at", "TIMESTAMP", True),
        ],
        "user_daily_statistics": [
            ("PK FK", "user_id", "BIGINT", True),
            ("PK", "activity_date", "DATE", True),
            ("", "completed_quizzes", "BIGINT = 0", True),
            ("", "checked_questions", "BIGINT = 0", True),
            ("", "effectiveness_sum", "BIGINT = 0", True),
            ("", "effectiveness_count", "BIGINT = 0", True),
        ],
        "user_statistics_retry_keys": [
            ("PK FK", "user_id", "BIGINT", True),
            ("PK", "request_id", "UUID", True),
            ("", "created_at", "TIMESTAMPTZ", True),
        ],
        "quizzes": [
            ("PK", "id", "BIGINT IDENTITY", True),
            ("", "title", "VARCHAR(255)", True),
            ("", "guest_import_source_title", "VARCHAR(255)", False),
            ("FK", "owner_user_id", "BIGINT", True),
            ("FK", "ranking_version_id", "UUID", False),
            ("", "scoring_mode", "DEFAULT / CUSTOM", True),
            ("", "allow_negative_score", "BOOLEAN = false", True),
            ("", "points_per_correct", "DOUBLE >= 0", True),
            ("", "incorrect_penalty", "DOUBLE >= 0", True),
            ("", "penalty_mode", "FRACTION / POINTS / PERCENT", True),
            ("", "random_question_order", "BOOLEAN = false", True),
            ("", "show_correct_answers", "BOOLEAN = true", True),
        ],
        "questions": [
            ("PK", "id", "BIGINT IDENTITY", True),
            ("FK", "quiz_id", "BIGINT", True),
            ("", "content", "TEXT", False),
            ("", "image_key", "VARCHAR(160)", False),
        ],
        "answers": [
            ("PK", "id", "BIGINT IDENTITY", True),
            ("FK", "question_id", "BIGINT", True),
            ("", "content", "TEXT", False),
            ("", "correct", "BOOLEAN", True),
            ("", "points", "DOUBLE", False),
        ],
        "user_quiz_summary": [
            ("PK FK", "user_id", "BIGINT", True),
            ("PK FK", "quiz_id", "BIGINT", True),
            ("", "completed_count", "BIGINT = 0", True),
        ],
        "quiz_ranking_versions": [
            ("PK", "id", "UUID", True),
            ("", "snapshot_json", "TEXT", True),
            ("", "content_hash", "VARCHAR(64), SHA-256", True),
            ("", "has_logged_import", "BOOLEAN = false", True),
            ("", "created_at", "TIMESTAMP = now()", True),
        ],
        "quiz_share_codes": [
            ("PK", "id", "BIGINT IDENTITY", True),
            ("UQ", "code", "VARCHAR(10)", True),
            ("", "shared_title", "VARCHAR(255)", True),
            ("FK", "ranking_version_id", "UUID", True),
            ("FK", "created_by_user_id", "BIGINT", True),
            ("", "created_at", "TIMESTAMP", True),
            ("", "expires_at", "TIMESTAMP", False),
        ],
        "quiz_ranking_attempts": [
            ("PK", "id", "UUID", True),
            ("FK", "ranking_version_id", "UUID", True),
            ("FK", "user_id", "BIGINT", True),
            ("", "client_session_id", "UUID", True),
            ("", "started_at", "TIMESTAMP", True),
            ("", "completed_at", "TIMESTAMP", False),
            ("", "score_scaled", "INTEGER", False),
            ("", "max_score_scaled", "INTEGER", False),
            ("", "duration_ms", "BIGINT", False),
            ("", "position", "INTEGER", False),
        ],
        "quiz_ranking_entries": [
            ("PK", "id", "BIGINT IDENTITY", True),
            ("FK", "ranking_version_id", "UUID", True),
            ("FK", "user_id", "BIGINT", True),
            ("", "score_scaled", "INTEGER", True),
            ("", "max_score_scaled", "INTEGER", True),
            ("", "duration_ms", "BIGINT", True),
            ("", "completed_at", "TIMESTAMP", True),
        ],
    }
    relations = [
        ("users", "refresh_sessions", "||--o{"),
        ("users", "user_daily_statistics", "||--o{"),
        ("users", "user_statistics_retry_keys", "||--o{"),
        ("users", "quizzes", "||--o{"),
        ("users", "user_quiz_summary", "||--o{"),
        ("quizzes", "questions", "||--o{"),
        ("questions", "answers", "||--o{"),
        ("quizzes", "user_quiz_summary", "||--o{"),
        ("users", "quiz_share_codes", "||--o{"),
        ("users", "quiz_ranking_attempts", "||--o{"),
        ("users", "quiz_ranking_entries", "||--o{"),
        ("quiz_ranking_versions", "quizzes", "|o--o{"),
        ("quiz_ranking_versions", "quiz_share_codes", "||--o{"),
        ("quiz_ranking_versions", "quiz_ranking_attempts", "||--o{"),
        ("quiz_ranking_versions", "quiz_ranking_entries", "||--o{"),
    ]
    groups = {
        "content": [
            ["users"],
            ["refresh_sessions", "user_daily_statistics", "user_statistics_retry_keys"],
            ["answers", "questions", "quizzes"],
            ["user_quiz_summary"],
        ],
        "ranking": [
            ["users"],
            ["quiz_ranking_versions"],
            ["quizzes"],
            ["quiz_share_codes"],
            ["quiz_ranking_attempts"],
            ["quiz_ranking_entries"],
        ],
        "all": [
            ["refresh_sessions", "user_daily_statistics", "user_statistics_retry_keys", "users"],
            ["quizzes", "questions", "answers", "user_quiz_summary"],
            ["quiz_ranking_versions", "quiz_share_codes", "quiz_ranking_attempts", "quiz_ranking_entries"],
        ],
    }
    spacing = {"content": ("12", "18"), "ranking": ("40", "60"), "all": ("48", "48")}
    rows = groups[part]
    present = {name for row in rows for name in row}

    def entity_block(name: str) -> str:
        lines = [f'entity "{name}" as {name} {{']
        for keys, col, typ, _not_null in tables[name]:
            tags = []
            if "PK" in keys:
                tags.append("<<PK>>")
            if "FK" in keys:
                tags.append("<<FK>>")
            if "UQ" in keys:
                tags.append("<<UQ>>")
            suffix = (" " + " ".join(tags)) if tags else ""
            lines.append(("PK" in keys, f"  {{field}} {col} : {typ}{suffix}"))
        pk_lines = [text for is_key, text in lines[1:] if is_key]
        other_lines = [text for is_key, text in lines[1:] if not is_key]
        lines = lines[:1]
        lines.extend(pk_lines)
        if pk_lines and other_lines:
            lines.append("  --")
        lines.extend(other_lines)
        lines.append("}")
        return "\n".join(lines)

    body = []
    for row in rows:
        blocks = [entity_block(name) for name in row]
        if part == "all" or len(blocks) == 1:
            body.extend(blocks)
        else:
            body.append("together {\n" + "\n".join(blocks) + "\n}")
    for left, right, kind in relations:
        if left in present and right in present:
            spacer = " : \"                    \"" if part == "content" and left == "questions" and right == "answers" else ""
            body.append(f"{left} {kind} {right}{spacer}")
    if part == "content":
        body.append("refresh_sessions -[hidden]down- questions")
        body.append("questions -[hidden]right---- answers")
        body.append("user_quiz_summary -[hidden]left- quizzes")
    if part == "all":
        for row in rows:
            for left, right in zip(row, row[1:]):
                body.append(f"{left} -[hidden]right- {right}")
        for col in range(max(len(row) for row in rows)):
            column = [row[col] for row in rows if col < len(row)]
            for left, right in zip(column, column[1:]):
                body.append(f"{left} -[hidden]down- {right}")
    header = [
        "@startuml",
        "skinparam backgroundColor white",
        "skinparam shadowing false",
        "skinparam monochrome true",
        "skinparam roundCorner 8",
        "skinparam nodesep " + spacing.get(part, ("24", "36"))[0],
        "skinparam ranksep " + spacing.get(part, ("24", "36"))[1],
        "hide circle",
        "top to bottom direction",
    ]
    if part == "all":
        header.append("skinparam linetype ortho")
    return "\n".join([*header, *body, "@enduml", ""])


# ---------------------------------------------------------------------------
# 3. Cykl życia quizu i rankingu — układ pionowy
# ---------------------------------------------------------------------------

_OUTCOME_TAGS = {
    "quiz": ("NOWY WIERSZ quizzes (duplikat)", "red", "red_bg"),
    "version": ("NOWA WERSJA RANKINGU (pusta tablica)", "brown", "brown_bg"),
    "same": ("TA SAMA WERSJA RANKINGU", "teal", "teal_bg"),
    "none": ("BEZ KOPII QUIZU · BEZ NOWEJ WERSJI", "slate", "slate_bg"),
}


def outcome(name: str, kinds: list[str], text: str) -> str:
    """Wynik operacji z kolorowymi znacznikami (duplikat / nowa wersja / ta sama)."""
    tags = "".join(
        f'<TR><TD ALIGN="LEFT" BGCOLOR="{C[_OUTCOME_TAGS[k][1]]}">'
        f'<FONT COLOR="white" POINT-SIZE="9"><B>{_OUTCOME_TAGS[k][0]}</B></FONT></TD></TR>'
        for k in kinds
    )
    fill = C[_OUTCOME_TAGS[kinds[0]][2]]
    return f'''{name} [
      shape=plaintext
      label=<
        <TABLE BORDER="0" CELLBORDER="1" CELLSPACING="0" CELLPADDING="7"
               COLOR="{C["border"]}" BGCOLOR="{fill}">
          {tags}
          <TR><TD ALIGN="LEFT"><FONT COLOR="{C["ink"]}" POINT-SIZE="10">{html_lines(text)}</FONT></TD></TR>
        </TABLE>
      >
    ];'''


def trigger(name: str, title: str, detail: str) -> str:
    return flow_step(name, title, detail, fill=C["card"], border=C["navy"])


def decision(name: str, text: str) -> str:
    return (
        f'{name} [label=<{html_lines(text)}>, shape=diamond, style="filled", '
        f'fillcolor="{C["amber_bg"]}", color="{C["amber"]}", fontcolor="{C["ink"]}", '
        f'fontname="Helvetica", fontsize=10, margin="0.04,0.02", penwidth=1.4];'
    )


def lane(name: str, title: str, color: str, body: str) -> str:
    return f'''
  subgraph cluster_{name} {{
    label="{title}";
    fontname="Helvetica";
    fontsize=12;
    fontcolor="{C[color]}";
    color="{C[color]}";
    style="rounded";
    bgcolor="{C["card"]}";
    margin=8;
{body}
  }}'''


def lifecycle() -> str:
    # Kolumna = operacja z QuizService; wyniki oznaczone: duplikat quizu / nowa wersja / ta sama.
    yes = f'label=" tak ", fontcolor="{C["teal"]}", color="{C["teal"]}"'
    no = f'label=" nie ", fontcolor="{C["red"]}", color="{C["red"]}"'

    create = lane("create", "1. Utworzenie", "navy", f'''
    {trigger("c_t", "POST /quizzes", "Twórca (JWT) · save()")}
    {outcome("c_q", ["quiz", "version"], "Quiz A · owner_user_id = twórca\\nensureRankingVersion → V1\\nhas_logged_import = false")}
    c_t -> c_q;''')

    edit = lane("edit", "2. Edycja treści — PUT /quizzes/{id}", "navy", f'''
    {trigger("e_t", "PUT /quizzes/{id}", "właściciel wiersza\\n(PATCH = tylko tytuł)")}
    {decision("e_d1", "content_hash\\nzmieniony?\\n(pytania +\\npunktacja)")}
    {outcome("e_same", ["same"], "Tytuł, limity (kolejność,\\npokazywanie odpowiedzi)\\nnie wchodzą do hasha")}
    {decision("e_d2", "has_logged_import\\nwersji = true?")}
    {outcome("e_new", ["version"], "Quiz dostaje V2 · tablica od zera\\nStara V1 zostaje dla kodów\\ni kopii, które na nią wskazują")}
    {outcome("e_block", ["none"], "409 RANKING_COPY_REQUIRED\\nFlaga jest na WERSJI → blokuje\\nteż twórcę oryginału")}
    e_t -> e_d1;
    e_d1 -> e_same [{no}];
    e_d1 -> e_d2 [{yes}];
    e_d2 -> e_new [{no}];
    e_d2 -> e_block [{yes}];''')

    share = lane("share", "3. Udostępnienie kodem", "amber", f'''
    {trigger("s_t", "POST /{id}/share-codes", "właściciel · ważność opcjonalna")}
    {outcome("s_o", ["none", "same"], "Nowy wiersz quiz_share_codes\\nensureRankingVersion: hash bez zmian\\n→ bieżąca wersja quizu")}
    {rule_card("s_n", "Kod jest PRZYPIĘTY do wersji z chwili\\nudostępnienia. Późniejsza edycja (bez importu)\\ndaje quizowi V2, a kod dalej wydaje V1.")}
    s_t -> s_o -> s_n;''')

    imp = lane("import", "4. Import kodem (zalogowany)", "amber", f'''
    {trigger("i_t", "POST /import-code", "odbiorca (JWT)")}
    {outcome("i_q", ["quiz", "same"], "Kopia B · owner_user_id = odbiorca\\ntreść z snapshot_json wersji kodu\\nranking_version = wersja kodu\\nhas_logged_import := true\\n(tylko gdy inny właściciel na wersji)")}
    {rule_card("i_n", "A i B mają różne wiersze quizzes,\\nale WSPÓLNĄ tablicę top 5.\\nWłasny kod nie zamraża oryginału.")}
    i_t -> i_q -> i_n;''')

    rank = lane("rank", "5. Podejście rankingowe", "brown", f'''
    {trigger("r_t", "POST /{id}/ranking-attempts", "właściciel kopii · tryb oceniany\\nquiz.id &gt; 0 · clientSessionId")}
    {outcome("r_a", ["none"], "quiz_ranking_attempts STARTED\\n(ta sama sesja → to samo podejście)")}
    {trigger("r_f", "POST …/finish", "ocena względem snapshot_json\\nwersji, nie bieżącej treści")}
    {decision("r_d", "lepszy niż\\nwłasny wpis?")}
    {outcome("r_up", ["same"], "Nowy / zaktualizowany wpis\\n(1 wpis na użytkownika w wersji)\\n→ przycięcie do top 5")}
    {outcome("r_keep", ["same"], "Wpis bez zmian\\n(podejście FINISHED zapisane)")}
    r_t -> r_a -> r_f -> r_d;
    r_d -> r_up [{yes}];
    r_d -> r_keep [{no}];''')

    guest = lane("guest", "6. Gość + migracja po zalogowaniu", "slate", f'''
    {trigger("g_t", "POST /share-code-preview", "bez JWT · gość")}
    {outcome("g_l", ["none"], "Kopia tylko w localStorage\\n+ rankingVersionId · bez rankingu")}
    {trigger("g_m", "Logowanie / rejestracja", "POST /import-archive\\nmigratingGuestQuiz = true")}
    {decision("g_d1", "wersja istnieje\\ni hash zgodny?")}
    {decision("g_d2", "właściciel ma już\\nquiz z tą wersją?")}
    {outcome("g_dup", ["none"], "Zwraca istniejący quiz\\n(bez duplikatu)")}
    {outcome("g_join", ["quiz", "same"], "Nowy wiersz (tytuł oryginału)\\nwspólna wersja\\nhas_logged_import przy innym właścicielu")}
    {decision("g_d3", "identyczny quiz\\nu właściciela?")}
    {outcome("g_priv", ["quiz", "version"], "Nowy wiersz + prywatna wersja")}
    g_t -> g_l -> g_m -> g_d1;
    g_d1 -> g_d2 [{yes}];
    g_d2 -> g_dup [{yes}];
    g_d2 -> g_join [{no}];
    g_d1 -> g_d3 [{no}];
    g_d3 -> g_dup [{yes}];
    g_d3 -> g_priv [{no}];''')

    zipimp = lane("zip", "7. Import ZIP (zalogowany)", "slate", f'''
    {trigger("z_t", "POST /import-archive", "quiz.json + _ranking.versionId\\n(hash treści liczony na serwerze)")}
    {decision("z_d", "wersja istnieje\\ni hash zgodny?")}
    {outcome("z_join", ["quiz", "same"], "Nowy wiersz · tytuł i limity\\nze snapshotu wersji\\nhas_logged_import przy innym właścicielu")}
    {outcome("z_priv", ["quiz", "version"], "Nowy wiersz; tytuł importTitle\\n+ prywatna wersja")}
    z_t -> z_d;
    z_d -> z_join [{yes}];
    z_d -> z_priv [{no}];''')

    fork = lane("fork", "8. Fork / „Kopiuj”", "red", f'''
    {trigger("f_t", "POST /{id}/fork", "menu „Kopiuj” albo potwierdzenie\\npo RANKING_COPY_REQUIRED")}
    {outcome("f_o", ["quiz", "version"], "Nowy wiersz „(kopia)” / „(kopia)(n)”\\nzawsze nowy UUID wersji\\n(nawet przy tym samym hashu)\\nOryginał i jego wersja bez zmian")}
    f_t -> f_o;''')

    cleanup = lane("cleanup", "9. Usunięcie i sprzątanie", "muted", f'''
    {trigger("d_t", "DELETE /quizzes/{id}", "właściciel wiersza")}
    {outcome("d_o", ["none"], "Usuwa tylko wiersz quizu\\nwersja zostaje (inne kopie / kody)")}
    {trigger("d_c", "Cron 03:30", "RankingDataCleanupService")}
    {outcome("d_v", ["none"], "Kody wygasłe &gt; 30 dni → usunięte\\nWersja usunięta, gdy &gt; 90 dni,\\nbrak quizu z nią i brak ważnego kodu")}
    d_t -> d_o -> d_c -> d_v;''')

    legend = f'''
  subgraph cluster_legend {{
    label="Legenda";
    fontname="Helvetica";
    fontsize=11;
    fontcolor="{C["muted"]}";
    color="{C["cluster"]}";
    style="rounded";
    bgcolor="{C["card"]}";
    margin=6;
    {outcome("lg_q", ["quiz"], "powstaje kolejny wiersz quizu")}
    {outcome("lg_v", ["version"], "nowe quiz_ranking_versions")}
    {outcome("lg_s", ["same"], "wspólna / niezmieniona tablica")}
    {outcome("lg_n", ["none"], "inne zmiany stanu")}
    lg_q -> lg_v -> lg_s -> lg_n [style=invis];
  }}'''

    return f'''
digraph QuizRankingLifecycle {{
  graph [
    {graph_attrs(
        label="Courser — cykl życia quizu i wersji rankingu (QuizService)",
        ranksep="0.3",
        nodesep="0.2",
        pad="0.3",
        splines="true",
        fontsize="18",
        newrank="true",
        compound="true",
    )}
  ];
  node [fontname="Helvetica"];
  edge [fontname="Helvetica", fontsize=9, color="{C["line"]}", penwidth=1.2, arrowsize=0.8];
{create}
{edit}
{share}
{imp}
{rank}
{guest}
{zipimp}
{fork}
{cleanup}
{legend}

  // Rząd 1: kolumny 1–5 · rząd 2: kolumny 6–9 + legenda (kolejność wymuszona pionowymi kotwicami)
  {{ rank=same; c_t; e_t; s_t; i_t; r_t }}
  {{ rank=same; g_t; z_t; f_t; d_t; lg_q }}
  c_t -> e_t -> s_t -> i_t -> r_t [style=invis, weight=20];
  g_t -> z_t -> f_t -> d_t -> lg_q [style=invis, weight=20];
  e_new -> g_t [style=invis, weight=0];
  s_n -> z_t [style=invis, weight=0];
  i_n -> f_t [style=invis, weight=0];
  r_up -> d_t [style=invis, weight=0];
  r_keep -> lg_q [style=invis, weight=0];

  // Przejścia między operacjami
  e_block -> f_t [style="dashed,bold", penwidth=2.2, constraint=false, color="{C["red"]}",
                  fontcolor="{C["red"]}", fontsize=10, arrowsize=1.1,
                  taillabel=<<B>użytkownik potwierdza kopię</B>>, labeldistance=6, labelangle=-25];
  s_n -> i_t [style=dotted, penwidth=1.8, constraint=false, color="{C["amber"]}",
              fontcolor="{C["amber"]}", label=" kod "];
  s_n -> g_t [style=dotted, penwidth=1.8, constraint=false, color="{C["amber"]}",
              fontcolor="{C["amber"]}", fontsize=10,
              taillabel=<<B>kod (gość)</B>>, labeldistance=5, labelangle=30];
}}
'''


# ---------------------------------------------------------------------------
# 4. Przypadki użycia UML — asocjacje zgodne z kodem (gateway + API + FE)
# ---------------------------------------------------------------------------

def usecases() -> str:
    # Klasyczny UML: prostokąt systemu, białe elipsy, aktorzy po lewej i prawej.
    # Pozycje przypięte (neato, pos!) — proste odcinki bez przecinania elips.
    # Uprawnienia jak w kodzie: gateway JWT, QuizController (owner_user_id),
    # QuizApiService / sidebar (gość działa wyłącznie na localStorage).
    def uc(name: str, label: str, x: float, y: float) -> str:
        return (
            f'{name} [pos="{x},{y}!", label=<{html_lines(label)}>, shape=ellipse, style="filled", '
            f'fillcolor="{C["card"]}", color="{C["ink"]}", fontcolor="{C["ink"]}", '
            f'fontname="Helvetica", fontsize=11, margin="0.1,0.05", penwidth=1.3];'
        )

    def actor(name: str, label: str, x: float, y: float) -> str:
        return actor_node(name, label).replace(f"{name} [", f'{name} [pos="{x},{y}!"', 1)

    dep = f'style=dashed, arrowhead=vee, color="{C["muted"]}", fontcolor="{C["muted"]}", fontsize=9'
    gen = f'arrowhead=onormal, arrowsize=1.4, color="{C["ink"]}", penwidth=1.3'

    return f"""
digraph UserUsecases {{
  graph [
    layout="neato"
    overlap="true"
    splines="line"
    outputorder="nodesfirst"
    bgcolor="{C["bg"]}"
    fontname="Helvetica"
    fontsize="18"
    labelloc="t"
    label="Courser — diagram przypadków użycia (UML)"
    pad="0.4"
  ];
  node [fontname="Helvetica"];
  edge [fontname="Helvetica", fontsize=9, color="{C["ink"]}", arrowhead=none, penwidth=1.1];

  system [pos="0,0.95!", shape=box, fixedsize=true, width=12.2, height=13.0,
          label="System Courser", labelloc=t, fontsize=15, fontcolor="{C["ink"]}",
          style="filled", fillcolor="{C["card"]}", color="{C["ink"]}", penwidth=2];
  title_gap [pos="0,8.1!", shape=point, style=invis, width=0.01];

  {actor("creator", "Twórca", -7.4, 6.6)}
  {actor("owner", "Właściciel quizu\\n(zalogowany)", -7.4, 0)}
  {actor("recipient", "Odbiorca\\nudostępnienia", -7.4, -6.4)}
  {actor("guest", "Niezalogowany", 7.4, 0)}

  // Twórca
  {uc("uc_create", "Tworzy quiz", -1.0, 6.4)}
  {uc("uc_media", "Zapisuje obraz\\n(≤ 16 MB, SHA-256)", 2.2, 5.3)}

  // Tylko właściciel — wachlarz wokół aktora (poza pasem do kolumny wspólnej)
  {uc("uc_fork", "Tworzy prywatną kopię\\n(fork)", -4.7, 6.0)}
  {uc("uc_edit", "Edytuje quiz\\n/ zmienia tytuł", -2.9, 4.4)}
  {uc("uc_stats", "Przegląda statystyki", -2.3, 3.3)}
  {uc("uc_ranking", "Bierze udział\\nw rankingu (top 5)", -1.6, 2.2)}
  {uc("uc_export", "Eksportuje ZIP", -1.6, -2.2)}
  {uc("uc_share", "Tworzy kod\\nudostępniania", -2.4, -3.4)}
  {uc("uc_settings", "Zmienia ustawienia konta\\n(nazwa, kolor akcentu)", -3.4, -4.6)}

  // Wspólne: właściciel (konto) i gość (localStorage)
  {uc("uc_play", "Rozwiązuje quiz\\n(nauka / oceniany)", 1.5, 1.9)}
  {uc("uc_copy", "Kopiuje quiz", 1.5, 0.7)}
  {uc("uc_delete", "Usuwa quiz", 1.5, -0.5)}
  {uc("uc_import_zip", "Importuje ZIP", 1.5, -1.7)}
  {uc("uc_import_code", "Importuje quiz\\nkodem", 1.5, -4.5)}
  {uc("uc_shared_rv", "Dołącza do wspólnej\\nwersji rankingu", -0.4, -3.2)}

  // Tylko gość
  {uc("uc_auth", "Rejestruje się\\n/ loguje", 4.6, 2.5)}
  {uc("uc_migrate", "Migruje lokalne quizy\\nna konto", 4.6, 4.0)}

  // Generalizacja aktorów
  creator -> owner [{gen}];
  recipient -> owner [{gen}];

  // Asocjacje
  creator -> uc_create;
  recipient -> uc_import_code;

  owner -> uc_edit;
  owner -> uc_stats;
  owner -> uc_ranking;
  owner -> uc_export;
  owner -> uc_share;
  owner -> uc_settings;
  owner -> uc_play;
  owner -> uc_copy;
  owner -> uc_delete;
  owner -> uc_import_zip;

  guest -> uc_auth;
  guest -> uc_play;
  guest -> uc_copy;
  guest -> uc_delete;
  guest -> uc_import_zip;
  guest -> uc_import_code;

  // «include» / «extend»
  uc_media -> uc_create [{dep}, label="«extend»\\n[nowy obraz]"];
  uc_media -> uc_edit [{dep}, label="«extend»\\n[nowy obraz]"];
  uc_auth -> uc_migrate [{dep}, label="«include»"];
  uc_fork -> uc_edit [{dep}, label="«extend»\\n[RANKING_COPY_REQUIRED]"];
  uc_ranking -> uc_play [{dep}, label="«extend»\\n[tryb oceniany]"];
  uc_shared_rv -> uc_import_code [{dep}, label="«extend»\\n[zalogowany]"];
  uc_shared_rv -> uc_import_zip [{dep}, label="«extend»\\n[zalogowany, zgodny hash]"];
}}
"""


def uml_classifier(
    name: str,
    title: str,
    attrs: list[str],
    ops: list[str] | None = None,
    *,
    kind: str = "entity",
    stereotype: str | None = None,
    accent: str,
    tint: str,
    note: str = "",
) -> str:
    """Klasyfikator UML: nagłówek (ikona rodzaju, «stereotyp», nazwa) | atrybuty | operacje."""
    icon = make_icons()[f"kind_{UML_KINDS[kind][0]}"]
    stereotype = stereotype or kind

    def compartment(lines: list[str]) -> str:
        rows = "".join(
            f'<TR><TD ALIGN="LEFT"><FONT POINT-SIZE="10" COLOR="{C["ink"]}">{line}</FONT></TD></TR>'
            for line in lines
        ) or '<TR><TD></TD></TR>'
        return (
            f'<TR><TD ALIGN="LEFT" CELLPADDING="7">'
            f'<TABLE BORDER="0" CELLBORDER="0" CELLSPACING="0" CELLPADDING="1">{rows}</TABLE></TD></TR>'
        )

    rule = f'<TR><TD HEIGHT="1" BGCOLOR="{C["border"]}" CELLPADDING="0"></TD></TR>'
    note_html = (
        f'<BR/><FONT POINT-SIZE="8" COLOR="{C["muted"]}"><I>{note}</I></FONT>' if note else ""
    )
    body = compartment(attrs)
    if ops is not None:
        body += rule + compartment(ops)
    return f'''{name} [label=<
<TABLE BORDER="1" STYLE="rounded" COLOR="{accent}" CELLBORDER="0" CELLSPACING="0" CELLPADDING="0" {card_bg(name, tint)}>
  <TR><TD CELLPADDING="7">
    <TABLE BORDER="0" CELLBORDER="0" CELLSPACING="0" CELLPADDING="0"><TR>
      <TD WIDTH="20" HEIGHT="20" FIXEDSIZE="TRUE" VALIGN="TOP"><IMG SRC="{icon}" SCALE="TRUE"/></TD>
      <TD WIDTH="6"></TD>
      <TD>
        <FONT POINT-SIZE="8" COLOR="{C["muted"]}">«{stereotype}»</FONT><BR/>
        <FONT POINT-SIZE="13" COLOR="{C["ink"]}"><B>{title}</B></FONT>{note_html}
      </TD>
      <TD WIDTH="26"></TD>
    </TR></TABLE>
  </TD></TR>
  <TR><TD HEIGHT="2" BGCOLOR="{accent}" CELLPADDING="0"></TD></TR>
  {body}
</TABLE>>];'''


def uml_note(name: str, text: str) -> str:
    return (
        f'{name} [shape=note, style=filled, fillcolor="#FEFCE8", color="#CA8A04", '
        f'fontname="Helvetica", fontsize=9, fontcolor="{C["ink"]}", margin="0.15,0.08", '
        f'label=<{html_lines(text)}>];'
    )


def assoc(tail: str, head: str, *, role: str = "", tail_mult: str = "", head_mult: str = "",
          composition: bool = False, color: str | None = None, constraint: bool = True) -> str:
    color = color or C["slate"]
    shape = 'dir=both, arrowtail=diamond, arrowhead=none' if composition else 'arrowhead=vee'
    parts = [shape, f'color="{color}"', f'fontcolor="{color}"', "penwidth=1.5"]
    if not constraint:
        parts.append("constraint=false")
    if role:
        parts.append(f'label=<<FONT POINT-SIZE="9"><I>{role}</I></FONT>>')
    if tail_mult:
        parts.append(f'taillabel=<<FONT POINT-SIZE="9"><B>{tail_mult}</B></FONT>>')
    if head_mult:
        parts.append(f'headlabel=<<FONT POINT-SIZE="9"><B>{head_mult}</B></FONT>>')
    return f'{tail} -> {head} [{", ".join(parts)}, labeldistance=1.8, labelangle=35];'


def class_diagram(*, part: str = "all") -> str:
    """part: all | quiz | user — podział dla czytelności w PDI."""
    teal = dict(accent=C["teal"], tint=C["teal_bg"])
    brown = dict(accent=C["brown"], tint=C["brown_bg"])
    amber = dict(accent=C["amber"], tint=C["amber_bg"])
    blue = dict(accent=C["blue"], tint=C["blue_bg"])
    enum = dict(kind="enumeration", accent="#D97706", tint="#FFFBEB")

    quiz_pkg = domain_cluster("quiz", "«serwis» quiz-service · entity — treść quizu", C["teal"], C["teal_bg"], "".join([
        uml_classifier("Quiz", "Quiz", [
            "- id: Long {id}",
            "- title: String",
            "- ownerUserId: Long",
            "- scoringMode: ScoringMode = DEFAULT",
            "- allowNegativeScore: boolean = false",
            "- pointsPerCorrect: double = 1",
            "- incorrectPenalty: double = 1",
            "- penaltyMode: PenaltyMode = FRACTION",
            "- randomQuestionOrder: boolean = false",
            "- showCorrectAnswers: boolean = true",
        ], [
            "+ addQuestion(q: Question): void",
        ], **teal),
        uml_classifier("Question", "Question", [
            "- id: Long {id}",
            "- content: String",
            "- imageKey: String [0..1]",
        ], [
            "+ addAnswer(a: Answer): void",
        ], **teal),
        uml_classifier("Answer", "Answer", [
            "- id: Long {id}",
            "- content: String",
            "- correct: boolean",
            "- points: Double [0..1]",
        ], [], **teal),
        uml_classifier("ScoringMode", "ScoringMode", ["DEFAULT", "CUSTOM"], **enum),
        uml_classifier("PenaltyMode", "PenaltyMode", ["FRACTION", "POINTS", "PERCENT"], **enum),
    ]))

    rank_pkg = domain_cluster("rank", "«serwis» quiz-service · entity — ranking i udostępnianie", C["brown"], C["brown_bg"], "".join([
        uml_classifier("QuizShareCode", "QuizShareCode", [
            "- id: Long {id}",
            "- code: String {unique}",
            "- createdByUserId: Long",
            "- createdAt: LocalDateTime",
            "- expiresAt: LocalDateTime [0..1]",
        ], ["# onCreate(): void  «PrePersist»"], **amber),
        uml_classifier("QuizRankingVersion", "QuizRankingVersion", [
            "- id: UUID {id}",
            "- snapshotJson: String",
            "- contentHash: String",
            "- hasLoggedImport: boolean",
            "- createdAt: LocalDateTime",
        ], [], **brown),
        uml_classifier("QuizRankingAttempt", "QuizRankingAttempt", [
            "- id: UUID {id}",
            "- userId: Long",
            "- clientSessionId: UUID",
            "- startedAt: LocalDateTime",
            "- completedAt: LocalDateTime [0..1]",
            "- scoreScaled: Integer [0..1]",
            "- maxScoreScaled: Integer [0..1]",
            "- durationMs: Long [0..1]",
            "- position: Integer [0..1]",
        ], [
            "~ created(): void  «PrePersist»",
            "+ isFinished(): boolean",
        ], **brown),
        uml_classifier("QuizRankingEntry", "QuizRankingEntry", [
            "- id: Long {id}",
            "- userId: Long",
            "- scoreScaled: int",
            "- maxScoreScaled: int",
            "- durationMs: long",
            "- completedAt: LocalDateTime",
        ], [], **brown),
        uml_classifier("RankingUser", "RankingUser", [
            "- id: Long {id, readOnly}",
            "- username: String {readOnly}",
        ], [], note="mapuje tabelę users", accent=C["slate"], tint=C["slate_bg"]),
    ]))

    user_pkg = domain_cluster("user", "«serwis» user-service — konto i statystyki", C["blue"], C["blue_bg"], "".join([
        uml_classifier("User", "User", [
            "- id: Long {id}",
            "- username: String {unique · ignoreCase}",
            "- email: String {unique}",
            "- password: String",
            "- accentColor: String = \"coral\"",
            "- createdAt: LocalDateTime",
        ], ["# onCreate(): void  «PrePersist»"], **blue),
        uml_classifier("RefreshSession", "RefreshSession", [
            "- id: UUID {id}",
            "- familyId: UUID",
            "- tokenHash: String {unique}",
            "- createdAt: LocalDateTime",
            "- lastUsedAt: LocalDateTime",
            "- expiresAt: LocalDateTime",
        ], ["~ created(): void  «PrePersist»"], **blue),
        uml_classifier("UserStatisticsService", "UserStatisticsService", [
            "- jdbc: JdbcTemplate",
        ], [
            "+ complete(userId: Long, request: CompleteStatisticsRequest): void",
            "+ daily(userId: Long): List&lt;DailyStatistics&gt;",
            "+ count(userId: Long, quizId: Long): long",
        ], kind="service", accent=C["navy"], tint=C["slate_bg"]),
        uml_classifier("DailyStatistics", "DailyStatistics", [
            "+ date: LocalDate",
            "+ completedQuizzes: long",
            "+ checkedQuestions: long",
            "+ effectivenessSum: long",
            "+ effectivenessCount: long",
        ], kind="record", note="UserStatisticsService.DailyStatistics",
           accent="#7C3AED", tint=C["violet_bg"]),
        uml_note("jdbc_note",
                 "Bez encji JPA — SQL przez JdbcTemplate:\n"
                 "• user_daily_statistics\n• user_quiz_summary\n• user_statistics_retry_keys"),
    ]))

    id_ref = f'style=dashed, arrowhead=vee, color="{C["line"]}", penwidth=1.1, arrowsize=0.7'
    dep = f'style=dashed, arrowhead=vee, color="{C["slate"]}", penwidth=1.1, arrowsize=0.7'

    legend = legend_card("legend", [
        ("composition", "kompozycja (cascade ALL + orphanRemoval)"),
        ("association", "asocjacja skierowana (@ManyToOne)"),
        ("dependency", "zależność «use» / «create»"),
        ("id_ref", "referencja po ID między serwisami"),
    ])

    bodies: list[str] = []
    edges: list[str] = []
    if part in ("all", "quiz"):
        bodies.extend([quiz_pkg, rank_pkg])
        edges.extend([
            assoc("Quiz", "Question", role="questions", tail_mult="1", head_mult="0..*", composition=True, color=C["teal"]),
            assoc("Question", "Answer", role="answers", tail_mult="1", head_mult="0..*", composition=True, color=C["teal"]),
            assoc("Quiz", "QuizRankingVersion", role="rankingVersion", tail_mult="0..*", head_mult="0..1", color=C["brown"]),
            assoc("QuizShareCode", "QuizRankingVersion", role="rankingVersion", tail_mult="0..*", head_mult="1", color=C["amber"]),
            assoc("QuizRankingAttempt", "QuizRankingVersion", role="rankingVersion", tail_mult="0..*", head_mult="1", color=C["brown"]),
            assoc("QuizRankingEntry", "QuizRankingVersion", role="rankingVersion", tail_mult="0..*", head_mult="1", color=C["brown"]),
            f'Quiz -> ScoringMode [{dep}];',
            f'Quiz -> PenaltyMode [{dep}];',
        ])
    if part in ("all", "user"):
        bodies.append(user_pkg)
        edges.extend([
            assoc("RefreshSession", "User", role="user", tail_mult="0..*", head_mult="1", color=C["blue"]),
            f'UserStatisticsService -> DailyStatistics [{dep}, label=<<FONT POINT-SIZE="9">«create»</FONT>>];',
            'UserStatisticsService -> jdbc_note [style=dashed, arrowhead=none, color="#CA8A04"];',
        ])
    if part == "all":
        edges.extend([
            f'RankingUser -> User [{dep}, label=<<FONT POINT-SIZE="9">«ta sama tabela»</FONT>>, constraint=false];',
            f'Quiz -> User [{id_ref}, constraint=false];',
            f'QuizShareCode -> User [{id_ref}, constraint=false];',
            f'QuizRankingAttempt -> User [{id_ref}, constraint=false];',
            f'QuizRankingEntry -> User [{id_ref}, constraint=false];',
            "Answer -> RefreshSession [style=invis];",
            "QuizRankingVersion -> RankingUser [style=invis];",
            "QuizShareCode -> RankingUser [style=invis];",
            "DailyStatistics -> legend [style=invis];",
        ])
    bodies.append(legend)

    titles = {
        "all": "Courser — diagram klas",
        "quiz": "Courser — diagram klas (quiz-service)",
        "user": "Courser — diagram klas (user-service)",
    }
    title = titles[part]

    return f'''
digraph ClassDiagram {{
  graph [
    {graph_attrs(
        ranksep="0.7",
        concentrate="true",
        nodesep="0.45",
        splines="spline",
        pad="0.5",
    )},
    label=<<FONT POINT-SIZE="20" COLOR="{C["ink"]}"><B>{title}</B></FONT>>
  ];
  node [fontname="Helvetica", shape=plaintext];
  edge [fontname="Helvetica", fontsize=9, arrowsize=0.9];

  {"".join(bodies)}

  {"".join(edges)}
}}
'''


# ---------------------------------------------------------------------------
# 6. Architektura frontendu (Angular 21, komponenty standalone)
# ---------------------------------------------------------------------------

@functools.cache
def fe_icons() -> dict[str, str]:
    """Ikony warstw frontendu (biały glif na kolorowym zaokrąglonym kwadracie)."""
    import math

    from PIL import Image, ImageDraw, ImageFont

    ICON_DIR.mkdir(parents=True, exist_ok=True)
    S, W = 256, (255, 255, 255, 255)
    font = None
    for candidate, index in (("/System/Library/Fonts/Menlo.ttc", 1),
                             ("/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf", 0)):
        try:
            font = ImageFont.truetype(candidate, 120, index=index)
            break
        except OSError:
            continue
    if font is None:
        font = ImageFont.load_default(size=120)

    def boot(d, a):
        d.polygon([(92, 60), (196, 128), (92, 196)], fill=W)

    def layout(d, a):
        d.rounded_rectangle((44, 56, 212, 200), radius=14, fill=W)
        d.rectangle((44, 90, 212, 98), fill=a)
        d.rectangle((96, 98, 104, 200), fill=a)

    def page(d, a):
        d.polygon([(70, 40), (160, 40), (188, 68), (188, 216), (70, 216)], fill=W)
        d.polygon([(160, 40), (160, 68), (188, 68)], fill=a)
        for y in (104, 134, 164):
            d.line((94, y, 164, y), fill=a, width=10)

    def gear(d, a):
        pts = []
        for i in range(16):
            ang = math.pi * 2 * i / 16
            r = 92 if i % 2 == 0 else 70
            for off in (-0.12, 0.12):
                pts.append((128 + r * math.cos(ang + off), 128 + r * math.sin(ang + off)))
        d.polygon(pts, fill=W)
        d.ellipse((98, 98, 158, 158), fill=a)

    def funnel(d, a):
        d.polygon([(48, 58), (208, 58), (146, 132), (146, 204), (110, 184), (110, 132)], fill=W)

    def drawers(d, a):
        for top in (48, 106, 164):
            d.rounded_rectangle((56, top, 200, top + 46), radius=10, fill=W)
            d.rounded_rectangle((110, top + 18, 146, top + 28), radius=4, fill=a)

    def braces(d, a):
        d.text((128, 132), "{}", fill=W, font=font, anchor="mm")

    def cloud(d, a):
        d.ellipse((48, 108, 128, 188), fill=W)
        d.ellipse((92, 64, 188, 160), fill=W)
        d.ellipse((140, 108, 214, 182), fill=W)
        d.rectangle((88, 140, 176, 188), fill=W)

    spec = {
        "fe_boot": (boot, C["navy"]),
        "fe_layout": (layout, C["slate"]),
        "fe_page": (page, C["red"]),
        "fe_interceptor": (funnel, C["slate"]),
        "fe_storage": (drawers, C["brown"]),
        "fe_util": (braces, C["navy"]),
        "fe_api": (cloud, C["ink"]),
        "fe_gear_blue": (gear, C["blue"]),
        "fe_gear_teal": (gear, C["teal"]),
        "fe_gear_violet": (gear, C["violet"]),
        "fe_gear_amber": (gear, C["amber"]),
        "fe_gear_red": (gear, C["red"]),
    }
    paths: dict[str, str] = {}
    for name, (draw, accent) in spec.items():
        img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        a = _hex(accent) + (255,)
        d.rounded_rectangle((8, 8, S - 8, S - 8), radius=60, fill=a)
        draw(d, a)
        out = ICON_DIR / f"{name}.png"
        img.resize((128, 128), Image.LANCZOS).save(out, dpi=(72, 72))
        paths[name] = str(out)
    return paths


# Chip = to, co komponent / serwis wstrzykuje lub z czego korzysta.
_FE_CHIPS = {
    "auth": ("AuthService", "blue", "blue_bg"),
    "api": ("QuizApiService", "teal", "teal_bg"),
    "score": ("QuizScoreService", "violet", "violet_bg"),
    "guest": ("GuestQuizStorage", "amber", "amber_bg"),
    "theme": ("ThemeService", "red", "red_bg"),
    "zip": ("quiz-zip", "navy", "slate_bg"),
    "img": ("image.util", "navy", "slate_bg"),
    "scoring": ("quiz-scoring", "navy", "slate_bg"),
    "local": ("localStorage", "brown", "brown_bg"),
    "session": ("sessionStorage", "brown", "brown_bg"),
}


def _fe_chips(keys: list[str], per_row: int = 3) -> str:
    if not keys:
        return ""
    cells = []
    for key in keys:
        label, fg, bg = _FE_CHIPS[key]
        cells.append(
            f'<TD><TABLE BORDER="1" COLOR="{C[fg]}" STYLE="rounded" CELLBORDER="0" CELLSPACING="0" '
            f'CELLPADDING="3" BGCOLOR="{C[bg]}"><TR><TD><FONT POINT-SIZE="12" COLOR="{C[fg]}"><B> {label} </B></FONT>'
            f'</TD></TR></TABLE></TD>'
        )
    rows = "".join(
        f'<TR>{"".join(cells[i:i + per_row])}</TR>' for i in range(0, len(cells), per_row)
    )
    return (
        f'<TR><TD ALIGN="LEFT" CELLPADDING="7"><TABLE BORDER="0" CELLBORDER="0" CELLSPACING="3" '
        f'CELLPADDING="0">{rows}</TABLE></TD></TR>'
    )


def fe_card(
    name: str,
    icon: str,
    title: str,
    subtitle: str,
    lines: list[str],
    chips: list[str] | None = None,
    *,
    accent: str,
    tint: str,
    badge: str = "",
    width: int = 230,
) -> str:
    """Karta frontendu: ikona, nazwa, trasa / selektor (mono), opis, chipy zależności."""
    badge_html = (
        f'<TD ALIGN="RIGHT" VALIGN="TOP"><TABLE BORDER="0" CELLBORDER="0" CELLPADDING="3" CELLSPACING="0" '
        f'BGCOLOR="{accent}" STYLE="rounded"><TR><TD><FONT COLOR="white" POINT-SIZE="11"><B> {badge} </B></FONT>'
        f'</TD></TR></TABLE></TD>'
        if badge else "<TD></TD>"
    )
    body = "".join(
        f'<TR><TD ALIGN="LEFT" CELLPADDING="2"><FONT POINT-SIZE="18" COLOR="{C["ink"]}">'
        f'<FONT COLOR="{accent}">●</FONT>  {line}</FONT></TD></TR>'
        for line in lines
    )
    body_html = (
        f'<TR><TD ALIGN="LEFT" CELLPADDING="7"><TABLE BORDER="0" CELLBORDER="0" CELLSPACING="1" '
        f'CELLPADDING="0">{body}</TABLE></TD></TR>'
        if lines else ""
    )
    chips_html = ""
    if chips:
        chips_html = f'<TR><TD HEIGHT="1" BGCOLOR="{C["border"]}" CELLPADDING="0"></TD></TR>' + _fe_chips(chips)
    return f'''{name} [label=<
<TABLE BORDER="1" STYLE="rounded" COLOR="{accent}" CELLBORDER="0" CELLSPACING="0" CELLPADDING="0" {card_bg(name, tint)} WIDTH="{width}">
  <TR><TD CELLPADDING="8" ALIGN="LEFT" WIDTH="{width - 2}">
    <TABLE BORDER="0" CELLBORDER="0" CELLSPACING="0" CELLPADDING="0"><TR>
      <TD WIDTH="24" HEIGHT="24" FIXEDSIZE="TRUE"><IMG SRC="{icon}" SCALE="TRUE"/></TD>
      <TD WIDTH="7"></TD>
      <TD ALIGN="LEFT" BALIGN="LEFT">
        <FONT POINT-SIZE="16" COLOR="{C["ink"]}"><B>{title}</B></FONT><BR/>
        <FONT POINT-SIZE="12" FACE="Menlo" COLOR="{C["muted"]}">{subtitle}</FONT>
      </TD>
      <TD WIDTH="8"></TD>
      {badge_html}
    </TR></TABLE>
  </TD></TR>
  <TR><TD HEIGHT="2" BGCOLOR="{accent}" CELLPADDING="0"></TD></TR>
  {body_html}
  {chips_html}
</TABLE>>];'''


def frontend_architecture() -> str:
    ic = fe_icons()
    page = dict(accent=C["red"], tint=C["red_bg"])
    lay = dict(accent=C["slate"], tint=C["slate_bg"])

    def layer(name: str, title: str, color: str, body: str) -> str:
        return f'''subgraph cluster_{name} {{
    label=<<FONT POINT-SIZE="16" COLOR="{color}"><B>{title}</B></FONT>>;
    labeljust=l; style="rounded,dashed"; color="{color}"; bgcolor="#FFFFFF"; penwidth=1.2; margin=16;
    {body}
  }}'''

    boot = layer("boot", "1 · START APLIKACJI", C["navy"], "".join([
        fe_card("main", ic["fe_boot"], "main.ts", "bootstrapApplication()", [
            "trasy i interceptor",
        ], accent=C["navy"], tint=C["slate_bg"], width=290),
        fe_card("root", ic["fe_layout"], "AppComponent", "&lt;app-root&gt;", [
            "korzeń tras",
        ], ["theme"], **lay),
    ]))

    layouts = layer("layouts", "2 · UKŁADY I NAWIGACJA (layout/)", C["slate"], "".join([
        fe_card("mainlayout", ic["fe_layout"], "MainLayoutComponent", "&lt;app-main-layout&gt;", [
            "pasek, panel, outlet",
        ], **lay),
        fe_card("navbar", ic["fe_layout"], "NavbarComponent", "&lt;app-navbar&gt;", [
            "konto i kolor akcentu",
        ], ["auth"], **lay),
        fe_card("sidebar", ic["fe_layout"], "SidebarComponent", "&lt;app-sidebar&gt;", [
            "lista, kod, ZIP, kopia",
        ], ["auth", "api", "score", "guest", "zip"], width=250, **lay),
        fe_card("authlayout", ic["fe_layout"], "AuthLayoutComponent", "&lt;app-auth-layout&gt;", [
            "sam outlet",
        ], **lay),
    ]))

    pages = layer("pages", "3 · STRONY (features/) — trasy APP_ROUTES", C["red"], "".join([
        fe_card("home", ic["fe_page"], "HomePage", "/", [
            "pulpit aktywności",
        ], ["auth", "score"], **page),
        fe_card("import", ic["fe_page"], "QuizImportPage", "/quizzes/import", [
            "ZIP, kod, szablon",
        ], ["api", "zip"], **page),
        fe_card("create", ic["fe_page"], "QuizCreatePage", "/quizzes/new · /:id/edit", [
            "edytor zestawu",
        ], ["auth", "api", "img", "scoring"], badge="canDeactivate", width=250, **page),
        fe_card("play", ic["fe_page"], "QuizPlayPage", "/quizzes/:id/play", [
            "podejście i wznowienie",
        ], ["auth", "api", "score", "img", "scoring", "session"], badge="canDeactivate", width=250, **page),
        fe_card("details", ic["fe_page"], "QuizDetailsPage", "/quizzes/:id/details", [
            "pytania i top 5",
        ], ["api", "img"], **page),
        fe_card("login", ic["fe_page"], "LoginPage", "/login", ["formularz"], ["auth"], width=170, **page),
        fe_card("register", ic["fe_page"], "RegisterPage", "/register", ["formularz"], ["auth"], width=170, **page),
    ]))

    services = layer("services", "4 · SERWISY (core/services) — singletony providedIn: 'root', stan w sygnałach", C["teal"], "".join([
        fe_card("interceptor", ic["fe_interceptor"], "authInterceptor", "HttpInterceptorFn", [
            "token i odpowiedź 401",
        ], ["auth"], **lay),
        fe_card("authsvc", ic["fe_gear_blue"], "AuthService", "user · isLoggedIn (signal)", [
            "sesja i odświeżenie",
        ], ["guest", "local", "session"], accent=C["blue"], tint=C["blue_bg"], width=260),
        fe_card("apisvc", ic["fe_gear_teal"], "QuizApiService", "/api/quizzes/**", [
            "quizy, import, ranking",
        ], ["auth", "guest"], accent=C["teal"], tint=C["teal_bg"], width=250),
        fe_card("scoresvc", ic["fe_gear_violet"], "QuizScoreService", "scoresVersion (signal)", [
            "statystyki ukończeń",
        ], accent=C["violet"], tint=C["violet_bg"]),
        fe_card("guestsvc", ic["fe_gear_amber"], "GuestQuizStorageService", "klucz: guestQuizzes", [
            "zestawy bez konta",
        ], ["local", "scoring"], accent=C["amber"], tint=C["amber_bg"]),
        fe_card("themesvc", ic["fe_gear_red"], "ThemeService", "effect()", [
            "kolor akcentu",
        ], ["auth"], accent=C["red"], tint=C["red_bg"], width=200),
    ]))

    infra = layer("infra", "5 · NARZĘDZIA I PRZEGLĄDARKA", C["navy"], "".join([
        fe_card("utils", ic["fe_util"], "core/utils", "czyste funkcje", [
            "ZIP, obraz, punkty, limity",
        ], accent=C["navy"], tint=C["slate_bg"], width=280),
        fe_card("storage", ic["fe_storage"], "Pamięć przeglądarki", "Web Storage + cookie", [
            "local, session, cookie",
        ], accent=C["brown"], tint=C["brown_bg"], width=260),
        fe_card("api", ic["fe_api"], "Backend przez nginx", "environment.apiUrl = '/api'", [
            "brama i obrazy",
        ], accent=C["ink"], tint=C["slate_bg"], width=250),
    ]))

    legend = f'''legend [shape=plaintext, label=<
<TABLE BORDER="1" STYLE="rounded" COLOR="{C["border"]}" CELLBORDER="0" CELLSPACING="4" CELLPADDING="2" BGCOLOR="{C["card"]}">
  <TR><TD COLSPAN="2" ALIGN="LEFT"><FONT POINT-SIZE="20" COLOR="{C["muted"]}"><B>LEGENDA</B></FONT></TD></TR>
  <TR><TD WIDTH="72" HEIGHT="16" FIXEDSIZE="TRUE"><IMG SRC="{legend_glyph("association")}" SCALE="TRUE"/></TD>
      <TD ALIGN="LEFT"><FONT POINT-SIZE="18">trasa / osadzenie w szablonie</FONT></TD></TR>
  <TR><TD WIDTH="72" HEIGHT="16" FIXEDSIZE="TRUE"><IMG SRC="{legend_glyph("dependency")}" SCALE="TRUE"/></TD>
      <TD ALIGN="LEFT"><FONT POINT-SIZE="18">żądanie HTTP / zapis w pamięci</FONT></TD></TR>
  <TR><TD COLSPAN="2" ALIGN="LEFT"><FONT POINT-SIZE="16" COLOR="{C["muted"]}">chipy na kartach = wstrzykiwane serwisy (inject),<BR ALIGN="LEFT"/>importowane utils i używana pamięć przeglądarki<BR ALIGN="LEFT"/></FONT></TD></TR>
</TABLE>>];'''

    http = f'style=dashed, color="{C["ink"]}", penwidth=1.4, arrowhead=vee'
    store = f'style=dashed, color="{C["brown"]}", penwidth=1.4, arrowhead=vee'
    route = f'color="{C["slate"]}", penwidth=1.4, arrowhead=vee'

    return f'''
digraph Frontend {{
  graph [
    {graph_attrs(
        ranksep="0.55",
        nodesep="0.3",
        splines="spline",
        pad="0.5",
        compound="true",
        newrank="true",
        remincross="false",
        bgcolor="#FFFFFF",
    )},
    label=<<FONT POINT-SIZE="20" COLOR="{C["ink"]}"><B>Courser — architektura frontendu</B></FONT>>
  ];
  node [fontname="Helvetica", shape=plaintext];
  edge [fontname="Helvetica", fontsize=12, color="{C["line"]}", arrowsize=0.8];

  {boot}
  {layouts}
  {pages}
  {services}
  {infra}
  {legend}

  main -> root [{route}, label=<<FONT POINT-SIZE="12" COLOR="{C["slate"]}"> bootstrap </FONT>>];
  root -> mainlayout [{route}];
  root -> authlayout [{route}];
  {{ rank=same; mainlayout; navbar; sidebar; authlayout }}
  mainlayout -> navbar [{route}, minlen=1];
  navbar -> sidebar [style=invis];

  mainlayout -> home [{route}];
  mainlayout -> import [{route}];
  mainlayout -> create [{route}];
  mainlayout -> play [{route}];
  mainlayout -> details [{route}];
  authlayout -> login [{route}];
  authlayout -> register [{route}];

  play -> apisvc [ltail=cluster_pages, lhead=cluster_services, color="{C["teal"]}", penwidth=2.4, arrowsize=1.1,
                  minlen=2, xlabel=<<FONT POINT-SIZE="13" COLOR="{C["teal"]}"><B>inject()</B></FONT>>];

  authsvc -> interceptor [{http}];
  apisvc -> interceptor [{http}];
  scoresvc -> interceptor [{http}];
  interceptor -> api [{http}, label=<<FONT POINT-SIZE="12"> HttpClient </FONT>>];
  authsvc -> api [{http}, label=<<FONT POINT-SIZE="12"> /users/refresh </FONT>>];
  authsvc -> storage [{store}];
  guestsvc -> storage [{store}];
  {{ rank=same; home; import; create; play; details; login; register }}
  home -> import -> create -> play -> details -> login -> register [style=invis];
  {{ rank=same; authsvc; apisvc; scoresvc; guestsvc; themesvc }}
  {{ rank=same; api; utils; storage; legend }}
  authsvc -> apisvc -> scoresvc -> guestsvc -> themesvc [style=invis];
  api -> utils -> storage -> legend [style=invis];
  home -> authsvc [style=invis];
  register -> themesvc [style=invis];
}}
'''


def pad_to_aspect(path: Path, ratio: float) -> None:
    """Dopełnia obraz tłem do zadanych proporcji (bez skalowania treści)."""
    from PIL import Image

    img = Image.open(path)
    w, h = img.size
    new_w, new_h = (w, round(w / ratio)) if w / h > ratio else (round(h * ratio), h)
    if (new_w, new_h) == (w, h):
        return
    canvas = Image.new(img.mode, (new_w, new_h), _hex(C["bg"]) + ((255,) if img.mode == "RGBA" else ()))
    canvas.paste(img, ((new_w - w) // 2, (new_h - h) // 2))
    canvas.save(path, dpi=img.info.get("dpi", (180, 180)))


# Wyjście o stałych proporcjach (np. slajd prezentacji).
ASPECT = {
    "02_database_schema_16x9": 16 / 9,
}

# name -> (factory, graphviz engine)
# 02 / 05 mają warianty podzielone (czytelność w pracy dyplomowej).
GENERATORS = {
    "01_system_architecture": (system_architecture, "dot"),
    "02_database_schema": (database_schema, "dot"),
    "02a_database_schema_content": (lambda: database_schema(part="content"), "dot"),
    "02b_database_schema_ranking": (lambda: database_schema(part="ranking"), "dot"),
    "02_database_schema_16x9": (lambda: database_schema(landscape=True), "dot"),
    "03_quiz_ranking_lifecycle": (lifecycle, "dot"),
    "04_user_usecases": (usecases, "neato"),
    "05_class_diagram": (class_diagram, "dot"),
    "05a_class_diagram_quiz": (lambda: class_diagram(part="quiz"), "dot"),
    "05b_class_diagram_user": (lambda: class_diagram(part="user"), "dot"),
    "06_frontend_architecture": (frontend_architecture, "dot"),
}


def main() -> None:
    parser = argparse.ArgumentParser(description="Generuje PNG diagramów Courser (final-imaging)")
    parser.add_argument(
        "--out",
        type=Path,
        default=Path(__file__).resolve().parent / "out",
        help="Katalog wyjściowy PNG",
    )
    parser.add_argument(
        "--suffix",
        default="",
        help="Przyrostek nazwy pliku (np. _backup → 01_system_architecture_backup.png)",
    )
    parser.add_argument(
        "--keep-dot",
        action="store_true",
        help="Zapisz też źródła .dot obok PNG",
    )
    args = parser.parse_args()
    suffix = args.suffix or ""

    dot_bin = require_dot()
    print(f"Renderowanie {len(GENERATORS)} diagramów → {args.out} (suffix={suffix!r})")

    for name, (factory, engine) in GENERATORS.items():
        out_name = f"{name}{suffix}"
        source = factory()
        png_path = args.out / f"{out_name}.png"
        if source.lstrip().startswith("@startuml"):
            if args.keep_dot:
                puml_path = args.out / f"{out_name}.puml"
                puml_path.parent.mkdir(parents=True, exist_ok=True)
                puml_path.write_text(source, encoding="utf-8")
            render_plantuml(source, png_path)
            if name == "02_database_schema":
                pad_square_white(png_path)
            continue
        source = resolve_card_splits(dot_bin, source, engine)
        if args.keep_dot:
            dot_path = args.out / f"{out_name}.dot"
            dot_path.parent.mkdir(parents=True, exist_ok=True)
            dot_path.write_text(source, encoding="utf-8")
        png_path = args.out / f"{out_name}.png"
        render(dot_bin, source, png_path, engine=engine)
        if out_name in ASPECT or name in ASPECT:
            pad_to_aspect(png_path, ASPECT.get(out_name) or ASPECT[name])

    print("Gotowe.")


if __name__ == "__main__":
    main()
