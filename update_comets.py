import json, math, os, sys, time, urllib.request, urllib.parse
from datetime import datetime, timezone

TOPIC = os.environ.get("NTFY_TOPIC", "cdc-comets-7f3k9q2x")
NAKED_EYE = 6.0          # magnitude visible a l'oeil nu
KEEP_MAG = 14.0          # on garde dans la liste tout ce qui peut atteindre cette magnitude
KG = 0.01720209895
R = math.pi / 180

def jd_now():
    return time.time() / 86400 + 2440587.5

def sun(jdt):
    n = jdt - 2451545
    q = (357.528 + .9856003 * n) * R
    l = (280.46 + .9856474 * n + 1.915 * math.sin(q) + .02 * math.sin(2 * q)) * R
    r = 1.00014 - .01671 * math.cos(q) - .00014 * math.cos(2 * q)
    return l, r

def comet_vec(c, jdt):
    d = jdt - c["tp"]; q = c["q"]; e = c["e"]
    if e < .99999:
        a = q / (1 - e); n = KG / a ** 1.5
        M = (n * d) % (2 * math.pi)
        E = M if e < .8 else math.pi
        for _ in range(40):
            f = E - e * math.sin(E) - M
            E -= f / (1 - e * math.cos(E))
            if abs(f) < 1e-12: break
        x = a * (math.cos(E) - e); y = a * math.sqrt(1 - e * e) * math.sin(E)
    elif e <= 1.00001:
        W = 3 * KG / math.sqrt(2) * d / q ** 1.5
        Y = math.copysign(abs(W / 2 + math.sqrt(W * W / 4 + 1)) ** (1 / 3), W / 2 + math.sqrt(W * W / 4 + 1))
        s = Y - 1 / Y; v = 2 * math.atan(s); r = q * (1 + s * s)
        x = r * math.cos(v); y = r * math.sin(v)
    else:
        a = q / (e - 1); n = KG / a ** 1.5; M = n * d
        H = math.asinh(M / e)
        for _ in range(60):
            f = e * math.sinh(H) - H - M
            H -= f / (e * math.cosh(H) - 1)
            if abs(f) < 1e-12: break
        x = a * (e - math.cosh(H)); y = a * math.sqrt(e * e - 1) * math.sinh(H)
    O = c["om"] * R; w = c["w"] * R; i = c["i"] * R
    co, so, cw, sw, ci, si = math.cos(O), math.sin(O), math.cos(w), math.sin(w), math.cos(i), math.sin(i)
    return (x * (co * cw - so * sw * ci) - y * (co * sw + so * cw * ci),
            x * (so * cw + co * sw * ci) - y * (so * sw - co * cw * ci),
            x * sw * si + y * cw * si)

def mag_at(c, jdt):
    if c.get("M1") is None: return 99
    H = comet_vec(c, jdt)
    p = (jdt - 2451545) / 36525 * 1.396971 * R
    hx = H[0] * math.cos(p) - H[1] * math.sin(p); hy = H[0] * math.sin(p) + H[1] * math.cos(p); hz = H[2]
    l, sr = sun(jdt)
    gx, gy, gz = hx + sr * math.cos(l), hy + sr * math.sin(l), hz
    r = math.sqrt(hx * hx + hy * hy + hz * hz); D = math.sqrt(gx * gx + gy * gy + gz * gz)
    K1 = c.get("K1") if c.get("K1") is not None else 10
    return c["M1"] + 5 * math.log10(max(D, 1e-6)) + K1 * math.log10(max(r, 1e-6))

def fnum(v):
    try: return float(v)
    except Exception: return None

def main():
    url = "https://ssd-api.jpl.nasa.gov/sbdb_query.api?" + urllib.parse.urlencode({
        "fields": "full_name,e,q,i,om,w,tp,M1,K1", "sb-kind": "c"})
    with urllib.request.urlopen(url, timeout=120) as r:
        data = json.load(r)
    f = data["fields"]; rows = data["data"]
    now = jd_now(); out = []
    for row in rows:
        d = dict(zip(f, row))
        c = {"n": (d["full_name"] or "").strip(), "e": fnum(d["e"]), "q": fnum(d["q"]), "i": fnum(d["i"]),
             "om": fnum(d["om"]), "w": fnum(d["w"]), "tp": fnum(d["tp"]), "M1": fnum(d["M1"]), "K1": fnum(d["K1"])}
        if None in (c["e"], c["q"], c["i"], c["om"], c["w"], c["tp"], c["M1"]) or c["q"] <= 0:
            continue
        try:
            best = min(mag_at(c, now + k) for k in (0, 30, 60, 90))
        except Exception:
            continue
        if best <= KEEP_MAG:
            out.append(c)
    now_mags = {}
    for c in out:
        try: now_mags[c["n"]] = mag_at(c, now)
        except Exception: pass
    ne = sorted(n for n, m in now_mags.items() if m <= NAKED_EYE)

    prev_ne = None
    if os.path.exists("comets.json"):
        try: prev_ne = json.load(open("comets.json")).get("ne")
        except Exception: prev_ne = None

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    json.dump({"updated": today, "ne": ne, "comets": out}, open("comets.json", "w"), separators=(",", ":"), ensure_ascii=False)
    print("comètes gardées:", len(out), "| à l'oeil nu:", ne)

    if prev_ne is not None:
        for n in [x for x in ne if x not in prev_ne]:
            msg = {"topic": TOPIC, "title": "Comète visible à l'œil nu", "priority": 4, "tags": ["comet"],
                   "message": "%s : magnitude environ %.1f. Ouvre Carte du ciel > Comètes." % (n, now_mags[n])}
            req = urllib.request.Request("https://ntfy.sh/", data=json.dumps(msg).encode("utf-8"),
                                         headers={"Content-Type": "application/json"})
            try: urllib.request.urlopen(req, timeout=30); print("notification envoyée:", n)
            except Exception as ex: print("échec notification:", ex)

if __name__ == "__main__":
    main()
