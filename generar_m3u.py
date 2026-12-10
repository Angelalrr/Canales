import requests
import re
import unicodedata
import sys

M3U_URL = "http://starlatino.tv:8880/get.php?username=xXNVYuU7FDbp&password=MZPyhbs4k2Xy&type=m3u_plus&output=ts"
HEADERS = {"User-Agent": "Mozilla/5.0"}

LIGAS = [
    ("soccer", "esp.1", "LaLiga"), ("soccer", "eng.1", "Premier League"),
    ("soccer", "ita.1", "Serie A"), ("soccer", "ger.1", "Bundesliga"),
    ("soccer", "fra.1", "Ligue 1"), ("soccer", "mex.1", "Liga MX"),
    ("soccer", "usa.1", "MLS"), ("soccer", "uefa.champions", "Champions League"),
    ("basketball", "nba", "NBA"), ("baseball", "mlb", "MLB"),
]
BASE = "https://site.api.espn.com/apis/site/v2/sports/{sport}/{league}/scoreboard"

def normalizar(texto):
    if not texto: return ""
    texto = texto.lower()
    for a, b in [("0", "o"), ("3", "e"), ("$", "s"), ("Ø", "o"), ("ø", "o"),
                 ("Š", "s"), ("š", "s"), ("Ð", "d"), ("þ", "th"), ("×", "x")]:
        texto = texto.replace(a, b)
    texto = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode("utf-8")
    return re.sub(r"[^a-z0-9]", "", texto)

def main():
    print("Descargando lista Starlatino...")
    try:
        r = requests.get(M3U_URL, headers=HEADERS, timeout=60)
        r.raise_for_status()
    except Exception as e:
        print(f"Error descargando lista: {e}")
        sys.exit(1)

    canales = []
    current_extinf = None
    for line in r.text.splitlines():
        line = line.strip()
        if not line: continue
        if line.startswith("#EXTINF"): current_extinf = line
        elif line.startswith("http") and current_extinf:
            nombre = current_extinf.split(",")[-1].strip() if "," in current_extinf else "Desconocido"
            canales.append({"name": nombre, "url": line, "norm_name": normalizar(nombre)})
            current_extinf = None

    print(f"Canales cargados: {len(canales)}")

    live_m3u = ["#EXTM3U"]
    proximos_m3u = ["#EXTM3U"]
    total_live = 0
    total_proximos = 0

    print("Consultando ESPN...")
    for sport, league, nombre_liga in LIGAS:
        try:
            req = requests.get(BASE.format(sport=sport, league=league), headers=HEADERS, timeout=10)
            if req.status_code != 200: continue
            eventos = req.json().get("events", [])
            
            for ev in eventos:
                estado = ev.get("status", {}).get("type", {}).get("state")
                if estado not in ["in", "pre"]: continue

                if estado == "in":
                    reloj = ev.get("status", {}).get("displayClock", "")
                    periodo = ev.get("status", {}).get("period", "")
                    marcador = ""
                    try:
                        competidores = ev["competitions"][0]["competitors"]
                        sh = next((c["score"] for c in competidores if c.get("homeAway") == "home"), "")
                        sa = next((c["score"] for c in competidores if c.get("homeAway") == "away"), "")
                        if sh and sa: marcador = f" [{sh} - {sa}]"
                    except Exception: pass
                    disp_time = f"{reloj} {periodo}".strip()
                    titulo = ev.get("name", "Partido") + marcador + (f" {disp_time}" if disp_time else "")
                else:
                    hora = ev.get("status", {}).get("type", {}).get("detail", "Hora TBD")
                    titulo = ev.get("name", "Partido") + f" | {hora}"

                canales_bcast = []
                for comp in ev.get("competitions", []):
                    for b in comp.get("broadcasts", []):
                        for n in b.get("names", []):
                            if n not in canales_bcast: canales_bcast.append(n)
                
                if not canales_bcast: continue
                    
                matcheados = []
                for cb in canales_bcast:
                    norm_cb = normalizar(cb)
                    if not norm_cb: continue
                    for c in canales:
                        if norm_cb in c["norm_name"]:
                            matcheados.append(c)
                
                vistos = set()
                unicos = []
                for c in matcheados:
                    if c["url"] not in vistos:
                        vistos.add(c["url"])
                        unicos.append(c)

                if unicos:
                    if estado == "in":
                        for c in unicos:
                            live_m3u.append(f'#EXTINF:-1 group-title="EN VIVO - {nombre_liga}", {titulo} | {c["name"]}')
                            live_m3u.append(c["url"])
                            total_live += 1
                    else:
                        for c in unicos:
                            proximos_m3u.append(f'#EXTINF:-1 group-title="PRÓXIMOS - {nombre_liga}", {titulo} | {c["name"]}')
                            proximos_m3u.append(c["url"])
                            total_proximos += 1
        except Exception:
            pass

    print(f"En vivo: {total_live} enlaces. Próximos: {total_proximos} enlaces.")

    # Escoger qué guardar: si hay en vivo, guarda en vivo. Si no, guarda próximos.
    final_m3u = live_m3u if total_live > 0 else proximos_m3u
    estado_final = "EN VIVO" if total_live > 0 else ("PRÓXIMOS" if total_proximos > 0 else "VACÍO")
    
    if len(final_m3u) <= 1:
        final_m3u.append('#EXTINF:-1 group-title="Info", No hay partidos disponibles ahora mismo.')
        final_m3u.append('https://www.espn.com')

    with open("partidos.m3u", "w", encoding="utf-8") as f:
        f.write("\n".join(final_m3u))
        
    print(f"Archivo 'partidos.m3u' generado con estado: {estado_final}")

if __name__ == "__main__":
    main()
