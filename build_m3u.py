# build_m3u.py — GitHub Actions paralelo: lee Canales.txt, unifica con Live/Movie/Series
import os, re, time, requests
from concurrent.futures import ThreadPoolExecutor, as_completed
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

HERE        = os.path.dirname(os.path.abspath(__file__))
CANALES     = os.path.join(HERE, "Canales.txt")
OUT         = os.path.join(HERE, "unificado.m3u")
UA          = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0"
TIMEOUT     = 30
WORKERS     = 10           # hilos paralelos — Azure aguanta
DELAY       = 0.0          # el paralelo limita solo, sin sleep
MAX_PER_NAME = 1

RE_TVG_ID   = re.compile(r'tvg-id="([^"]*)"')
RE_TVG_NAME = re.compile(r'tvg-name="([^"]*)"')
RE_TVG_LOGO = re.compile(r'tvg-logo="([^"]*)"')
RE_GROUP    = re.compile(r'group-title="([^"]*)"')
RE_TYPE     = re.compile(r'tvg-type="([^"]*)"')

RE_MOVIE_URL  = re.compile(r"/movie/", re.IGNORECASE)
RE_SERIES_URL = re.compile(r"/series/", re.IGNORECASE)
RE_SXXEXX     = re.compile(r"\bS(\d{1,2})\s*E(\d{1,3})\b", re.IGNORECASE)

def get_attr(extinf, regex):
    m = regex.search(extinf)
    return m.group(1) if m else ""

def canon(n):
    n = n.lower()
    n = re.sub(r"\b(fhd|uhd|hd|sd|4k|1080p?|720p?|480p?|hevc|h\.?264|h\.?265)\b", "", n)
    n = re.sub(r"\[[^\]]*\]|\([^\)]*\)", "", n)
    return " ".join(re.sub(r"[^a-z0-9]+", " ", n).split())

def clean_movie_group(group):
    if not group:
        return "General"
    g = re.sub(r"^(PELICULAS?|PELÍCULAS?|MOVIES?|VOD|CINE)\s*[|\-:]?\s*", "", group, flags=re.IGNORECASE)
    return g.strip() or "General"

def extract_series_name(extinf, group):
    name     = extinf.rsplit(",", 1)[-1].strip() if "," in extinf else ""
    tvg_name = get_attr(extinf, RE_TVG_NAME)
    base     = tvg_name or name or group or "Sin Categoría"
    m = re.search(r"\bS\d{1,2}\s*E\d{1,3}\b", base, re.IGNORECASE)
    if m:
        base = base[:m.start()]
    base = re.sub(r"\s*[-–]\s*(?:cap[ií]tulo|episodio|ep\.?|cap\.?)\s*\d+.*$", "", base, flags=re.IGNORECASE)
    base = re.sub(r"\s*\[\d+x\d+\].*$", "", base)
    base = re.sub(r"\s*\(\d{4}\)\s*$", "", base)
    base = re.sub(r"[\s\-–_:]+$", "", base)
    return base.strip() or "Sin Categoría"

def classify(extinf, url):
    tvg_type = get_attr(extinf, RE_TYPE).lower()
    group    = get_attr(extinf, RE_GROUP)
    name     = extinf.rsplit(",", 1)[-1].strip() if "," in extinf else ""

    if RE_MOVIE_URL.search(url):
        return "movie", clean_movie_group(group)
    if RE_SERIES_URL.search(url):
        return "series", extract_series_name(extinf, group)

    if tvg_type in ("movie", "movies"):
        return "movie", clean_movie_group(group)
    if tvg_type == "series":
        return "series", extract_series_name(extinf, group)
    if tvg_type == "live":
        return "live", (group or "General")

    g = (group or "").lower()
    if any(k in g for k in ("pelicula", "película", "movie", "vod", "cine")):
        return "movie", clean_movie_group(group)
    if any(k in g for k in ("serie", "series", "novela", "temporada")):
        return "series", extract_series_name(extinf, group)

    if RE_SXXEXX.search(name):
        return "series", extract_series_name(extinf, group)

    return "live", (group or "General")

def rebuild_extinf(original, kind, subgroup):
    tvg_id   = get_attr(original, RE_TVG_ID)
    tvg_name = get_attr(original, RE_TVG_NAME)
    tvg_logo = get_attr(original, RE_TVG_LOGO)
    name     = original.rsplit(",", 1)[-1].strip() if "," in original else ""

    if kind == "movie":
        group_title = f"🎬 Películas | {subgroup}" if subgroup and subgroup != "General" else "🎬 Películas"
    elif kind == "series":
        group_title = f"📺 Series | {subgroup}"
    else:
        group_title = f"📡 En Vivo | {subgroup}" if subgroup and subgroup != "General" else "📡 En Vivo"

    parts = ["#EXTINF:-1"]
    if tvg_id:   parts.append(f'tvg-id="{tvg_id}"')
    if tvg_name: parts.append(f'tvg-name="{tvg_name}"')
    if tvg_logo: parts.append(f'tvg-logo="{tvg_logo}"')
    parts.append(f'tvg-type="{kind}"')
    parts.append(f'group-title="{group_title}"')
    return " ".join(parts) + f",{name}"

