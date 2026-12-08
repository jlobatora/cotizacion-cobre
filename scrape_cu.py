#!/usr/bin/env python3
"""Descarga la cotización oficial del cobre LME en CELL-DATA y actualiza el histórico.

Entra en https://www.cell-data.it/ws/ppm.php?m=CU&l=uk con una sesión de requests
(login multipart: username, password, goback=1, lang=it, login=Submit) y lee los
mismos datos que la página pinta por AJAX:

  OFFICIAL_RING_1_C3        precio oficial del cobre en USD
  OFFICIAL_RING_1_LAST_UPD  fecha de la cotización (dd/mm/yyyy)
  EUR_USD                   fixing oficial EUR/USD (FOREX OFFICIALS)

Regla de negocio:
  cu_eur = cu_usd / EUR_USD, redondeado a 2 decimales (half up).
  No se suma ningún ajuste (en particular, no se suma 358).

Si EUR_USD es 0 o «-», todavía no hay fixing oficial: no se toca el histórico
ni la página, y el proceso termina con código 0.

Credenciales: variables de entorno CELLDATA_USER y CELLDATA_PASS.
No tienen valor por defecto y no se imprimen.

Uso:
  python scrape_cu.py --dry-run
  CELLDATA_USER=... CELLDATA_PASS=... python scrape_cu.py

Códigos: 0 correcto (también si aún no hay fixing), 2 error de login o de datos.
"""
import argparse
import csv
import os
import sys
import tempfile
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

import build_widget

ROOT = os.path.dirname(os.path.abspath(__file__))
DEFAULT_CSV = os.path.join(ROOT, "data", "historico.csv")
DEFAULT_OUT = os.path.join(ROOT, "site")

BASE = "https://www.cell-data.it/ws/"
PAGE = BASE + "ppm.php?m=CU&l=uk"

COLUMNS = build_widget.COLUMNS
SAMPLE_USD = Decimal("12075.50")
SAMPLE_FX = Decimal("1.0551")
SAMPLE_DATE = "07/12/2026"


def login(user: str, password: str):
    import requests

    session = requests.Session()
    session.headers["User-Agent"] = "Mozilla/5.0"
    session.get(PAGE, timeout=30)
    response = session.post(
        PAGE,
        files={
            "username": (None, user),
            "password": (None, password),
            "goback": (None, "1"),
            "lang": (None, "it"),
            "login": (None, "Submit"),
        },
        timeout=30,
    )
    response.raise_for_status()
    if "loginCheck" in response.text or "login_input_password" in response.text:
        raise RuntimeError("Login fallido: el formulario de acceso sigue en la página.")
    return session


def ajax(session, endpoint: str, data: dict | None = None) -> dict:
    response = session.post(
        BASE + endpoint,
        data=data or {},
        headers={"X-Requested-With": "XMLHttpRequest", "Referer": PAGE},
        timeout=30,
    )
    response.raise_for_status()
    body = response.json()
    if str(body.get("rc")) != "0" or not body.get("dati"):
        raise RuntimeError(f"{endpoint}: sin datos (rc={body.get('rc')})")
    return body["dati"][0]


def fetch_values(session) -> dict:
    fix = ajax(session, "ppm_FIXING_VALUTE_AJAX.php")
    eur_usd_raw = str(fix.get("EUR_USD", "0")).strip()
    try:
        missing = Decimal(eur_usd_raw) == 0
    except InvalidOperation:
        missing = True
    eur_usd_text = "-" if missing else eur_usd_raw

    ring = ajax(
        session,
        "ppm_OFFICIAL_RING_1_AJAX.php",
        {
            "metallo": "CU",
            "EUR_USD": eur_usd_raw,
            "BCE": str(fix.get("BCE", "0")),
            "FX": str(fix.get("FX", "0")),
        },
    )
    return {
        "OFFICIAL_RING_1_C3": str(ring.get("C3", "")).strip(),
        "OFFICIAL_RING_1_LAST_UPD": str(ring.get("LAST_UPD", "")).strip(),
        "EUR_USD": eur_usd_text,
    }


def parse_price(raw: str) -> Decimal:
    text = str(raw).strip().replace(" ", "").replace("\u00a0", "")
    if text in {"", "-"}:
        raise InvalidOperation("precio vacío")
    if "," in text and "." in text:
        text = text.replace(",", "")
    elif "," in text:
        text = text.replace(",", ".")
    return Decimal(text)


