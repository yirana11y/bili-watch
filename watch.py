# -*- coding: utf-8 -*-
"""bili-watch: 每日監看 B 站 UP 主 Oraink灵砚 的新影片，
解析簡介中的 GitHub 專案清單 + whisperx 轉錄口播內容，產出 Markdown 日報。

用法:
  python watch.py            # 增量：只處理 state.json 沒見過的新影片
  python watch.py BVxxxx     # 手動處理指定影片（backfill 用）
"""
import json
import re
import subprocess
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).parent
REPORTS = BASE / "reports"
TMP = BASE / "tmp"
STATE_FILE = BASE / "state.json"
INDEX_FILE = REPORTS / "INDEX.md"

UP_MID = "3707019898915758"
UP_NAME = "Oraink灵砚"
SPACE_URL = f"https://space.bilibili.com/{UP_MID}/video"

# Store Python 的 Scripts 絕對路徑（批次工作可用；常駐程序才需要專屬 venv）
SCRIPTS = Path.home() / "AppData/Local/Packages/PythonSoftwareFoundation.Python.3.13_qbz5n2kfra8p0/LocalCache/local-packages/Python313/Scripts"
YTDLP = str(SCRIPTS / "yt-dlp.exe")
WHISPERX = str(SCRIPTS / "whisperx.exe")

WHISPER_MODEL = "small"  # CPU int8，2-3 分鐘影片約 1-2 分鐘轉完

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0 Safari/537.36"

# B 站登入 cookie（啟用官方 AI 總結/AI 字幕）：把瀏覽器的 SESSDATA 值貼進 sessdata.txt 一行即可
SESSDATA_FILE = BASE / "sessdata.txt"
SESSDATA = SESSDATA_FILE.read_text(encoding="utf-8").strip() if SESSDATA_FILE.exists() else ""

# wbi 簽名混淆表（B 站 API 反爬）
_MIXIN_TAB = [46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35, 27, 43, 5, 49,
              33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13, 37, 48, 7, 16, 24, 55, 40,
              61, 26, 17, 0, 1, 60, 51, 30, 4, 22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11,
              36, 20, 34, 44, 52]
_wbi_key_cache = None


def http_json(url, referer=None, retries=3):
    import time
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    if referer:
        req.add_header("Referer", referer)
    if SESSDATA and "bilibili.com" in url:
        req.add_header("Cookie", f"SESSDATA={SESSDATA}")
    for i in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 429 and i < retries - 1:
                time.sleep(15 * (i + 1))
                continue
            raise


def load_state():
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    return {"seen": []}


def save_state(state):
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def list_space_videos():
    """用 yt-dlp flat-playlist 拉投稿列表（免 wbi 簽名），回傳 BV 號列表（新→舊）。"""
    TMP.mkdir(exist_ok=True)
    out = subprocess.run(
        [YTDLP, "--cookies", refresh_cookies(), "--flat-playlist", "--print", "%(id)s", SPACE_URL],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
    )
    ids = [ln.strip() for ln in out.stdout.splitlines() if ln.strip().startswith("BV")]
    if not ids:
        raise RuntimeError(f"yt-dlp 拉列表失敗: {out.stderr[-500:]}")
    return ids


def video_info(bvid):
    d = http_json(
        f"https://api.bilibili.com/x/web-interface/view?bvid={bvid}",
        referer="https://www.bilibili.com",
    )
    if d.get("code") != 0:
        raise RuntimeError(f"view API 失敗 {bvid}: {d.get('message')}")
    v = d["data"]
    return {
        "bvid": bvid,
        "title": v["title"],
        "desc": v["desc"],
        "pubdate": datetime.fromtimestamp(v["pubdate"]).strftime("%Y-%m-%d"),
        "duration": v["duration"],
        "url": f"https://www.bilibili.com/video/{bvid}",
        "cid": v["cid"],
        "up_mid": v["owner"]["mid"],
    }


def wbi_sign(params):
    """B 站 wbi 簽名：nav 拿 img/sub key → 混淆表重排取 32 字 → md5(query+key)。"""
    import hashlib
    import time
    global _wbi_key_cache
    if not _wbi_key_cache:
        d = http_json("https://api.bilibili.com/x/web-interface/nav")
        img = d["data"]["wbi_img"]["img_url"].rsplit("/", 1)[1].split(".")[0]
        sub = d["data"]["wbi_img"]["sub_url"].rsplit("/", 1)[1].split(".")[0]
        _wbi_key_cache = "".join((img + sub)[i] for i in _MIXIN_TAB)[:32]
    params["wts"] = str(int(time.time()))
    query = urllib.parse.urlencode(sorted(params.items()))
    params["w_rid"] = hashlib.md5((query + _wbi_key_cache).encode()).hexdigest()
    return urllib.parse.urlencode(sorted(params.items()))


