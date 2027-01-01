"""封存區：把 archive.csv 列出的公告附件，從主站 phys.ncu.test 複製到這裡，路徑不變。

第一次執行時也會清掉上次搬檔留下的副本（已經都在主站，GitHub 歷史紀錄裡也還有）。
清單上的檔案全部核對無誤才會動這個 repo；有任何問題就停止，什麼都不改。"""
import csv, os, shutil, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MAIN = os.environ.get("MAIN_REPO", "https://github.com/ncuphysics1986/phys.ncu.test")
OLD = [*[str(y) for y in range(2014, 2027)], "merge", "files.csv", "report.csv", "tidy_files.py"]
LIMIT = 950_000_000


def say(text):
    print(text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(text + "\n\n")


def stop(text):
    say("**已停止，沒有任何改變。** " + text)
    sys.exit(1)


src = Path(tempfile.mkdtemp()) / "main"
subprocess.run(["git", "clone", "-q", "--depth", "1", MAIN, str(src)], check=True)
rows = [r["path"] for r in csv.DictReader(open(ROOT / "archive.csv", encoding="utf-8-sig"))]
bad = [p for p in rows if not p.startswith("files/news/attachments/") or ".." in p.split("/") or not ((src / p).is_file() or (ROOT / p).is_file())]
if bad:
    stop(f"有 {len(bad)} 個檔案在主站找不到，例如 {bad[0]}")
if sum((src / p).stat().st_size for p in rows if (src / p).is_file()) > LIMIT:
    stop("檔案太大，超過 1 GB 上限。")
for p in rows:
    if (src / p).is_file():
        (ROOT / p).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src / p, ROOT / p)
for n in OLD:
    p = ROOT / n
    if p.is_dir():
        shutil.rmtree(p)
    elif p.exists():
        p.unlink()
total = sum(p.stat().st_size for p in ROOT.rglob("*") if p.is_file() and ".git" not in p.relative_to(ROOT).parts)
say(f"封存區現在有 **{len(rows)}** 個附件，共 {total / 1e6:.0f} MB。")