def quote_from_values(vals: dict) -> dict | None:
    """Devuelve la fila del CSV, o None si todavía no hay fixing EUR/USD.

    cu_eur es exactamente cu_usd / EUR_USD a 2 decimales. Sin sumar 358 ni
    ningún otro ajuste. Un EUR/USD que no sea número es un error, no un
    «todavía no hay fixing»: solo 0 y «-» (o vacío) salen por la vía silenciosa.
    """
    raw_fx = str(vals.get("EUR_USD", "")).strip()
    if raw_fx in {"", "-"}:
        return None

    cu_usd = parse_price(vals["OFFICIAL_RING_1_C3"]).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    fx = parse_price(raw_fx)
    if fx == 0:
        return None
    fecha_txt = str(vals["OFFICIAL_RING_1_LAST_UPD"]).strip().split()[0]
    fecha = datetime.strptime(fecha_txt, "%d/%m/%Y")
    cu_eur = (cu_usd / fx).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return {
        "fecha_iso": fecha.date().isoformat(),
        "fecha_sap": fecha.strftime("%Y%m%d"),
        "cu_usd": format(cu_usd, "f"),
        "eur_usd": format(fx, "f"),
        "cu_eur": format(cu_eur, "f"),
    }


def read_rows(csv_path: str) -> list[dict]:
    return build_widget.read_rows(csv_path)


def write_rows(csv_path: str, rows: list[dict]) -> None:
    os.makedirs(os.path.dirname(csv_path) or ".", exist_ok=True)
    tmp = csv_path + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({name: row[name] for name in COLUMNS})
    os.replace(tmp, csv_path)


def append_quote(csv_path: str, row: dict) -> bool:
    """Añade la fila si esa fecha no existe. No duplica ni pisa una fecha ya guardada."""
    rows = read_rows(csv_path) if os.path.exists(csv_path) else []
    if any(existing["fecha_iso"] == row["fecha_iso"] for existing in rows):
        return False
    rows.append({name: row[name] for name in COLUMNS})
    rows.sort(key=lambda item: item["fecha_iso"])
    write_rows(csv_path, rows)
    return True


def apply_quote(csv_path: str, out_dir: str, vals: dict) -> str:
    """Actualiza histórico y página.

    Devuelve 'no-rate' (sin escribir), 'published' o 'duplicate'.
    """
    row = quote_from_values(vals)
    if row is None:
        return "no-rate"
    added = append_quote(csv_path, row)
    if not build_widget.publish_latest(csv_path, out_dir):
        raise RuntimeError("No se pudo generar la página a partir del histórico.")
    return "published" if added else "duplicate"


def run_live(csv_path: str, out_dir: str) -> int:
    user = os.environ.get("CELLDATA_USER")
    password = os.environ.get("CELLDATA_PASS")
    if not user or not password:
        print("Faltan las variables CELLDATA_USER y CELLDATA_PASS.", file=sys.stderr)
        return 2

    try:
        session = login(user, password)
        vals = fetch_values(session)
        status = apply_quote(csv_path, out_dir, vals)
    except Exception as exc:  # noqa: BLE001 — cualquier fallo de red o de formato es un error de job
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    if status == "no-rate":
        print("No hay fixing oficial EUR/USD (0 o '-'). No se modifica el histórico ni la página.")
        return 0
    if status == "duplicate":
        print("Esa fecha ya está en el histórico; no se duplica.")
        return 0

    latest = build_widget.latest_row(csv_path)
    print(
        f"Nueva cotización {latest['fecha_iso']}: "
        f"{latest['cu_eur']} EUR, {latest['cu_usd']} USD (EUR/USD {latest['eur_usd']})."
    )
    return 0


