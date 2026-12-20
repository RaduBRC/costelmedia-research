#!/usr/bin/env python3
"""Motorul de research CostelMedia (doar biblioteca standard, fara pip).

Ce face:
  1. --full      : scrape reels pentru toate conturile din accounts.json (Apify)
  2. tasks.json  : executa task-urile cu status "pending" (research, post_reel)
  3. reports/latest.md : raport compact (asta citeste Claude, nu datele brute)

Rulare locala de test:  python scripts/run.py --full --mock
"""
import argparse
import json
import os
import random
import statistics
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

try:
    from zoneinfo import ZoneInfo
    TZ = ZoneInfo("Europe/Bucharest")
except Exception:  # pragma: no cover
    TZ = timezone(timedelta(hours=2))

ROOT = Path(__file__).resolve().parent.parent
ACCOUNTS = ROOT / "accounts.json"
TASKS = ROOT / "tasks.json"
DATA = ROOT / "data" / "reels.json"
REPORT = ROOT / "reports" / "latest.md"

APIFY = "https://api.apify.com/v2"
ACTOR = os.environ.get("APIFY_ACTOR", "apify~instagram-reel-scraper")
LIMIT = int(os.environ.get("REELS_PER_ACCOUNT", "25"))
MAX_CHARGE = os.environ.get("MAX_CHARGE_USD", "1.5")  # plafon de cost per rulare
MIN_VIEWS = 5000  # sub pragul asta nu are sens sa comparam outlieri
WD = ["Lun", "Mar", "Mie", "Joi", "Vin", "Sam", "Dum"]


class Blocked(Exception):
    """Task care nu poate rula inca (ex. lipsesc secrete)."""


