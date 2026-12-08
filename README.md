# Cotización del cobre (LME)

Página estática para incrustar en un iframe con el precio oficial del cobre LME, en euros y en dólares. GitHub Actions entra en [CELL-DATA](https://www.cell-data.it/ws/ppm.php?m=CU&l=uk) los días laborables, guarda el histórico en el repositorio y publica la página en GitHub Pages.

La URL del iframe es:

https://jlobatora.github.io/cotizacion-cobre/

Hasta la primera cotización real, la página muestra una muestra del 7 de diciembre de 2026 (11444.68 € y 12075.50 $). Esa muestra no está en el histórico.

## Qué hace

1. Inicia sesión en CELL-DATA y lee el cobre oficial en USD (`OFFICIAL_RING_1_C3`), la fecha (`OFFICIAL_RING_1_LAST_UPD`, dd/mm/yyyy) y el fixing EUR/USD.
2. Calcula `cu_eur = cu_usd / EUR_USD` con 2 decimales. No se suma ningún ajuste.
3. Si EUR/USD es `0` o `-`, todavía no hay fixing oficial: no modifica el histórico ni la página, lo anota en el log y el workflow termina bien.
4. Añade una fila por fecha en `data/historico.csv`. Si esa fecha ya existe, no la duplica ni la pisa.
5. Regenera `site/index.html` y `site/cotizacion.json` con la última fila.
6. Publica el contenido de `site/` en GitHub Pages. `index.html` queda en la raíz del sitio. No se envía `X-Frame-Options` ni ninguna otra cabecera que impida incrustar la página.

El JSON de la última cotización queda en:

https://jlobatora.github.io/cotizacion-cobre/cotizacion.json

## Horario

El workflow se lanza solo, de lunes a viernes:

| Cron (UTC) | Madrid en invierno (CET) | Para qué |
| --- | --- | --- |
| 16:30 | 17:30 | Lectura del día |
| 17:30 | 18:30 | Reintento, por si a las 17:30 el fixing todavía no estaba |

También se puede lanzar a mano. GitHub a veces retrasa el cron unos minutos; las horas de arriba son las programadas, en UTC (no cambian con el horario de verano).

## Configuración (una sola vez)

Las credenciales no van en el repositorio. Solo existen como secretos de Actions.

### 1. Secretos

En el repositorio: **Settings → Secrets and variables → Actions → New repository secret**.

Crear estos dos:

| Nombre | Valor |
| --- | --- |
| `CELLDATA_USER` | Usuario de CELL-DATA |
| `CELLDATA_PASS` | Contraseña de CELL-DATA |

### 2. GitHub Pages

**Settings → Pages → Build and deployment → Source: GitHub Actions**.

Sin este paso el workflow no puede publicar. El origen tiene que ser **GitHub Actions**, no una rama.

### 3. Ejecución manual

**Actions → Cotización del cobre → Run workflow → Run workflow**.

Hace falta haber guardado los dos secretos. Si ese día el fixing EUR/USD todavía no existe, el workflow termina bien, no toca el histórico y publica la página que ya hubiera (la muestra, o la última cotización real).

La primera publicación puede tardar un minuto en responder en la URL de arriba.

## Iframe

```html
<iframe
  src="https://jlobatora.github.io/cotizacion-cobre/"
  title="Cotización del cobre LME"
  width="640"
  height="280"
  style="border:0;max-width:100%;overflow:hidden"
  scrolling="no"
></iframe>
```

El tamaño del iframe manda: la página se adapta al ancho y al alto, no tiene dependencias externas y no muestra barras de scroll.

## Histórico

`data/historico.csv`, una fila por fecha de cotización:

| Columna | Significado |
| --- | --- |
| `fecha_iso` | Fecha `yyyy-mm-dd` |
| `fecha_sap` | Fecha `yyyymmdd` |
| `cu_usd` | Cobre oficial, USD |
| `eur_usd` | Fixing oficial EUR/USD |
| `cu_eur` | `cu_usd / eur_usd`, 2 decimales |

## En local

```bash
pip install -r requirements.txt
python build_widget.py --sample   # regenera la página de muestra en site/
python scrape_cu.py --dry-run     # comprueba la fórmula y el histórico, sin red
```

La lectura real (escribe `data/historico.csv` y `site/` si hay fixing):

```bash
CELLDATA_USER=... CELLDATA_PASS=... python scrape_cu.py
```
