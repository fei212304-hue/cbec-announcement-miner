# -*- coding: utf-8 -*-
"""
05_merge_to_panel.py —— 第 5 步：把文本识别结果并进公司-年度面板

输入（都能通过参数指定；默认读仓库的 data/out 目录）：
  04_firm_cbec_strict.csv   严格版首披年份（主口径）
  04_firm_cbec_loose.csv    宽松版首披年份（稳健性/候选池）
  meta_raw.csv              算 lnfreq（当年提及关键词的公告篇数）
  面板文件                   含 stkcd 和 年份 两列的 dta 或 csv（你自己已有的面板）
输出（写到 --out；后缀 .csv 写 csv，后缀 .dta 写 Stata）：
  合并后的面板 + 一份描述统计 txt（--summary）

新增变量：
  CBEC_first_year / CBEC_date / CBEC_title / CBEC_evidence （严格口径）
  CBEC          = 首次披露当年及以后 = 1（严格口径）
  CBEC_loose    = 同上（宽松口径，稳健性用）
  CBEC_ann_count= 公司当年“提到跨境电商/跨境电子商务”的公告篇数
  lnfreq        = ln(1 + CBEC_ann_count)（对应论文“替换自变量=词频强度”）

怎么跑：
  python pipeline/05_merge_to_panel.py --panel data/panel.dta --out out/panel_cbec.dta
  # 用仓库自带的示例数据跑：
  python pipeline/05_merge_to_panel.py --panel example/panel.csv --meta example/meta_raw.csv \
      --strict example/out/04_firm_cbec_strict.csv --loose example/out/04_firm_cbec_loose.csv \
      --out example/out/example_panel_cbec.csv --summary example/out/example_merge_summary.txt
"""
import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path(__file__).resolve().parent.parent


def read_table(path: Path):
    suffix = path.suffix.lower()
    if suffix == ".csv":
        return pd.read_csv(path)
    return pd.read_stata(path, convert_categoricals=False)


def prep(f, prefix):
    f = f.copy()
    # 联合公告的 secCode 可能是 “000667,112012”，只取第一家（此类公告占比极小）
    f["stkcd"] = f["secCode"].astype(str).str.split(",").str[0].astype(int)
    f = f.sort_values("date").drop_duplicates("stkcd", keep="first")
    f = f[["stkcd", "first_year", "date", "announcementTitle", "evidence"]].rename(columns={
        "first_year": f"{prefix}first_year", "date": f"{prefix}date",
        "announcementTitle": f"{prefix}title", "evidence": f"{prefix}evidence"})
    return f


def main():
    ap = argparse.ArgumentParser(description="把文本识别得到的 CBEC 变量并入公司-年度面板")
    ap.add_argument("--panel", required=True, help="已有面板，.dta 或 .csv，须含 stkcd 与 年份 列")
    ap.add_argument("--meta", default=str(ROOT / "data" / "meta_raw.csv"))
    ap.add_argument("--strict", default=str(ROOT / "out" / "04_firm_cbec_strict.csv"))
    ap.add_argument("--loose", default=str(ROOT / "out" / "04_firm_cbec_loose.csv"))
    ap.add_argument("--out", default=str(ROOT / "out" / "panel_cbec.dta"), help="输出面板（.csv 或 .dta）")
    ap.add_argument("--summary", default=str(ROOT / "out" / "05_merge_summary.txt"))
    args = ap.parse_args()

    panel = read_table(Path(args.panel))
    panel["stkcd"] = panel["stkcd"].astype(int)
    strict = pd.read_csv(args.strict, dtype={"secCode": str})
    loose = pd.read_csv(args.loose, dtype={"secCode": str})

    s = prep(strict, "CBEC_")
    l = prep(loose, "CBECL_")

    meta = pd.read_csv(args.meta, dtype={"secCode": str})
    meta["stkcd"] = meta["secCode"].str.split(",").str[0].astype(int)
    # 多家公司联合发布的同一公告会被重复计入，这里只统计“篇数”，按 announcementId 去重
    meta = meta.drop_duplicates(["stkcd", "announcementId"])
    cnt = meta.groupby(["stkcd", "year"]).size().reset_index(name="CBEC_ann_count").rename(columns={"year": "年份"})

    df = panel.merge(s, on="stkcd", how="left").merge(l, on="stkcd", how="left").merge(cnt, on=["stkcd", "年份"], how="left")
    df["CBEC_ann_count"] = df["CBEC_ann_count"].fillna(0).astype(int)
    df["lnfreq"] = np.log1p(df["CBEC_ann_count"]).astype("float32")
    df["CBEC_first_year"] = df["CBEC_first_year"].fillna(0).astype(int)
    df["CBECL_first_year"] = df["CBECL_first_year"].fillna(0).astype(int)
    yr = df["年份"].astype(int)
    df["CBEC"] = ((df["CBEC_first_year"] > 0) & (yr >= df["CBEC_first_year"])).astype(int)
    df["CBEC_loose"] = ((df["CBECL_first_year"] > 0) & (yr >= df["CBECL_first_year"])).astype(int)

    for c in ["CBEC_date", "CBEC_title", "CBEC_evidence", "CBECL_date", "CBECL_title", "CBECL_evidence"]:
        df[c] = df[c].fillna("").astype(str).str.replace("\n", " ", regex=False).str.slice(0, 200)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.suffix.lower() == ".csv":
        df.to_csv(out, index=False, encoding="utf-8-sig")
    else:
        df.to_stata(out, write_index=False, version=118)
    print("已输出:", out, df.shape)

    lines = []

    def P(*a):
        s_ = " ".join(str(x) for x in a)
        print(s_)
        lines.append(s_)

    P("【严格口径】识别公司:", int((strict["first_year"] > 0).sum()), "家 | CBEC=1 观测:", int(df["CBEC"].sum()),
      f"| 占比 {df['CBEC'].mean()*100:.2f}%")
    P("【宽松口径】识别公司:", int((loose["first_year"] > 0).sum()), "家 | CBEC_loose=1 观测:", int(df["CBEC_loose"].sum()),
      f"| 占比 {df['CBEC_loose'].mean()*100:.2f}%")
    P("识别公司在面板内:", int(s["stkcd"].isin(df["stkcd"]).sum()), "/", len(s))
    cols = [c for c in ["CBEC", "CBEC_loose", "CBEC_ann_count", "lnfreq"] if c in df.columns]
    P("\n[新变量均值]")
    P(df[cols].mean().round(4).to_string())
    if "Treat_CBEC" in df.columns:
        f = df.groupby("stkcd").agg(CBEC=("CBEC", "max"), CBEC_loose=("CBEC_loose", "max"), Treat=("Treat_CBEC", "max"))
        P("\n[企业层面交叉表: 综试区城市 × 开展跨境电商(严格)]")
        P(pd.crosstab(f["Treat"], f["CBEC"]).to_string())
    P("\n[CBEC 按年份]")
    P(df.groupby("年份")[["CBEC", "CBEC_loose"]].agg(["mean", "sum"]).round(3).to_string())

    sp = Path(args.summary)
    sp.parent.mkdir(parents=True, exist_ok=True)
    sp.write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    main()