# ---------------------------------------------------------------- http
def http(method, url, body=None, headers=None, timeout=60):
    data = json.dumps(body).encode() if body is not None else None
    h = {"Content-Type": "application/json"} if body is not None else {}
    h.update(headers or {})
    req = urllib.request.Request(url, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode() or "{}"
            return json.loads(raw)
    except urllib.error.HTTPError as e:
        # fara query string in mesaj, ca sa nu apara tokenuri in loguri
        raise RuntimeError(f"HTTP {e.code} {url.split('?')[0]}: {e.read().decode()[:300]}")


# ---------------------------------------------------------------- scrape
def apify_scrape(handles, limit):
    token = os.environ.get("APIFY_TOKEN")
    if not token:
        raise Blocked("APIFY_TOKEN lipseste (GitHub > Settings > Secrets > Actions)")
    auth = {"Authorization": f"Bearer {token}"}
    run = http(
        "POST",
        f"{APIFY}/acts/{ACTOR}/runs?maxTotalChargeUsd={MAX_CHARGE}",
        {"username": handles, "resultsLimit": limit},
        auth,
    )["data"]
    rid, ds = run["id"], run["defaultDatasetId"]
    deadline = time.time() + 1500
    while time.time() < deadline:
        st = http("GET", f"{APIFY}/actor-runs/{rid}", headers=auth)["data"]["status"]
        if st == "SUCCEEDED":
            break
        if st in ("FAILED", "ABORTED", "TIMED-OUT"):
            raise RuntimeError(f"Apify run {st}")
        time.sleep(10)
    else:
        raise RuntimeError("Apify: timeout asteptand rezultatul")
    items = http(
        "GET", f"{APIFY}/datasets/{ds}/items?clean=true&format=json&limit=3000",
        headers=auth, timeout=120,
    )
    return items if isinstance(items, list) else []


def mock_scrape(handles, limit):
    """Date false, doar pentru test local."""
    rnd = random.Random(7)
    out = []
    now = datetime.now(timezone.utc)
    for h in handles:
        base = rnd.choice([3000, 20000, 90000])
        for i in range(limit):
            mult = rnd.choice([0.3, 0.6, 1, 1, 1.4, 2.5, 7])
            out.append({
                "shortCode": f"{h[:4]}{i}",
                "ownerUsername": h,
                "url": f"https://www.instagram.com/reel/{h[:4]}{i}/",
                "videoPlayCount": int(base * mult),
                "likesCount": int(base * mult * 0.04),
                "commentsCount": int(base * mult * 0.002),
                "videoDuration": rnd.choice([12, 19, 28, 41, 58]),
                "timestamp": (now - timedelta(days=i * 2, hours=rnd.randint(0, 20))).isoformat(),
                "caption": rnd.choice([
                    "Nimeni nu iti spune asta despre clienti\nrestul textului #marketing #video",
                    "3 greseli care iti omoara reach-ul #reels",
                    "Cum am facut 100K views fara bani #branding",
                    "POV: clientul vrea totul gratis #agentie",
                ]),
                "hashtags": ["marketing", "video"],
                "isPinned": i == 0,
            })
    return out


def norm(it):
    code = it.get("shortCode") or it.get("id")
    if not code:
        return None
    views = it.get("videoPlayCount") or it.get("videoViewCount") or it.get("playsCount") or 0
    return {
        "code": str(code),
        "owner": (it.get("ownerUsername") or "").lower(),
        "url": it.get("url") or f"https://www.instagram.com/reel/{code}/",
        "views": max(int(views or 0), 0),
        "likes": max(int(it.get("likesCount") or 0), 0),
        "comments": max(int(it.get("commentsCount") or 0), 0),
        "dur": round(float(it.get("videoDuration") or 0), 1),
        "ts": it.get("timestamp"),
        "caption": (it.get("caption") or "")[:300],
        "hashtags": (it.get("hashtags") or [])[:10],
        "pinned": bool(it.get("isPinned")),
    }


def ingest(items, reels):
    n = 0
    today = datetime.now(timezone.utc).date().isoformat()
    for it in items:
        r = norm(it)
        if not r or not r["owner"]:
            continue
        old = reels.get(r["code"], {})
        r["first_seen"] = old.get("first_seen", today)
        r["last_seen"] = today
        reels[r["code"]] = r
        n += 1
    return n


# ---------------------------------------------------------------- raport
def parse_ts(s):
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except Exception:
        return None


def hook(caption):
    for line in (caption or "").splitlines():
        line = line.split(" #")[0].strip()
        if line and not line.startswith("#"):
            return line[:90]
    return "(fara caption)"


def avg(xs):
    return sum(xs) / len(xs) if xs else 0


def fmt(n):
    n = float(n)
    if n >= 1e6:
        return f"{n/1e6:.1f}M"
    if n >= 1e3:
        return f"{n/1e3:.1f}K"
    return str(int(n))


def build_report(accounts, reels):
    meta = {a["handle"].lower(): a for a in accounts}
    now = datetime.now(timezone.utc)
    by = {}
    for r in reels.values():
        t = parse_ts(r.get("ts"))
        if t and (now - t).days > 90:
            continue
        if r["owner"] not in meta:  # ignora colaborari/postari ale altor conturi
            continue
        r = dict(r, _t=t, young=bool(t and (now - t).days < 3))
        by.setdefault(r["owner"], []).append(r)

    rows, scored = [], []
    for owner, rs in sorted(by.items()):
        vs = [x["views"] for x in rs if x["views"] > 0 and not x["pinned"] and not x["young"]] or [x["views"] for x in rs]
        if not vs:
            continue
        med = statistics.median(vs) or 1
        for x in rs:
            x["med"], x["mult"] = med, x["views"] / med
            scored.append(x)
        m = meta.get(owner, {})
        rows.append((owner, m.get("group", "-"), m.get("followers") or "?", len(rs), med, max(vs)))

    elig = [x for x in scored if not x["pinned"] and not x["young"] and x["med"] >= MIN_VIEWS]  # reels < 3 zile nu sunt maturizate
    top = sorted([x for x in elig if x["views"] >= MIN_VIEWS], key=lambda x: -x["mult"])[:10]
    flop = sorted(elig, key=lambda x: x["mult"])[:5]

    L = []
    L.append(f"# Raport research Instagram - {datetime.now(TZ):%Y-%m-%d %H:%M}")
    L.append(f"{len(scored)} reels (ultimele 90 zile), {len(rows)} conturi. "
             "Mult = views / mediana contului (ce bate media proprie).\n")
    L.append("## Conturi")
    L.append("| cont | grup | urmaritori | reels | mediana views | max views |")
    L.append("|---|---|---|---|---|---|")
    for o, g, f, n, med, mx in sorted(rows, key=lambda r: -r[4]):
        L.append(f"| {o} | {g} | {f} | {n} | {fmt(med)} | {fmt(mx)} |")

    def line(x):
        t = x["_t"].astimezone(TZ) if x["_t"] else None
        when = f"{WD[t.weekday()]} {t:%H}h" if t else "?"
        return (f"- **{x['mult']:.1f}x** | {x['owner']} | {fmt(x['views'])} views | {int(x['dur'])}s | {when} | "
                f"\"{hook(x['caption'])}\" | {x['url']}")

    L.append("\n## Ce merge (top 10 outlieri)")
    L += [line(x) for x in top] or ["- (nu sunt destule date)"]
    L.append("\n## Ce nu merge (cele mai slabe vs media contului)")
    L += [line(x) for x in flop] or ["- (nu sunt destule date)"]

    L.append("\n## Tipare")
    if top and elig:
        rest = [x for x in elig if x not in top]
        L.append(f"- Durata medie: top {avg([x['dur'] for x in top]):.0f}s vs restul {avg([x['dur'] for x in rest]):.0f}s")
        q = lambda xs: 100 * avg([1 if "?" in hook(x["caption"]) else 0 for x in xs])
        d = lambda xs: 100 * avg([1 if any(c.isdigit() for c in hook(x["caption"])) else 0 for x in xs])
        L.append(f"- Hook cu intrebare: top {q(top):.0f}% vs restul {q(rest):.0f}%")
        L.append(f"- Hook cu cifre: top {d(top):.0f}% vs restul {d(rest):.0f}%")
        days = Counter(WD[x["_t"].astimezone(TZ).weekday()] for x in top if x["_t"])
        L.append("- Zile postare in top: " + ", ".join(f"{k} ({v})" for k, v in days.most_common(3)))
        wide = sorted(elig, key=lambda x: -x["mult"])[:20]
        tags = Counter(t.lower() for x in wide for t in x["hashtags"])
        if tags:
            L.append("- Hashtag-uri frecvente in top 20: " + ", ".join(f"#{k}" for k, _ in tags.most_common(8)))
    else:
        L.append("- (nu sunt destule date)")
    return "\n".join(L) + "\n"


# ---------------------------------------------------------------- task-uri
def post_reel(t):
    uid, tok = os.environ.get("IG_USER_ID"), os.environ.get("IG_ACCESS_TOKEN")
    if not (uid and tok):
        raise Blocked("lipsesc secretele IG_USER_ID / IG_ACCESS_TOKEN")
    if not t.get("video_url"):
        raise RuntimeError("video_url lipseste (link public catre fisierul video)")
    base = os.environ.get("GRAPH_URL", "https://graph.facebook.com/v21.0")
    c = http("POST", f"{base}/{uid}/media", {
        "media_type": "REELS", "video_url": t["video_url"],
        "caption": t.get("caption", ""), "share_to_feed": True, "access_token": tok})
    cid = c["id"]
    for _ in range(60):
        s = http("GET", f"{base}/{cid}?fields=status_code&access_token={tok}")
        code = s.get("status_code")
        if code == "FINISHED":
            break
        if code in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"procesare video: {code}")
        time.sleep(10)
    else:
        raise RuntimeError("timeout la procesarea videoclipului")
    p = http("POST", f"{base}/{uid}/media_publish", {"creation_id": cid, "access_token": tok})
    return f"publicat, media id {p.get('id')}"


