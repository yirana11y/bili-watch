# bili-watch

每日自動監看指定 B 站 UP 主的新影片，解析內容並產出 Markdown 報告。

原本是為了追蹤「GitHub 開源熱榜」類的技術頻道而寫——這類影片的價值密度很高，
但一支一支點開看太慢，所以做成管線：新片出現 → 抽出簡介裡的專案清單 →
補上 GitHub 星數與語言 → 轉錄口播 → 產出一份可讀的報告。

## 做了什麼

1. **偵測新片**：用 yt-dlp 拉 UP 主投稿列表，比對 `state.json` 找出沒看過的
2. **解析簡介**：正則抽出 `owner/repo：說明` 格式的專案清單
3. **補充資料**：GitHub API 查星數、主要語言、官方描述
4. **口播轉錄**：優先用 B 站官方 AI 字幕；沒有就退回本機 whisperx（CPU）
5. **產出報告**：`reports/YYYY-MM-DD_BVxxx.md` + 一份 `INDEX.md` 索引

## 用法

```bash
python watch.py              # 增量：只處理沒看過的新片
python watch.py BV1xx411x7xx # 手動指定某支片（補跑用）
```

排程：Windows Task Scheduler 每日執行 `run.cmd`。

## 需要什麼

- Python 3.10+
- [yt-dlp](https://github.com/yt-dlp/yt-dlp)（B 站擷取器更新頻繁，建議保持最新）
- ffmpeg
- [whisperx](https://github.com/m-bain/whisperX)（只在沒有官方字幕時才會用到）

## 選用：官方 AI 字幕與影片總結

B 站的官方 AI 總結與 AI 字幕需要登入才能取得。把瀏覽器的 `SESSDATA` cookie
值存成 `sessdata.txt`（單獨一行）即可啟用，報告會多出「AI 總結」一節，
轉錄也會改用官方字幕（比本機模型準，也省 CPU）。

沒有這個檔案時一切照常運作，只是退回 whisperx 轉錄。
`sessdata.txt` 已列入 `.gitignore`。

## 踩過的坑

- **B 站回 HTTP 412**：多半是 yt-dlp 太舊，升級即可，不是被封
- **Windows 主控台編碼**：中文輸出會撞 cp950，主程式與子程序都需強制 UTF-8
- **whisper 會聽錯英文專案名**：所以專案名稱一律以簡介的文字為準，轉錄只用來補口播觀點

## 授權

MIT
