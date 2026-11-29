"""
Avisa por WhatsApp (CallMeBot) cuando River publica una nota nueva de
"Venta de entradas" en riverplate.com/noticias/entradas.

Uso:
  python monitor.py          # modo normal (lo corre el cron)
  python monitor.py --test   # manda la nota más reciente, sin guardar estado

Variables de entorno: WA_PHONE (ej: +5491112345678) y WA_APIKEY (la de CallMeBot).
"""
import json
import os
import re
import sys
from pathlib import Path

import requests
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

LISTADO = "https://www.riverplate.com/noticias/entradas"
SEEN = Path("seen.json")
PATRON = re.compile(r"/noticias/entradas/.*venta-de-entradas", re.I)
CLAVES = ("SOCIOS CON", "SOCIOS SIN", "SOCIOS COMUNITARIOS", "NO SOCIOS")
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}


def links_del_listado():
    """El listado se arma con JavaScript, por eso uso un navegador headless."""
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(user_agent=UA["User-Agent"])
        page.goto(LISTADO, wait_until="networkidle", timeout=60_000)
        hrefs = page.eval_on_selector_all("a[href]", "els => els.map(e => e.href)")
        browser.close()

    links = []
    for h in hrefs:
        h = h.split("#")[0].split("?")[0]
        if PATRON.search(h) and h not in links:
            links.append(h)
    return links


def armar_mensaje(url):
    """Las notas individuales vienen con el HTML ya armado, alcanza con requests."""
    html = requests.get(url, headers=UA, timeout=30).text
    soup = BeautifulSoup(html, "html.parser")

    h1 = soup.find("h1")
    titulo = h1.get_text(" ", strip=True) if h1 else "Venta de entradas"

    meta = soup.find("meta", attrs={"name": "description"}) or soup.find(
        "meta", attrs={"property": "og:description"}
    )
    desc = meta["content"].strip() if meta and meta.get("content") else ""

    bloques = []
    for p in soup.find_all("p"):
        t = p.get_text(" ", strip=True)
        if t.upper().startswith(CLAVES):
            bloques.append("• " + t[:220])

    partes = [f"🏟 {titulo}"]
    if desc:
        partes.append(desc)
    if bloques:
        partes.append("\n".join(bloques))
    partes.append(url)
    return "\n\n".join(partes)


def enviar(msg):
    r = requests.get(
        "https://api.callmebot.com/whatsapp.php",
        params={
            "phone": os.environ["WA_PHONE"],
            "apikey": os.environ["WA_APIKEY"],
            "text": msg,
        },
        timeout=30,
    )
    r.raise_for_status()


def main():
    test = "--test" in sys.argv
    links = links_del_listado()

    if not links:
        # Salir con error hace que GitHub Actions te mande un mail: así te enterás
        # si River cambió la web y el script dejó de encontrar notas.
        print("No encontré ninguna nota de entradas en el listado.")
        sys.exit(1)

    if test:
        enviar(armar_mensaje(links[0]))
        print("Mensaje de prueba enviado:", links[0])
        return

    primera_vez = not SEEN.exists()
    vistos = set(json.loads(SEEN.read_text())) if not primera_vez else set()

    if primera_vez:
        # No spamear con todas las notas viejas: se registran en silencio.
        SEEN.write_text(json.dumps(sorted(links), indent=2))
        print(f"Primera corrida: {len(links)} notas registradas sin avisar.")
        return

    nuevos = [l for l in links if l not in vistos]
    for url in nuevos:
        enviar(armar_mensaje(url))
        vistos.add(url)
        print("Avisado:", url)

    if nuevos:
        SEEN.write_text(json.dumps(sorted(vistos), indent=2))
    else:
        print("Sin novedades.")


if __name__ == "__main__":
    main()
