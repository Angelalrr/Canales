# build_m3u.py v4 — descarga paralela con stream+cap, organiza Live/Movie/Series
import os, re, time, requests
from concurrent.futures import ThreadPoolExecutor, as_completed

HERE             = os.path.dirname(os.path.abspath(__file__))
CANALES          = os.path.join(HERE, "Canales.txt")
OUT              = os.path.join(HERE, "unificado.m3u")
UA               = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0"
WORKERS          = 25
CONNECT_TIMEOUT  = 15
READ_TIMEOUT     = 45
MAX_BYTES        = 80 * 1024 * 1024
MAX_PER_NAME     = 1

RE_TVG_ID   = re.compile(r'tvg-id="([^"]*)"')
RE_TVG_NAME = re.compile(r'tvg-name="([^"]*)"')
RE_TVG_LOGO = re.compile(r'tvg-logo="([^"]*)"')
RE_GROUP    = re.compile(r'group-title="([^"]*)"')
RE_TYPE     = re.compile(r'tvg-type="([^"]*)"')
RE_MOVIE_URL  = re.compile(r"/movie/", re.IGNORECASE)
RE_SERIES_URL = re.compile(r"/series/", re.IGNORECASE)
RE_SXXEXX     = re.compile(r"\bS(\d{1,2})\s*E(\d{1,3})\b", re.IGNORECASE)

def get_attr(extinf, regex):
    m = regex.search(extinf); return m.group(1) if m else ""

def canon(n):
    n = n.lower()
    n = re.sub(r"\b(fhd|uhd|hd|sd|4k|1080p?|720p?|480p?|hevc|h\.?264|h\.?265)\b", "", n)
    n = re.sub(r"\[[^\]]*\]|\([^\)]*\)", "", n)
    return " ".join(re.sub(r"[^a-z0-9]+", " ", n).split())

def clean_movie_group(group):
    if not group: return "General"
    g = re.sub(r"^(PELICULAS?|PELÍCULAS?|MOVIES?|VOD|CINE)\s*[|\-:]?\s*", "", group, flags=re.IGNORECASE)
    return g.strip() or "General"

def extract_series_name(extinf, group):
    name = extinf.rsplit(",", 1)[-1].strip() if "," in extinf else ""
    base = get_attr(extinf, RE_TVG_NAME) or name or group or "Sin Categoría"
    m = re.search(r"\bS\d{1,2}\s*E\d{1,3}\b", base, re.IGNORECASE)
    if m: base = base[:m.start()]
    base = re.sub(r"\s*[-–]\s*(?:cap[ií]tulo|episodio|ep\.?|cap\.?)\s*\d+.*$", "", base, flags=re.IGNORECASE)
    base = re.sub(r"\s*\[\d+x\d+\].*$", "", base)
    base = re.sub(r"\s*\(\d{4}\)\s*$", "", base)
    return re.sub(r"[\s\-–_:]+$", "", base).strip() or "Sin Categoría"

def classify(extinf, url):
    tvg_type = get_attr(extinf, RE_TYPE).lower()
    group    = get_attr(extinf, RE_GROUP)
    name     = extinf.rsplit(",", 1)[-1].strip() if "," in extinf else ""
    if RE_MOVIE_URL.search(url):   return "movie", clean_movie_group(group)
    if RE_SERIES_URL.search(url):  return "series", extract_series_name(extinf, group)
    if tvg_type in ("movie", "movies"): return "movie", clean_movie_group(group)
    if tvg_type == "series":       return "series", extract_series_name(extinf, group)
    if tvg_type == "live":         return "live", (group or "General")
    g = (group or "").lower()
    if any(k in g for k in ("pelicula", "película", "movie", "vod", "cine")):
        return "movie", clean_movie_group(group)
    if any(k in g for k in ("serie", "series", "novela", "temporada")):
        return "series", extract_series_name(extinf, group)
    if RE_SXXEXX.search(name):
        return "series", extract_series_name(extinf, group)
    return "live", (group or "General")

def rebuild_extinf(original, kind, subgroup):
    tvg_id, tvg_name = get_attr(original, RE_TVG_ID), get_attr(original, RE_TVG_NAME)
    tvg_logo = get_attr(original, RE_TVG_LOGO)
    name = original.rsplit(",", 1)[-1].strip() if "," in original else ""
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

