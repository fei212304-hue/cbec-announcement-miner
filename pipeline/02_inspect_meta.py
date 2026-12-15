# -*- coding: utf-8 -*-
"""
02_inspect_meta.py —— 第 2 步：摸清元数据的“长相”，决定要下载哪些正文

输出（打印到屏幕 + out/02_meta_summary.txt）：
  1) 公告总数、公司数、年份分布
  2) 每家公司被命中的公告篇数分布（决定下载量）
  3) 标题“噪音类”占比（异常波动/问询/年报等）
  4) 每家公司“最早的几篇命中公告”长什么样（预览 20 家）

本脚本不改任何数据，只读 meta csv。

怎么跑：
  python pipeline/02_inspect_meta.py
  python pipeline/02_inspect_meta.py --meta data/meta_raw.csv --out out/02_meta_summary.txt
"""
import argparse
import sys
from pathlib import Path

import pandas as pd

sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path(__file__).resolve().parent.parent


def main():
    ap = argparse.ArgumentParser(description="查看公告元数据的分布，决定下载策略")
    ap.add_argument("--meta", default=str(ROOT / "data" / "meta_raw.csv"))
    ap.add_argument("--out", default=str(ROOT / "out" / "02_meta_summary.txt"))
    args = ap.parse_args()

    df = pd.read_csv(args.meta, dtype={"secCode": str})
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df = df.sort_values(["secCode", "date"]).reset_index(drop=True)

    lines = []

    def P(*a):
        s = " ".join(str(x) for x in a)
        print(s)
        lines.append(s)

    P("总公告数:", len(df), "| 公司数:", df["secCode"].nunique(),
      "| 年份范围:", int(df["year"].min()), "-", int(df["year"].max()))
    P("\n[每年公告数]")
    P(df.groupby("year").size().to_string())

    cnt = df.groupby("secCode").size()
    P("\n[每家公司命中公告篇数分布]")
    P(cnt.describe().to_string())
    P("篇数分位:", cnt.quantile([.5, .75, .9, .95, .99]).round(1).to_dict())
    P("偏多公司 top10:", cnt.sort_values(ascending=False).head(10).to_dict())

    NOISE = ["异常波动", "问询", "关注函", "澄清", "更正", "补充", "法律意见", "审计报告",
             "年度报告", "半年度报告", "季度报告", "摘要", "业绩预告", "业绩快报", "减持", "质押",
             "股东大会", "股票期权", "限制性股票", "募集资金", "保荐", "独立董事", "监事会", "董事会决议",
             "提示性公告", "风险提示", "停牌", "复牌", "核查", "说明"]
    title = df["announcementTitle"].fillna("")
    noise_mask = title.apply(lambda t: any(w in t for w in NOISE))
    P("\n[标题噪音类占比]", f"{noise_mask.mean()*100:.1f}%",
      "  (噪音词表:", "、".join(NOISE[:8]), "... )")

    P("\n[每家公司最早的 2 篇命中公告 预览]")
    for code, g in list(df.groupby("secCode"))[:20]:
        P(f"--- {code} {g.iloc[0]['secName']}  共{len(g)}篇")
        for _, r in g.head(2).iterrows():
            P(f"    {r['date'].date()}  {r['announcementTitle'][:50]}")

    P("\n[标题噪音 vs 非噪音 的年份分布]")
    P(pd.crosstab(df["year"], noise_mask.map({True: "噪音标题", False: "业务标题"})).to_string())

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines), encoding="utf-8")
    print("\n已保存:", out)


if __name__ == "__main__":
    main()
