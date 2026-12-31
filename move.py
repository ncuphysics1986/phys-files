"""把舊系網（www.phy.ncu.edu.tw）的附件和圖片抓進這個資料庫。
依 files.csv 逐一下載、檢查，結果寫到 report.csv。可以重複執行：已經抓好的會略過，只補沒成功的。
只用 Python 內建功能，不需要安裝任何東西。"""
import concurrent.futures as cf
import csv, hashlib, os, re, ssl, sys, time, urllib.error, urllib.parse, urllib.request

BASES = os.environ.get("OLD_SITE", "https://www.phy.ncu.edu.tw http://www.phy.ncu.edu.tw").split()
GOOD = []   # 第一個連得上的網址開頭（https 或 http），之後都用它
ROOT = os.path.dirname(os.path.abspath(__file__))
MAX_FILE, MAX_TOTAL = 95_000_000, 950_000_000   # GitHub 單檔上限 100 MB、發布站上限 1 GB
WAIT = float(os.environ.get("RETRY_WAIT", "5"))
BUDGET = float(os.environ.get("TIME_LIMIT", "6000"))   # 最多抓 100 分鐘，留時間把抓到的存起來

MAGIC = {
    "pdf": [b"%PDF"], "jpg": [b"\xff\xd8"], "jpeg": [b"\xff\xd8"], "png": [b"\x89PNG"], "gif": [b"GIF8"],
    "bmp": [b"BM"], "webp": [b"RIFF"], "rar": [b"Rar!"],
    "doc": [b"\xd0\xcf\x11\xe0", b"PK", b"{\\rtf"], "xls": [b"\xd0\xcf\x11\xe0", b"PK"],
    "docx": [b"PK", b"\xd0\xcf\x11\xe0"], "xlsx": [b"PK", b"\xd0\xcf\x11\xe0"], "odt": [b"PK"], "ods": [b"PK"],
}
IMAGES = {"jpg", "jpeg", "png", "gif", "bmp", "webp", "avif"}


def check(data, ext):
    """回傳問題說明；空字串代表檔案看起來正常。"""
    if not data:
        return "空檔案"
    head = data[:1024].lstrip()
    if re.match(rb"(?i)<!doctype html|<html|<\?php", head):
        return "舊站回的是網頁，不是檔案"
    sig = MAGIC.get(ext)
    if sig and not any(data.startswith(s) for s in sig):
        if ext == "pdf" and b"%PDF" in data[:1024]:
            return ""
        if ext in IMAGES and any(data.startswith(s) for e in IMAGES for s in MAGIC.get(e, [])):
            return ""      # 副檔名和實際圖片格式不同，瀏覽器仍能顯示
        return "內容和副檔名不符"
    return ""


def get(path):
    """下載一個網址路徑，回傳 (內容, 問題, 檔名標頭)。"""
    why = ""
    for base in GOOD or BASES:
        for turn in range(3):
            try:
                req = urllib.request.Request(base + path, headers={"User-Agent": "NCU-Physics-website-migration"})
                with urllib.request.urlopen(req, timeout=30) as r:
                    size = int(r.headers.get("Content-Length") or 0)
                    if size > MAX_FILE:
                        return b"", f"檔案太大（{size / 1e6:.0f} MB）", ""
                    data = r.read()
                    if size and len(data) != size:
                        raise OSError("下載不完整")
                    GOOD or GOOD.append(base)
                    return data, "", r.headers.get("Content-Disposition") or ""
            except urllib.error.HTTPError as e:
                why = f"舊站回覆 {e.code}"
                if e.code in (404, 410):
                    GOOD or GOOD.append(base)
                    return b"", why, ""
                if e.code in (401, 403):
                    break                      # 被拒絕就不再重試
            except Exception as e:             # 連線問題：等一下再試
                reason = getattr(e, "reason", e)
                why = f"連不上：{reason}"
                if isinstance(reason, ssl.SSLCertVerificationError):
                    break                      # 憑證問題重試也沒用，換下一種連線方式
            time.sleep(WAIT * (turn + 1))
    return b"", why, ""