def ai_summary(info):
    """B 站官方 AI 視頻總結（需 SESSDATA）。回傳 {summary, outline} 或 None。"""
    if not SESSDATA:
        return None
    try:
        q = wbi_sign({"bvid": info["bvid"], "cid": str(info["cid"]), "up_mid": str(info["up_mid"])})
        d = http_json(f"https://api.bilibili.com/x/web-interface/view/conclusion/get?{q}",
                      referer="https://www.bilibili.com")
        mr = (d.get("data") or {}).get("model_result") or {}
        if not mr.get("summary") and not mr.get("outline"):
            return None
        return {"summary": mr.get("summary", ""), "outline": mr.get("outline") or []}
    except Exception as e:
        print(f"  [warn] AI 總結失敗: {e}")
        return None


def ai_subtitle(info):
    """B 站官方 AI/CC 字幕（需 SESSDATA 才看得到 ai-zh）。回傳純文字或 None。"""
    if not SESSDATA:
        return None
    try:
        q = wbi_sign({"bvid": info["bvid"], "cid": str(info["cid"])})
        d = http_json(f"https://api.bilibili.com/x/player/wbi/v2?{q}",
                      referer="https://www.bilibili.com")
        subs = (d.get("data") or {}).get("subtitle", {}).get("subtitles", [])
        subs.sort(key=lambda s: 0 if s.get("lan", "").startswith("ai") else -1)  # 人工字幕優先
        for s in subs:
            url = s.get("subtitle_url")
            if not url:
                continue
            if url.startswith("//"):
                url = "https:" + url
            body = http_json(url)
            lines = [seg.get("content", "") for seg in body.get("body", [])]
            if lines:
                return "\n".join(lines)
        return None
    except Exception as e:
        print(f"  [warn] AI 字幕失敗: {e}")
        return None


def extract_repos(text):
    """從簡介抽 GitHub 專案：owner/name 後接冒號的行，以及 github.com 連結。"""
    repos = {}
    for m in re.finditer(r"(?:^|[\s\\n])([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)[：:]\s*(.+?)(?=\\n|\n|$)", text):
        name = m.group(1)
        if "." in name.split("/")[0] and not name.split("/")[0].endswith("-ai"):
            pass  # 允許帶點的 org 名，僅過濾明顯網址
        if name.lower().startswith(("http", "www.")):
            continue
        repos[name] = m.group(2).strip()
    for m in re.finditer(r"github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)", text):
        repos.setdefault(m.group(1).rstrip("."), "")
    return repos


def github_stats(repo):
    try:
        d = http_json(f"https://api.github.com/repos/{repo}")
        return {"stars": d.get("stargazers_count"), "lang": d.get("language") or "-",
                "desc": (d.get("description") or "")[:120]}
    except Exception:
        return None


def refresh_cookies():
    """收 B 站訪客 cookie（buvid 等）寫成 Netscape jar，降低 412 風控機率。"""
    import http.cookiejar
    jar_path = TMP / "cookies.txt"
    cj = http.cookiejar.MozillaCookieJar(str(jar_path))
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    opener.addheaders = [("User-Agent", UA)]
    for url in ("https://www.bilibili.com/", "https://api.bilibili.com/x/frontend/finger/spi"):
        try:
            opener.open(url, timeout=15).read()
        except Exception:
            pass
    if SESSDATA:
        import http.cookiejar as _cjar
        cj.set_cookie(_cjar.Cookie(
            0, "SESSDATA", SESSDATA, None, False, ".bilibili.com", True, True,
            "/", True, True, None, False, None, None, {}))
    cj.save(ignore_discard=True, ignore_expires=True)
    return str(jar_path)


