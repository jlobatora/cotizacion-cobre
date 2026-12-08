#!/usr/bin/env python3
"""Genera la página incrustable del precio del cobre.

Lee la última fila de data/historico.csv y escribe, en el directorio de salida
(por defecto site/):

  index.html       HTML autónomo, sin dependencias, listo para un iframe
  cotizacion.json  última cotización

Si el CSV no tiene filas, no toca los ficheros (así no se borra la semilla).
Con --sample escribe los valores de muestra y no lee el CSV.

Solo biblioteca estándar.
"""
import argparse
import csv
import datetime
import html
import json
import os
import sys
from decimal import Decimal, ROUND_HALF_UP

ROOT = os.path.dirname(os.path.abspath(__file__))
DEFAULT_CSV = os.path.join(ROOT, "data", "historico.csv")
DEFAULT_OUT = os.path.join(ROOT, "site")

COLUMNS = ["fecha_iso", "fecha_sap", "cu_usd", "eur_usd", "cu_eur"]

# Semilla visual. No forma parte del histórico: solo pinta la página
# hasta que llegue la primera cotización real.
SAMPLE = {
    "fecha_iso": "2026-12-07",
    "fecha_sap": "20261207",
    "cu_usd": "12075.50",
    "eur_usd": "1.0551",
    "cu_eur": "11444.68",
}

MESES = [
    "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
]

TEMPLATE = """<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Precio del cobre - __FECHA__</title>
<style>
  html, body {
    margin: 0;
    padding: 0;
    width: 100%;
    height: 100%;
    overflow: hidden;
    background: #0b1d22;
    background: linear-gradient(180deg, #10262b 0%, #0b1d22 100%);
  }
  body {
    display: flex;
    align-items: center;
    justify-content: center;
    font-family: "Segoe UI", Arial, Helvetica, sans-serif;
    font-weight: 700;
    color: #d0d4d5;
    -webkit-font-smoothing: antialiased;
  }
  .wrap {
    display: flex;
    flex-direction: column;
    align-items: center;
    text-align: center;
    max-width: 96%;
  }
  .fecha {
    font-size: clamp(10px, min(4.05vw, 5.45vh), 40px);
    line-height: 1.2;
    margin-bottom: min(3.2vw, 4.3vh);
    white-space: nowrap;
  }
  .prices {
    display: inline-flex;
    flex-direction: column;
    align-items: stretch;
    width: max-content;
  }
  .price {
    font-size: clamp(24px, min(12.1vw, 16.3vh), 120px);
    line-height: 1.1;
    white-space: nowrap;
    text-align: center;
    font-variant-numeric: tabular-nums;
  }
  .rule {
    height: 2px;
    background: #1fa58a;
    margin: min(2.6vw, 3.5vh) 0;
  }
</style>
</head>
<body>
  <div class="wrap" data-fecha-iso="__FECHA_ISO__">
    <div class="fecha">__FECHA__</div>
    <div class="prices">
      <div class="price eur">__EUR__&euro;</div>
      <div class="rule"></div>
      <div class="price usd">__USD__$</div>
    </div>
  </div>
</body>
</html>
"""


def fecha_texto(fecha_iso: str) -> str:
    d = datetime.date.fromisoformat(fecha_iso)
    return f"{d.day} de {MESES[d.month - 1]}, {d.year}"


def fmt_price(value) -> str:
    """Precio con 2 decimales, sin separador de miles."""
    quantized = Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return format(quantized, "f")


def render_html(row: dict) -> str:
    texto = fecha_texto(row["fecha_iso"])
    return (
        TEMPLATE
        .replace("__FECHA__", html.escape(texto))
        .replace("__FECHA_ISO__", html.escape(row["fecha_iso"]))
        .replace("__EUR__", fmt_price(row["cu_eur"]))
        .replace("__USD__", fmt_price(row["cu_usd"]))
    )


def render_json(row: dict) -> str:
    texto = fecha_texto(row["fecha_iso"])
    fecha_sap = row.get("fecha_sap") or row["fecha_iso"].replace("-", "")
    payload = {
        "fecha_iso": row["fecha_iso"],
        "fecha_sap": fecha_sap,
        "fecha_texto": texto,
        "cu_usd": Decimal(str(row["cu_usd"])),
        "eur_usd": Decimal(str(row["eur_usd"])),
        "cu_eur": Decimal(fmt_price(row["cu_eur"])),
    }
    lines = ["{"]
    items = list(payload.items())
    for index, (key, value) in enumerate(items):
        comma = "," if index < len(items) - 1 else ""
        rendered = format(value, "f") if isinstance(value, Decimal) else json.dumps(value, ensure_ascii=False)
        lines.append(f'  "{key}": {rendered}{comma}')
    lines.append("}")
    lines.append("")
    return "\n".join(lines)


def atomic_write(path: str, content: str) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(content)
    os.replace(tmp, path)


def read_rows(csv_path: str) -> list[dict]:
    if not os.path.exists(csv_path) or os.path.getsize(csv_path) == 0:
        return []
    with open(csv_path, newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            return []
        missing = [name for name in COLUMNS if name not in reader.fieldnames]
        if missing:
            raise RuntimeError(f"{csv_path}: faltan columnas {', '.join(missing)}")
        rows = []
        for raw in reader:
            fecha = (raw.get("fecha_iso") or "").strip()
            if not fecha:
                continue
            rows.append({name: (raw.get(name) or "").strip() for name in COLUMNS})
    return rows


def latest_row(csv_path: str) -> dict | None:
    rows = read_rows(csv_path)
    if not rows:
        return None
    return max(rows, key=lambda row: row["fecha_iso"])


def write_site(row: dict, out_dir: str) -> None:
    os.makedirs(out_dir, exist_ok=True)
    atomic_write(os.path.join(out_dir, "index.html"), render_html(row))
    atomic_write(os.path.join(out_dir, "cotizacion.json"), render_json(row))


def publish_latest(csv_path: str, out_dir: str) -> bool:
    """Escribe el widget con la última fila. Si no hay filas, no toca nada."""
    row = latest_row(csv_path)
    if row is None:
        return False
    write_site(row, out_dir)
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sample", action="store_true", help="escribe los valores de muestra (no usa el CSV)")
    parser.add_argument("--csv", default=DEFAULT_CSV, help="ruta de data/historico.csv")
    parser.add_argument("--out", default=DEFAULT_OUT, help="directorio de salida (index.html y cotizacion.json)")
    args = parser.parse_args()

    if args.sample:
        row = dict(SAMPLE)
        origin = "muestra"
    else:
        try:
            row = latest_row(args.csv)
        except RuntimeError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2
        if row is None:
            print("Sin cotizaciones en el histórico; no se modifica la página.")
            return 0
        origin = row["fecha_iso"]

    write_site(row, args.out)
    print(
        f"Página generada en {args.out} "
        f"({fecha_texto(row['fecha_iso'])}, {fmt_price(row['cu_eur'])} EUR, "
        f"{fmt_price(row['cu_usd'])} USD) [{origin}]"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