def ext_of(name):
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def one(row):
    path, kind = row["path"], row["kind"]
    dst = os.path.join(ROOT, *path.split("/"))
    note = ""
    if kind == "file":
        ext = ext_of(path)
        if os.path.isfile(dst):
            data = open(dst, "rb").read()
            if not check(data, ext):
                return path, path, "已有", len(data), hashlib.sha256(data).hexdigest(), ""
        data, why, _ = get("/wp-content/uploads/" + urllib.parse.quote(path))
        why = why or check(data, ext)
        big = re.sub(r"-\d+x\d+(?=\.\w+$)", "", path)
        if why and big != path:                # 縮圖不在了，改抓原圖
            data, why2, _ = get("/wp-content/uploads/" + urllib.parse.quote(big))
            why2 = why2 or check(data, ext)
            if not why2:
                why, note = "", "縮圖已不在，改用原圖"
        out = path
    else:                                      # 更早期網站的下載連結：fetch.php?pk=編號
        old = [f for f in os.listdir(os.path.dirname(dst))] if os.path.isdir(os.path.dirname(dst)) else []
        same = [f for f in old if f.rsplit(".", 1)[0] == os.path.basename(path)]
        if same:
            out = path.rsplit("/", 1)[0] + "/" + same[0]
            data = open(os.path.join(ROOT, *out.split("/")), "rb").read()
            return path, out, "已有", len(data), hashlib.sha256(data).hexdigest(), ""
        data, why, cd = get(row["url"])
        ext = next((e for e in ("pdf", "jpg", "png", "gif", "rar") if any(data.startswith(s) for s in MAGIC[e])), "")
        if not ext:
            m = re.search(r"filename\*?=[^;]*\.(\w{2,4})\"?", cd)
            ext = m.group(1).lower() if m else ""
        why = why or check(data, ext) or ("" if ext else "看不出檔案格式")
        out = f"{path}.{ext}"
        dst = os.path.join(ROOT, *out.split("/"))
    if why:
        return path, "", "失敗", 0, "", why
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    with open(dst + ".part", "wb") as f:
        f.write(data)
    os.replace(dst + ".part", dst)
    return path, out, "完成", len(data), hashlib.sha256(data).hexdigest(), note


def main():
    rows = list(csv.DictReader(open(os.path.join(ROOT, "files.csv"), encoding="utf-8-sig")))
    limit = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() and int(sys.argv[1]) else len(rows)
    rows = rows[::max(1, len(rows) // limit)][:limit]      # 試跑時從各年份平均挑
    start = time.time()
    probe = one(rows[0])
    if probe[2] == "失敗" and probe[5].startswith(("連不上", "舊站回覆 403", "舊站回覆 401")):
        print("連不到舊系網，先停下來：", probe[5]); summary(f"**連不到舊系網，沒有抓任何檔案。**\n\n原因：{probe[5]}"); return 1
    out, total, stop = [probe], probe[3], ""
    with cf.ThreadPoolExecutor(4) as pool:
        for i in range(1, len(rows), 40):
            if total > MAX_TOTAL:
                stop = "空間快到 1 GB 上限，提早停止。"; break
            if time.time() - start > BUDGET:
                stop = "跑得比預期久，先把抓到的存起來。再執行一次，會從沒抓到的接著抓。"; break
            batch = list(pool.map(one, rows[i:i + 40]))
            out += batch; total += sum(r[3] for r in batch)
            real = [r for r in batch if not r[0].startswith("legacy/")]
            if len(real) > 5 and all(r[2] == "失敗" and not r[5].startswith(("舊站回覆 404", "舊站回覆 410")) for r in real):
                stop = "舊站中途連不上或擋住連線，提早停止。過一陣子再執行一次，會從沒抓到的接著抓。"; break
            print(f"{len(out)}/{len(rows)}　{total / 1e6:.0f} MB", flush=True)
    open(os.path.join(ROOT, ".nojekyll"), "w").close()
    with open(os.path.join(ROOT, "report.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f); w.writerow(["path", "saved_as", "status", "bytes", "sha256", "note"]); w.writerows(out)
    bad = [r for r in out if r[2] == "失敗"]
    text = f"**{len(out) - len(bad)} 個成功，{len(bad)} 個失敗**，共 {total / 1e6:.0f} MB（清單 {len(rows)} 個）{"，使用 http 連線" if GOOD and GOOD[0].startswith("http:") else ""}"
    if stop:
        text += f"\n\n**{stop}**"
    if bad:
        text += "\n\n沒抓到的（完整結果在 report.csv）：\n\n" + "\n".join(f"- `{r[0]}`：{r[5]}" for r in bad[:100])
    summary(text); print(text)
    return 0


def summary(text):
    p = os.environ.get("GITHUB_STEP_SUMMARY")
    if p:
        with open(p, "a", encoding="utf-8") as f:
            f.write(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