def _assert(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def run_dry() -> int:
    """Comprueba la fórmula, la semilla y el histórico sin red ni credenciales."""
    print("Dry-run: sin red, sin credenciales y sin modificar el repositorio.")

    sample_vals = {
        "OFFICIAL_RING_1_C3": format(SAMPLE_USD, "f"),
        "OFFICIAL_RING_1_LAST_UPD": SAMPLE_DATE,
        "EUR_USD": format(SAMPLE_FX, "f"),
    }
    row = quote_from_values(sample_vals)
    expected = (SAMPLE_USD / SAMPLE_FX).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    _assert(row is not None, "la muestra debería producir cotización")
    _assert(Decimal(row["cu_eur"]) == expected, f"cu_eur {row['cu_eur']} != {expected}")
    _assert(Decimal(row["cu_eur"]) != expected + Decimal("358"), "no debe sumarse 358")
    _assert(row["fecha_iso"] == "2026-12-07", row["fecha_iso"])
    _assert(row["fecha_sap"] == "20261207", row["fecha_sap"])
    _assert(row["cu_usd"] == "12075.50", row["cu_usd"])
    print(f"Fórmula: 12075.50 / 1.0551 = {row['cu_eur']} (2 decimales, sin sumar 358).")

    for raw in ("-", "0", "0.0", "0.00", ""):
        _assert(
            quote_from_values({**sample_vals, "EUR_USD": raw}) is None,
            f"EUR_USD {raw!r} debería impedir publicar",
        )
    try:
        quote_from_values({**sample_vals, "EUR_USD": "abc"})
    except InvalidOperation:
        pass
    else:
        raise AssertionError("un EUR/USD ilegible tiene que fallar, no publicarse")

    with tempfile.TemporaryDirectory() as tmp:
        csv_path = os.path.join(tmp, "historico.csv")
        out_dir = os.path.join(tmp, "site")
        write_rows(csv_path, [])
        before = open(csv_path, encoding="utf-8").read()

        untouched = os.path.join(out_dir, "index.html")
        os.makedirs(out_dir, exist_ok=True)
        with open(untouched, "w", encoding="utf-8") as handle:
            handle.write("semilla-intacta")
        marker = open(untouched, encoding="utf-8").read()

        status = apply_quote(csv_path, out_dir, {**sample_vals, "EUR_USD": "-"})
        _assert(status == "no-rate", status)
        _assert(open(csv_path, encoding="utf-8").read() == before, "el CSV cambió sin fixing")
        _assert(open(untouched, encoding="utf-8").read() == marker, "la página cambió sin fixing")
        status = apply_quote(csv_path, out_dir, {**sample_vals, "EUR_USD": "0"})
        _assert(status == "no-rate", status)
        _assert(open(untouched, encoding="utf-8").read() == marker, "la página cambió con EUR/USD 0")
        print("EUR/USD 0 o '-': no escribe nada.")

        first = apply_quote(csv_path, out_dir, sample_vals)
        second = apply_quote(csv_path, out_dir, sample_vals)
        _assert(first == "published", first)
        _assert(second == "duplicate", second)
        rows = read_rows(csv_path)
        _assert(len(rows) == 1, f"se esperaba 1 fila y hay {len(rows)}")
        _assert(rows[0]["fecha_iso"] == "2026-12-07", rows[0]["fecha_iso"])
        _assert(list(rows[0]) == COLUMNS or set(rows[0]) == set(COLUMNS), "columnas")

        older = dict(sample_vals)
        older["OFFICIAL_RING_1_LAST_UPD"] = "06/12/2026"
        older["OFFICIAL_RING_1_C3"] = "12000.00"
        _assert(apply_quote(csv_path, out_dir, older) == "published", "fila anterior")
        stored = read_rows(csv_path)
        _assert([item["fecha_iso"] for item in stored] == ["2026-12-06", "2026-12-07"], "orden")
        html_path = os.path.join(out_dir, "index.html")
        page = open(html_path, encoding="utf-8").read()
        _assert("7 de diciembre, 2026" in page, "la página debe mostrar la última fecha")
        _assert(f"{row['cu_eur']}&euro;" in page, "la página debe mostrar el EUR calculado")
        _assert("12075.50$" in page, "la página debe mostrar el USD")
        _assert("12000.00$" not in page, "la página no debe mostrar una fecha anterior")
        _assert("X-Frame-Options" not in page, "la página no debe bloquear el iframe")
        again = build_widget.render_html(build_widget.latest_row(csv_path))
        _assert(again == page, "el HTML no es determinista")
        print("Histórico: una fila por fecha, sin duplicados; el widget muestra la última.")

        sample_dir = os.path.join(tmp, "sample-site")
        build_widget.write_site(dict(build_widget.SAMPLE), sample_dir)
        sample_html = open(os.path.join(sample_dir, "index.html"), encoding="utf-8").read()
        sample_json = open(os.path.join(sample_dir, "cotizacion.json"), encoding="utf-8").read()
        _assert("7 de diciembre, 2026" in sample_html, sample_html)
        _assert("11444.68&euro;" in sample_html, sample_html)
        _assert("12075.50$" in sample_html, sample_html)
        _assert("overflow: hidden" in sample_html, "sin barras de scroll")
        _assert('"cu_eur": 11444.68' in sample_json, sample_json)
        _assert('"cu_usd": 12075.50' in sample_json, sample_json)
        _assert('"eur_usd": 1.0551' in sample_json, sample_json)
        _assert("11444.68" not in open(csv_path, encoding="utf-8").read(), "la semilla visual no va al CSV")
        print("Semilla visual: 7 de diciembre, 2026, 11444.68 EUR, 12075.50 USD, eur_usd 1.0551.")

    print("Dry-run correcto.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="prueba la fórmula y el histórico con la muestra, sin red")
    parser.add_argument("--csv", default=DEFAULT_CSV, help="ruta de data/historico.csv")
    parser.add_argument("--out", default=DEFAULT_OUT, help="directorio del sitio (index.html y cotizacion.json)")
    args = parser.parse_args()

    if args.dry_run:
        try:
            return run_dry()
        except (AssertionError, Exception) as exc:  # noqa: BLE001
            print(f"ERROR dry-run: {exc}", file=sys.stderr)
            return 1
    return run_live(args.csv, args.out)


if __name__ == "__main__":
    sys.exit(main())