def make_session():
    s = requests.Session()
    s.headers.update({"User-Agent": UA, "Accept-Encoding": "gzip, deflate"})
    adapter = HTTPAdapter(
        pool_connections=4,
        pool_maxsize=4,
        max_retries=Retry(total=0),
    )
    s.mount("http://", adapter)
    s.mount("https://", adapter)
    return s

def fetch(url):
    session = make_session()
    variants = [url]
    if "get.php" in url and "output=ts" in url:
        variants.append(url.replace("output=ts", "output=m3u8"))
    if url.startswith("http://"):
        variants.append(url.replace("http://", "https://", 1))

    last = None
    for attempt in range(2):
        try:
            r = session.get(url, timeout=TIMEOUT, allow_redirects=True)
            if r.status_code == 404:
                last = "HTTP 404"
                break
            if r.status_code != 200:
                last = f"HTTP {r.status_code}"
                time.sleep(1.0 * (attempt + 1))
                continue
            r.encoding = "utf-8-sig"
            t = r.text.lstrip("\ufeff")
            if "#EXTINF" not in t.upper():
                last = "sin #EXTINF"
                break
            return t, None
        except Exception as e:
            last = type(e).__name__
            time.sleep(1.0 * (attempt + 1))

    if last == "HTTP 404":
        for v in variants[1:]:
            try:
                r = session.get(v, timeout=TIMEOUT, allow_redirects=True)
                if r.status_code == 200:
                    r.encoding = "utf-8-sig"
                    t = r.text.lstrip("\ufeff")
                    if "#EXTINF" in t.upper():
                        return t, None
            except Exception:
                pass
    session.close()
    return None, last

def parse_m3u(text):
    items = []
    lines = [l.rstrip("\r") for l in text.splitlines() if l.strip()]
    if lines and lines[0].upper().lstrip("\ufeff").startswith("#EXTM3U"):
        lines = lines[1:]
    i = 0
    while i < len(lines):
        if lines[i].upper().startswith("#EXTINF"):
            extinf = lines[i]
            i += 1
            while i < len(lines) and lines[i].startswith("#") and not lines[i].upper().startswith("#EXTINF"):
                i += 1
            if i < len(lines) and not lines[i].startswith("#"):
                items.append((extinf, lines[i].strip()))
                i += 1
        else:
            i += 1
    return items

with open(CANALES, "r", encoding="utf-8", errors="ignore") as f:
    raw = f.read()
urls = list(dict.fromkeys(u.rstrip(".,;:!?)") for u in re.findall(r"https?://\S+", raw)))
print(f"Fuentes: {len(urls)} | workers: {WORKERS}", flush=True)

results   = {}
errors    = {}
done_cnt  = 0
t_start   = time.time()

with ThreadPoolExecutor(max_workers=WORKERS) as ex:
    futs = {ex.submit(fetch, u): u for u in urls}
    for fut in as_completed(futs):
        url = futs[fut]
        try:
            text, err = fut.result()
        except Exception as e:
            text, err = None, type(e).__name__
        done_cnt += 1
        if text:
            results[url] = text
            print(f"[{done_cnt}/{len(urls)}] OK {int(time.time()-t_start)}s", flush=True)
        else:
            errors[err] = errors.get(err, 0) + 1
            print(f"[{done_cnt}/{len(urls)}] SKP({err}) {int(time.time()-t_start)}s", flush=True)

buckets       = {}
streams_seen  = set()
stats         = {"live": 0, "movie": 0, "series": 0}

for url, text in results.items():
    for extinf, stream in parse_m3u(text):
        if stream in streams_seen:
            continue
        streams_seen.add(stream)

        kind, subgroup = classify(extinf, stream)
        name = extinf.rsplit(",", 1)[-1].strip() if "," in extinf else ""
        key  = (kind, canon(subgroup), canon(name))

        if key not in buckets:
            buckets[key] = []
        if len(buckets[key]) < MAX_PER_NAME:
            buckets[key].append((rebuild_extinf(extinf, kind, subgroup), stream))
            stats[kind] += 1

kind_order  = {"live": 0, "movie": 1, "series": 2}
sorted_keys = sorted(buckets.keys(), key=lambda kk: (kind_order.get(kk[0], 9), kk[1], kk[2]))

with open(OUT, "w", encoding="utf-8") as f:
    f.write("#EXTM3U\n")
    for key in sorted_keys:
        for extinf, stream in buckets[key]:
            f.write(extinf + "\n")
            f.write(stream + "\n")

total = sum(len(v) for v in buckets.values())
elapsed = int(time.time() - t_start)
print(f"\nOK: {len(results)}/{len(urls)} en {elapsed}s")
print(f"Canales: {total}  (live={stats['live']}, movie={stats['movie']}, series={stats['series']})")
print(f"Errores: {errors}")
