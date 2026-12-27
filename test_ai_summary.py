# -*- coding: utf-8 -*-
"""測試 B 站官方 AI 視頻總結端點（view/conclusion/get，需 wbi 簽名）"""
import sys
sys.stdout.reconfigure(encoding="utf-8")
import hashlib
import json
import time
import urllib.parse
import urllib.request

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0 Safari/537.36"

MIXIN_TAB = [46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35, 27, 43, 5, 49,
             33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13, 37, 48, 7, 16, 24, 55, 40,
             61, 26, 17, 0, 1, 60, 51, 30, 4, 22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11,
             36, 20, 34, 44, 52]


def http_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": "https://www.bilibili.com"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def get_wbi_keys():
    d = http_json("https://api.bilibili.com/x/web-interface/nav")
    img = d["data"]["wbi_img"]["img_url"].rsplit("/", 1)[1].split(".")[0]
    sub = d["data"]["wbi_img"]["sub_url"].rsplit("/", 1)[1].split(".")[0]
    return img + sub


def wbi_sign(params):
    key = "".join((get_wbi_keys())[i] for i in MIXIN_TAB)[:32]
    params["wts"] = str(int(time.time()))
    query = urllib.parse.urlencode(sorted(params.items()))
    params["w_rid"] = hashlib.md5((query + key).encode()).hexdigest()
    return urllib.parse.urlencode(sorted(params.items()))


bvid = sys.argv[1] if len(sys.argv) > 1 else "BV152uf6EEmB"
v = http_json(f"https://api.bilibili.com/x/web-interface/view?bvid={bvid}")["data"]
cid, up_mid = v["cid"], v["owner"]["mid"]
q = wbi_sign({"bvid": bvid, "cid": str(cid), "up_mid": str(up_mid)})
d = http_json(f"https://api.bilibili.com/x/web-interface/view/conclusion/get?{q}")
print("code:", d.get("code"), "| model_result code:", d.get("data", {}).get("code"))
mr = d.get("data", {}).get("model_result") or {}
print("summary:", mr.get("summary", "")[:300])
for o in (mr.get("outline") or []):
    print(f"\n== {o.get('title')} ({o.get('timestamp')}s)")
    for p in o.get("part_outline", []):
        print(f"  [{p.get('timestamp')}s] {p.get('content')}")