def run_tasks(scrape, accounts, reels):
    if not TASKS.exists():
        return
    doc = json.loads(TASKS.read_text())
    for t in doc.get("tasks", []):
        if t.get("status") != "pending":
            continue
        t["started_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        try:
            if t["type"] == "research":
                handles = [h.lstrip("@").lower() for h in t.get("accounts", [])]
                if not handles:
                    raise RuntimeError("lista 'accounts' e goala")
                n = ingest(scrape(handles, int(t.get("limit", LIMIT))), reels)
                if t.get("add_to_accounts", True):
                    known = {a["handle"].lower() for a in accounts}
                    for h in handles:
                        if h not in known:
                            accounts.append({"handle": h, "group": t.get("group", "nou"),
                                             "followers": None, "note": t.get("note", "")})
                t["result"] = f"{n} reels adaugate"
            elif t["type"] == "post_reel":
                t["result"] = post_reel(t)
            elif t["type"] == "scrape_all":
                t["result"] = "se ruleaza cu --full"
                t["_needs_full"] = True
            else:
                raise RuntimeError(f"tip necunoscut: {t['type']}")
            t["status"] = "done"
        except Blocked as e:
            t["status"], t["result"] = "blocked", str(e)
        except Exception as e:
            t["status"], t["result"] = "failed", str(e)[:300]
        t["finished_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        print(f"task {t.get('id')} ({t['type']}): {t['status']} - {t.get('result')}")
    TASKS.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n")
    return doc


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--full", action="store_true", help="scrape toate conturile")
    ap.add_argument("--mock", action="store_true", help="date false (test local)")
    args = ap.parse_args()
    scrape = mock_scrape if args.mock else apify_scrape

    acc_doc = json.loads(ACCOUNTS.read_text())
    accounts = acc_doc["accounts"]
    store = json.loads(DATA.read_text()) if DATA.exists() else {"reels": {}}
    reels = store["reels"]
    failed = False

    doc = run_tasks(scrape, accounts, reels)
    if doc and any(t.get("_needs_full") for t in doc["tasks"]):
        args.full = True
        for t in doc["tasks"]:
            t.pop("_needs_full", None)
        TASKS.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n")

    if args.full:
        try:
            handles = [a["handle"].lstrip("@") for a in accounts]
            n = ingest(scrape(handles, LIMIT), reels)
            print(f"full scrape: {n} reels")
        except Blocked as e:
            print(f"BLOCAT: {e}")
            failed = True
        except Exception as e:
            print(f"EROARE scrape: {e}")
            failed = True

    store["updated"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    DATA.parent.mkdir(exist_ok=True)
    DATA.write_text(json.dumps(store, ensure_ascii=False, separators=(",", ":")))
    acc_doc["accounts"] = accounts
    ACCOUNTS.write_text(json.dumps(acc_doc, indent=2, ensure_ascii=False) + "\n")
    if reels:
        REPORT.parent.mkdir(exist_ok=True)
        REPORT.write_text(build_report(accounts, reels))
        print(f"raport scris: {REPORT.relative_to(ROOT)}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
