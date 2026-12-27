@echo off
rem bili-watch 每日排程進入點（Task Scheduler 呼叫）
cd /d C:\dev\bili-watch
"C:\Users\user\AppData\Local\Microsoft\WindowsApps\python.exe" watch.py >> run.log 2>&1

rem 有新報告就 commit；設了 remote 才推。沒 remote 也不會出錯。
git diff --quiet --exit-code -- reports state.json
if errorlevel 1 (
    for /f "tokens=2 delims==" %%d in ('wmic os get localdatetime /value') do set LDT=%%d
    git add reports state.json
    git commit -q -m "chore: 每日影片解析報告 %LDT:~0,4%-%LDT:~4,2%-%LDT:~6,2%" >> run.log 2>&1
    git remote get-url origin >nul 2>&1 && git push -q >> run.log 2>&1
)
