# -*- coding: utf-8 -*-
"""
03_download_text.py —— 第 3 步：每家公司下载“最早的 N 篇”命中公告并转成纯文本

为什么只下“最早 N 篇”，不下全部几万篇：
  - 我们要的是“首次披露开展跨境电商业务”的年份 → 对每家公司，按时间看最早的几篇就够了
  - 全部 PDF 有几十 GB、下几小时；每家公司最早 3 篇只需几千篇，几十分钟
  - 如果最早几篇都没通过第 4 步的过滤（比如只是异常波动公告提到），可以加大 --max-per-firm 重跑

做什么：
  读 data/meta_raw.csv → 剔除例行/程序性标题 → 按公司+日期排序 → 取每家公司最早 N 篇业务类公告
  → 下载 PDF（http://static.cninfo.com.cn/<adjunctUrl>）→ pymupdf 抽文字
  → 文本存 data/text/<secCode>/<date>_<id>.txt（同时保存 .pdf 到 data/pdf/ 方便复核）
  → 记录状态 out/03_selected.csv（status: ok / scanned_no_text / fail）

怎么跑：
  python pipeline/03_download_text.py                        # 默认每家公司最早 3 篇，2007-2024
  python pipeline/03_download_text.py --max-per-firm 5
  python pipeline/03_download_text.py --max-per-firm 1 --year-from 2014 --year-to 2024
"""
import argparse
import sys
import time
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import pandas as pd
import requests

sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path(__file__).resolve().parent.parent

BASE = "http://static.cninfo.com.cn/"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36",
    "Referer": "http://www.cninfo.com.cn/",
}

print_lock = threading.Lock()
counter = {"ok": 0, "scanned": 0, "fail": 0, "skip": 0}

# 例行/程序性公告的标题词：这类公告里提到“跨境电商”多半是行业分析、模板套话或别人家的事，
# 不是“本公司开展了跨境电商业务”的直接证据 → 不作为首披候选。
# （定期报告也不作候选：年报滞后披露，且文字里“行业综述”很多，误判率高）
EXCLUDE_TITLE = [
    "异常波动", "问询", "关注函", "澄清", "更正", "补充", "法律意见", "审计报告",
    "年度报告", "半年度报告", "季度报告", "摘要", "业绩预告", "业绩快报", "减持", "质押",
    "股东大会", "股票期权", "限制性股票", "募集资金", "保荐", "独立董事", "监事会",
    "董事会决议", "提示性公告", "风险提示", "停牌", "复牌", "核查", "说明", "独立财务顾问",
    "资产评估", "反馈意见", "审核", "社会责任", "可持续发展", "ESG", "环境、社会",
    "财务报告", "权益变动", "受托管理", "评级", "募集说明书", "发行", "上市公告", "招股",
]


def is_routine(title: str) -> bool:
    return any(w in title for w in EXCLUDE_TITLE)


def fetch_text(row, pdf_dir: Path, txt_dir: Path):
    try:
        import pymupdf as fitz          # pymupdf >= 1.24 的新导入名
    except ImportError:
        import fitz                     # 兼容旧版

    code, aid, date, url = row["secCode"], str(row["announcementId"]), row["date"], row["adjunctUrl"]
    d = txt_dir / code
    d.mkdir(parents=True, exist_ok=True)
    txt_path = d / f"{date}_{aid}.txt"
    if txt_path.exists() and txt_path.stat().st_size > 0:
        with print_lock:
            counter["skip"] += 1
        return ("skip", aid)

    # 1) 下载 PDF
    pdir = pdf_dir / code
    pdir.mkdir(parents=True, exist_ok=True)
    pfile = pdir / f"{date}_{aid}.pdf"
    if not pfile.exists():
        last = None
        for i in range(3):
            try:
                r = requests.get(BASE + url, headers=HEADERS, timeout=60)
                if r.status_code == 200 and r.content[:4] == b"%PDF":
                    pfile.write_bytes(r.content)
                    break
                last = f"HTTP {r.status_code} magic={r.content[:4]}"
            except Exception as e:
                last = repr(e)
            time.sleep(1 + i)
        else:
            with print_lock:
                counter["fail"] += 1
                print("FAIL", code, aid, last, flush=True)
            return ("fail", aid)

    # 2) 抽文字
    try:
        doc = fitz.open(str(pfile))
        parts = [page.get_text("text") for page in doc]
        doc.close()
        text = "\n".join(parts).strip()
    except Exception as e:
        with print_lock:
            counter["fail"] += 1
            print("PDFERR", code, aid, repr(e), flush=True)
        return ("fail", aid)

    if len(text) < 200:
        # 扫描件（图片型 PDF）没有可提取文字 → 标记，不参与词典过滤
        txt_path.write_text("", encoding="utf-8")
        with print_lock:
            counter["scanned"] += 1
        return ("scanned", aid)

    txt_path.write_text(text, encoding="utf-8")
    with print_lock:
        counter["ok"] += 1
    return ("ok", aid)