def fetch(url):
    variants = [url]
    if "get.php" in url and "output=ts" in url:
        variants.append(url.replace("output=ts", "output=m3u8"))
    if url.startswith("http://"):
        variants.append(url.replace("http://", "https://", 1))

    last = None
    for v_idx, v in enumerate(variants):
        try:
            with requests.get(v, headers={"User-Agent": UA},
                              timeout=(CONNECT_TIMEOUT, READ_TIMEOUT),
                              stream=True, allow_redirects=True) as r:
                if r.status_code != 200:
                    last = f"HTTP {r.status_code}"
                    if r.status_code == 404 and v_idx == 0 and len(variants) > 1:
                        continue
                    return None, last
                cl = r.headers.get("Content-Length")
                if cl and cl.isdigit() and int(cl) > MAX_BYTES:
                    return None, f"too_big({int(cl)//1024//1024}MB)"
                chunks, total = [], 0
                for chunk in r.iter_content(chunk_size=65536, decode_unicode=False):
                    chunks.append(chunk); total += len(chunk)
                    if total > MAX_BYTES:
                        return None, f"too_big(>{MAX_BYTES//1024//1024}MB)"
                raw = b"".join(chunks)
                try:    text = raw.decode("utf-8-sig")
                except: text = raw.decode("latin-1", errors="ignore")
                text = text.lstrip("\ufeff")
                if "#EXTINF" not in text.upper():
                    last = "sin #EXTINF"
                    if v_idx == 0 and len(variants) > 1:
                        continue
                    return None, last
                return text, None
        except requests.exceptions.Timeout:
            last = "Timeout"
            if v_idx == 0 and len(variants) > 1: continue
            return None, last
        except requests.exceptions.ConnectionError:
            last = "ConnectionError"
            if v_idx == 0 and len(variants) > 1: continue
            return None, last
        except Exception as e:
            return None, type(e).__name__
    return None, last or "failed"

def parse_m3u(text):
    items = []
    lines = [l.rstrip("\r") for l in text.splitlines() if l.strip()]
    if lines and lines[0].upper().lstrip("\ufeff").startswith("#EXTM3U"):
        lines = lines[1:]
    i = 0
    while i < len(lines):
        if lines[i].upper().startswith("#EXTINF"):
            extinf = lines[i]; i += 1
            while i < len(lines) and lines[i].startswith("#") and not lines[i].upper().startswith("#EXTINF"):
                i += 1
            if i < len(lines) and not lines[i].startswith("#"):
                items.append((extinf, lines[i].strip())); i += 1
        else:
            i += 1
    return items

with open(CANALES, "r", encoding="utf-8", errors="ignore") as f:
    raw = f.read()
urls = list(dict.fromkeys(u.rstrip(".,;:!?)") for u in re.findall(r"https?://\S+", raw)))
print(f"Fuentes: {len(urls)} | workers: {WORKERS}", flush=True)

results, errors = {}, {}
done, t0 = 0, time.time()

with ThreadPoolExecutor(max_workers=WORKERS) as ex:
    futs = {ex.submit(fetch, u): u for u in urls}
    for fut in as_completed(futs):
        url = futs[fut]
        try: text, err = fut.result()
        except Exception as e: text, err = None, type(e).__name__
        done += 1
        elapsed = int(time.time() - t0)
        if text:
            results[url] = text
            size_mb = len(text) // 1024 // 1024
            print(f"[{done}/{len(urls)}] {elapsed}s OK ({size_mb}MB)", flush=True)
        else:
            errors[err] = errors.get(err, 0) + 1
            print(f"[{done}/{len(urls)}] {elapsed}s SKP({err})", flush=True)

buckets, streams_seen, stats = {}, set(), {"live": 0, "movie": 0, "series": 0}
for url, text in results.items():
    for extinf, stream in parse_m3u(text):
        if stream in streams_seen: continue
        streams_seen.add(stream)
        kind, subgroup = classify(extinf, stream)
        name = extinf.rsplit(",", 1)[-1].strip() if "," in extinf else ""
        key  = (kind, canon(subgroup), canon(name))
        buckets.setdefault(key, [])
        if len(buckets[key]) < MAX_PER_NAME:
            buckets[key].append((rebuild_extinf(extinf, kind, subgroup), stream))
            stats[kind] += 1

kind_order  = {"live": 0, "movie": 1, "series": 2}
sorted_keys = sorted(buckets.keys(), key=lambda kk: (kind_order.get(kk[0], 9), kk[1], kk[2]))
with open(OUT, "w", encoding="utf-8") as f:
    f.write("#EXTM3U\n")
    for key in sorted_keys:
        for extinf, stream in buckets[key]:
            f.write(extinf + "\n"); f.write(stream + "\n")

total = sum(len(v) for v in buckets.values())
elapsed = int(time.time() - t0)
print(f"\nOK: {len(results)}/{len(urls)} en {elapsed}s")
print(f"Canales: {total}  (live={stats['live']}, movie={stats['movie']}, series={stats['series']})")
print(f"Errores: {errors}")
