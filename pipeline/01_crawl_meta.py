# -*- coding: utf-8 -*-
"""
01_crawl_meta.py —— 第 1 步：按关键词抓“公告元数据”（不下载正文）

做什么：
  用巨潮资讯网(cninfo)的“全文检索”接口，按 2 个主关键词 × 每年，
  把命中公告的“目录信息”（代码/简称/标题/日期/PDF地址）翻页抓下来。
  对应杨胜刚(2023)的第一步“筛出全文中含有跨境电商/跨境电子商务的所有公告”。

为什么按年查询：
  接口单次查询最多翻若干页，按年拆开每一年总数都不大（几百到两千多条），
  一年一个文件，断了还能接着跑（data/meta/<关键词>_<年份>.csv 存在就跳过）。

怎么跑（在仓库根目录下）：
  python pipeline/01_crawl_meta.py
  python pipeline/01_crawl_meta.py --keywords "跨境电商,跨境电子商务" --year-from 2007 --year-to 2024
  跑完输出 data/meta_raw.csv（去重后）
"""
import argparse
import csv
import re
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent

URL = "http://www.cninfo.com.cn/new/fulltextSearch/full"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36",
    "Accept": "*/*",
    "X-Requested-With": "XMLHttpRequest",
    "Referer": "http://www.cninfo.com.cn/new/fulltextSearch",
}
PAGE_SIZE = 100
SLEEP = 0.25

FIELDS = ["keyword", "year", "secCode", "secName", "announcementTitle", "date",
          "announcementId", "adjunctUrl", "adjunctSize", "announcementType"]

TAG = re.compile(r"<[^>]+>")


def fetch_page(sess, kw, year, page_num, retry=4):
    params = {
        "searchkey": kw, "sdate": f"{year}-01-01", "edate": f"{year}-12-31",
        "isfulltext": "true", "sortName": "", "sortType": "",
        "pageNum": page_num, "pageSize": PAGE_SIZE,
        "type": "", "category": "", "trade": "", "column": "",
        "tabName": "fulltext",
    }
    last = None
    for i in range(retry):
        try:
            r = sess.post(URL, data=params, timeout=30)
            if r.status_code == 200:
                return r.json()
            last = f"HTTP {r.status_code}"
        except Exception as e:
            last = repr(e)
        time.sleep(1.5 * (i + 1))
    raise RuntimeError(f"{kw} {year} p{page_num}: {last}")


def crawl_one(sess, kw, year, meta_dir):
    out_csv = meta_dir / f"{kw}_{year}.csv"
    if out_csv.exists():
        n = sum(1 for _ in open(out_csv, encoding="utf-8-sig")) - 1
        print(f"[skip] {kw} {year}: 已有 {n} 条")
        return n

    j = fetch_page(sess, kw, year, 1)
    total = int(j.get("totalRecordNum") or 0)
    if total == 0:
        out_csv.write_text(",".join(FIELDS) + "\n", encoding="utf-8-sig")
        print(f"[done] {kw} {year}: total=0")
        return 0

    pages = (total + PAGE_SIZE - 1) // PAGE_SIZE
    rows, seen = [], set()
    for p in range(1, pages + 1):
        jj = j if p == 1 else fetch_page(sess, kw, year, p)
        anns = jj.get("announcements") or []
        if not anns:
            break
        for a in anns:
            aid = a.get("announcementId")
            if aid in seen:
                continue
            seen.add(aid)
            ts = a.get("announcementTime")
            date = time.strftime("%Y-%m-%d", time.localtime(ts / 1000)) if ts else ""
            rows.append({
                "keyword": kw, "year": year,
                "secCode": a.get("secCode") or "", "secName": TAG.sub("", a.get("secName") or ""),
                "announcementTitle": TAG.sub("", a.get("announcementTitle") or ""),
                "date": date, "announcementId": aid,
                "adjunctUrl": a.get("adjunctUrl") or "",
                "adjunctSize": a.get("adjunctSize") or "",
                "announcementType": a.get("announcementType") or "",
            })
        if p % 5 == 0 or p == pages:
            print(f"  {kw} {year} page {p}/{pages} rows={len(rows)}", flush=True)
        time.sleep(SLEEP)

    with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    print(f"[done] {kw} {year}: total={total} saved={len(rows)}")
    return len(rows)


def main():
    ap = argparse.ArgumentParser(description="抓取巨潮资讯网全文检索命中的公告元数据")
    ap.add_argument("--keywords", default="跨境电商,跨境电子商务", help="主关键词，逗号分隔")
    ap.add_argument("--year-from", type=int, default=2007)
    ap.add_argument("--year-to", type=int, default=2024)
    ap.add_argument("--meta-dir", default=str(ROOT / "data" / "meta"), help="按年分文件存放目录")
    ap.add_argument("--out", default=str(ROOT / "data" / "meta_raw.csv"), help="合并去重后的总表")
    args = ap.parse_args()

    keywords = [k.strip() for k in args.keywords.replace("，", ",").split(",") if k.strip()]
    years = list(range(args.year_from, args.year_to + 1))
    meta_dir = Path(args.meta_dir)
    meta_dir.mkdir(parents=True, exist_ok=True)

    sess = requests.Session()
    sess.headers.update(HEADERS)

    for kw in keywords:
        for y in years:
            try:
                crawl_one(sess, kw, y, meta_dir)
            except Exception as e:
                print(f"[ERROR] {kw} {y}: {e}", flush=True)

    # 合并去重（同一公告可能同时含两个关键词）
    all_rows, seen = [], set()
    for kw in keywords:
        for y in years:
            p = meta_dir / f"{kw}_{y}.csv"
            if not p.exists():
                continue
            with open(p, encoding="utf-8-sig") as f:
                for row in csv.DictReader(f):
                    if row["announcementId"] in seen:
                        continue
                    seen.add(row["announcementId"])
                    all_rows.append(row)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(all_rows)
    print(f"\n合并完成: {len(all_rows)} 条（去重后）-> {out}")


if __name__ == "__main__":
    main()