def main():
    ap = argparse.ArgumentParser(description="下载每家公司最早的 N 篇业务类公告并抽取文本")
    ap.add_argument("--meta", default=str(ROOT / "data" / "meta_raw.csv"))
    ap.add_argument("--data-dir", default=str(ROOT / "data"), help="PDF 与文本的存放根目录")
    ap.add_argument("--out", default=str(ROOT / "out" / "03_selected.csv"))
    ap.add_argument("--max-per-firm", type=int, default=3)
    ap.add_argument("--year-from", type=int, default=2007)
    ap.add_argument("--year-to", type=int, default=2024)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--limit", type=int, default=0, help="只处理前 N 篇（调试用）")
    args = ap.parse_args()

    data_dir = Path(args.data_dir)
    pdf_dir = data_dir / "pdf"
    txt_dir = data_dir / "text"
    pdf_dir.mkdir(parents=True, exist_ok=True)
    txt_dir.mkdir(parents=True, exist_ok=True)

    df = pd.read_csv(args.meta, dtype={"secCode": str, "announcementId": str})
    df["date"] = pd.to_datetime(df["date"], errors="coerce").dt.strftime("%Y-%m-%d")
    df["announcementId"] = df["announcementId"].astype(str)
    df = df[df["year"].between(args.year_from, args.year_to)].copy()
    df = df.sort_values(["secCode", "date", "announcementId"]).drop_duplicates("announcementId")

    # 去掉例行/程序性标题，只留“业务类公告”当首披候选
    df["routine"] = df["announcementTitle"].fillna("").map(is_routine)
    core = df[~df["routine"]].copy()
    print(f"全部命中公告 {len(df)} 篇 | 公司 {df['secCode'].nunique()} 家")
    print(f"业务类（非例行标题）公告 {len(core)} 篇 | 公司 {core['secCode'].nunique()} 家")

    # 每家公司最早 N 篇业务类公告
    core["_rank"] = core.groupby("secCode").cumcount() + 1
    sel = core[core["_rank"] <= args.max_per_firm].copy()
    if args.limit:
        sel = sel.head(args.limit)
    print(f"待下载: {len(sel)} 篇 | 公司数: {sel['secCode'].nunique()} | 每公司最早 {args.max_per_firm} 篇")

    rows_out = []
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(fetch_text, r, pdf_dir, txt_dir): r for r in sel.to_dict("records")}
        done = 0
        for fu in as_completed(futs):
            r = futs[fu]
            try:
                status, _ = fu.result()
            except Exception as e:
                status = "fail"
                print("ERR", r["secCode"], r["announcementId"], repr(e), flush=True)
            rows_out.append({**{k: r[k] for k in ("secCode", "secName", "date", "announcementId",
                                                   "announcementTitle", "adjunctUrl")},
                             "status": status})
            done += 1
            if done % 100 == 0:
                print(f"进度 {done}/{len(sel)} {dict(counter)}", flush=True)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows_out).to_csv(out, index=False, encoding="utf-8-sig")
    print("完成:", dict(counter), "->", out)


if __name__ == "__main__":
    main()
