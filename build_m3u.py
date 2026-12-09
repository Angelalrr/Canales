# build_m3u.py — corre en GitHub Actions, lee Canales.txt del repo, unifica en unificado.m3u
import os, re, time, requests

HERE        = os.path.dirname(os.path.abspath(__file__))
CANALES     = os.path.join(HERE, "Canales.txt")
OUT         = os.path.join(HERE, "unificado.m3u")
UA          = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0"
TIMEOUT     = 45
DELAY       = 0.5
RETRIES     = 2
MAX_PER_NAME = 1

def canon(n):
    n = n.lower()
    n = re.sub(r"\b(fhd|uhd|hd|sd|4k|1080p?|720p?|480p?|hevc|h\.?264|h\.?265)\b", "", n)
    n = re.sub(r"\[[^\]]*\]|\([^\)]*\)", "", n)
    return " ".join(re.sub(r"[^a-z0-9]+", " ", n).split())

def fetch(u):
    last = None
    for a in range(RETRIES + 1):
        try:
            r = requests.get(u, headers={"User-Agent": UA}, timeout=TIMEOUT)
            if r.status_code != 200:
                return None, f"HTTP {r.status_code}"
            r.encoding = "utf-8-sig"
            t = r.text.lstrip("\ufeff")
            if "#EXTINF" not in t.upper():
                return None, "sin #EXTINF"
            return t, None
        except Exception as e:
            last = type(e).__name__
            time.sleep(2.0 * (a + 1))
    return None, last

# Leer Canales.txt local (una sola línea con URLs separadas por espacios)
with open(CANALES, "r", encoding="utf-8", errors="ignore") as f:
    raw = f.read()

urls = list(dict.fromkeys(u.rstrip(".,;:!?)") for u in re.findall(r"https?://\S+", raw)))
print(f"Fuentes: {len(urls)}", flush=True)

buckets, seen, ok, errors = {}, set(), 0, {}

for k, u in enumerate(urls, 1):
    text, err = fetch(u)
    if text:
        ok += 1
        lines = [l.rstrip("\r") for l in text.splitlines() if l.strip()]
        if lines and lines[0].upper().lstrip("\ufeff").startswith("#EXTM3U"):
            lines = lines[1:]
        i = 0
        while i < len(lines):
            if lines[i].upper().startswith("#EXTINF"):
                name = lines[i].rsplit(",", 1)[-1].strip() if "," in lines[i] else ""
                i += 1
                while i < len(lines) and lines[i].startswith("#") and not lines[i].upper().startswith("#EXTINF"):
                    i += 1
                if i < len(lines) and not lines[i].startswith("#") and name:
                    s = lines[i].strip(); i += 1
                    if s in seen: continue
                    seen.add(s)
                    buckets.setdefault(canon(name) or s, []).append((name, s))
            else:
                i += 1
        print(f"[{k}/{len(urls)}] OK", flush=True)
    else:
        errors[err] = errors.get(err, 0) + 1
        print(f"[{k}/{len(urls)}] SKP({err})", flush=True)
    time.sleep(DELAY)

with open(OUT, "w", encoding="utf-8") as f:
    f.write("#EXTM3U\n")
    for k in sorted(buckets):
        for name, s in buckets[k][:MAX_PER_NAME]:
            f.write(f'#EXTINF:-1,{" ".join(name.split())}\n{s}\n')

total = sum(len(v[:MAX_PER_NAME]) for v in buckets.values())
print(f"\nOK: {ok}/{len(urls)} | canales: {total} | errores: {errors}")