def transcribe(bvid):
    """下載音訊 → whisperx 轉錄，回傳純文字（失敗回傳 None，不擋日報）。"""
    import os
    env = {**os.environ, "PYTHONUTF8": "1"}  # 防 whisperx 印中文到 cp950 主控台炸掉
    TMP.mkdir(exist_ok=True)
    audio = TMP / f"{bvid}.mp3"
    try:
        cookies = refresh_cookies()
        subprocess.run(
            [YTDLP, "--cookies", cookies, "-f", "ba", "-x", "--audio-format", "mp3",
             "-o", str(audio), f"https://www.bilibili.com/video/{bvid}"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300, check=True, env=env,
        )
        subprocess.run(
            [WHISPERX, str(audio), "--model", WHISPER_MODEL, "--language", "zh",
             "--device", "cpu", "--compute_type", "int8", "--no_align",
             "--output_dir", str(TMP), "--output_format", "txt"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1800, check=True, env=env,
        )
        txt = TMP / f"{bvid}.txt"
        text = txt.read_text(encoding="utf-8").strip() if txt.exists() else None
        return text
    except Exception as e:
        print(f"  [warn] 轉錄失敗 {bvid}: {e}")
        return None
    finally:
        for f in TMP.glob(f"{bvid}.*"):
            try:
                f.unlink()
            except OSError:
                pass


def write_report(info, repos, transcript, summary=None, transcript_src="whisperx"):
    REPORTS.mkdir(exist_ok=True)
    is_hotlist = "热榜" in info["title"] or "熱榜" in info["title"]
    tag = "📊 開源熱榜" if is_hotlist else "🎬 一般影片"
    lines = [
        f"# {info['title']}",
        "",
        f"- **UP 主**: {UP_NAME}",
        f"- **發布**: {info['pubdate']}　**時長**: {info['duration'] // 60}m{info['duration'] % 60:02d}s　**系列**: {tag}",
        f"- **連結**: {info['url']}",
        "",
        "## 簡介",
        "",
        info["desc"].replace("\\n", "\n"),
        "",
    ]
    if summary:
        lines += ["## AI 總結（B站官方）", ""]
        if summary["summary"]:
            lines += [summary["summary"], ""]
        for o in summary["outline"]:
            ts = o.get("timestamp", 0)
            lines.append(f"**{ts // 60}:{ts % 60:02d} {o.get('title', '')}**")
            for p in o.get("part_outline", []):
                pt = p.get("timestamp", 0)
                lines.append(f"- {pt // 60}:{pt % 60:02d} {p.get('content', '')}")
            lines.append("")
    if repos:
        lines += ["## 提及的 GitHub 專案", "",
                  "| 專案 | Stars | 語言 | 說明 |", "|---|---|---|---|"]
        for name, desc in repos.items():
            gh = github_stats(name)
            stars = f"{gh['stars']:,}" if gh and gh["stars"] is not None else "?"
            lang = gh["lang"] if gh else "-"
            d = desc or (gh["desc"] if gh else "")
            lines.append(f"| [{name}](https://github.com/{name}) | {stars} | {lang} | {d} |")
        lines.append("")
    if transcript:
        lines += [f"## 口播轉錄（{transcript_src}）", "", transcript, ""]
    out = REPORTS / f"{info['pubdate']}_{info['bvid']}.md"
    out.write_text("\n".join(lines), encoding="utf-8")

    entry = f"- {info['pubdate']} [{info['title']}]({out.name}) — {len(repos)} 個專案 {tag}\n"
    old = INDEX_FILE.read_text(encoding="utf-8") if INDEX_FILE.exists() else "# Oraink灵砚 影片解析索引\n\n"
    INDEX_FILE.write_text(old + entry, encoding="utf-8")
    return out


def process(bvid):
    info = video_info(bvid)
    print(f"處理 {bvid}: {info['title']} ({info['pubdate']})")
    repos = extract_repos(info["desc"])
    summary = ai_summary(info)  # B 站官方 AI 總結（需 sessdata.txt）
    transcript = ai_subtitle(info)  # 官方字幕優先，省 CPU 且品質較好
    src = "B站字幕"
    if not transcript:
        transcript = transcribe(bvid)
        src = "whisperx"
    out = write_report(info, repos, transcript, summary, src)
    print(f"  → {out}  ({len(repos)} 個專案, AI總結{'✓' if summary else '✗'}, 轉錄:{src if transcript else '失敗'})")


def main():
    state = load_state()
    if len(sys.argv) > 1:  # 手動指定 BV 號
        for bv in sys.argv[1:]:
            try:
                process(bv)
            except Exception as e:
                print(f"  [error] {bv}: {e}")
                continue
            if bv not in state["seen"]:
                state["seen"].append(bv)
        save_state(state)
        return
    ids = list_space_videos()
    new = [b for b in ids if b not in state["seen"]]
    if not new:
        print(f"{datetime.now():%Y-%m-%d %H:%M} 無新影片")
        return
    for bv in reversed(new):  # 舊→新處理
        try:
            process(bv)
        except Exception as e:
            print(f"  [error] {bv}: {e}")
            continue
        state["seen"].append(bv)
        save_state(state)


if __name__ == "__main__":
    main()
