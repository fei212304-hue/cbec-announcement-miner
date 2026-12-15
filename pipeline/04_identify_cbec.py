# -*- coding: utf-8 -*-
"""
04_identify_cbec.py —— 第 4 步：文本过滤，找出“首次披露开展跨境电商业务”的公司-年份

这是对杨胜刚(2023)第 6-7 页“跨境电商业务识别策略”的代码化，做两档判定：

  【严格版 strict】—— 要求句子/分句里同时出现“公司/子公司”+“开展/从事/经营/设立/收购…”+“跨境电商”，
      且不含否定词、地址（住所/注册地/号楼/产业园）、论坛/补贴/新闻、拟/计划/传闻 等噪音
      → 精确率高、召回率低（宁可漏，不可错）
  【宽松版 loose】—— 只要句子含主词、无否定词，且句中有公司主语+动作词
      → 召回高、误判多（适合当“待人工复核候选池”）

  两档都按“每家公司取最早一篇通过判定的公告 → 该公告年份 = 首次披露年份”。

输出（写到 --out-dir）：
  04_doc_flags.csv             每篇公告的两档判定 + 证据句（可人工抽查）
  04_firm_cbec_strict.csv      严格版首披年份（推荐用于回归）
  04_firm_cbec_loose.csv       宽松版首披年份
  04_evidence_preview.txt      两档各前 30 家的证据句

怎么跑：
  python pipeline/04_identify_cbec.py
  # 用仓库自带的示例数据跑（不联网）：
  python pipeline/04_identify_cbec.py --selected example/selected.csv --text-dir example/text --out-dir example/out
"""
import argparse
import re
import sys
from pathlib import Path

import pandas as pd

sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path(__file__).resolve().parent.parent

MAIN_WORDS = ["跨境电商", "跨境电子商务"]
DICT = {
    "物流": ["跨境直邮", "保税仓储", "跨境物流", "货物跟踪可视化", "跨境转运", "跨境专线", "海外仓", "保税仓", "中心仓", "国际快递"],
    "平台": ["自建站", "独立站", "三方站", "跨境电商", "跨境电子商务"],
    "监管": ["跨境电商零售出口", "跨境电商企业对企业直接出口", "跨境电商出口海外仓", "网购保税出口", "退货中心仓"],
    "支付": ["跨境外汇支付", "跨境电子支付", "全球收单", "金融网关"],
}
DICT_OTHER = sorted({w for v in DICT.values() for w in v} - set(MAIN_WORDS))

# ---------- 宽松版用词表 ----------
NEG = ["不涉及", "未涉及", "未开展", "尚未开展", "尚未", "暂未", "暂不", "暂无", "不存在", "并未",
       "未从事", "不从事", "未参与", "不参与", "未布局", "未投资", "未设立", "未运营", "未产生",
       "未形成", "不包含", "无关", "不适用", "未销售", "没有", "无任何", "不构成", "不属于", "未规划", "并非"]
SOFT = ["拟", "计划", "意向", "关注到", "传闻", "媒体报道", "可行性研究", "论证", "调研", "洽谈", "沟通"]
SUBJ = ["公司", "本公司", "集团", "子公司", "发行人", "企业"]
ACT_W = ["开展", "从事", "经营", "运营", "销售", "布局", "设立", "投资", "收购", "合作", "上线",
         "拓展", "搭建", "建设", "提供", "出口", "业务"]

# ---------- 严格版正则 ----------
KW = r"跨境(?:电商|电子商务)"
SUBJ_RE = r"(?:本?公司|本?集团|子公司|全资子公司|控股子公司|企业|发行人)"
ACT_RE = r"(?:开展|从事|经营|运营|销售|布局|设立|投资|收购|增资|参股|合作|上线|拓展|开拓|搭建|建设|提供|推进|发展|打造|成立|新设|组建)"
BADCTX = ["住所", "地址", "注册地", "位于", "坐落", "号楼", "产业园", "工业园", "园区", "论坛", "峰会", "会议",
          "补助", "补贴", "奖励", "报道", "传闻", "关注到", "政策", "新闻"]
STRICT_RULES = [
    re.compile(SUBJ_RE + r".{0,25}?" + ACT_RE + r".{0,30}?" + KW),
    re.compile(KW + r".{0,12}?(?:业务|平台|板块|领域|相关业务).{0,20}?" + SUBJ_RE + r".{0,15}?" + ACT_RE),
    re.compile(SUBJ_RE + r".{0,25}?(?:主营|主营业务|经营范围|业务包括|业务涵盖|业务涉及|业务为).{0,25}?" + KW),
    re.compile(SUBJ_RE + r".{0,25}?" + KW + r".{0,10}?(?:业务|平台|板块|领域)"),
    re.compile(r"(?:设立|成立|投资|收购|增资|参股|新设|组建|上线|运营).{0,25}?" + KW + r".{0,10}?(?:公司|平台|站点|独立站)"),
]
CLAUSE_SPLIT = re.compile(r"[，,。；;：:！？!?（）()]")
SENT_SPLIT = re.compile(r"(?<=[。！？!?；;])")


def analyze(text: str):
    # PDF 抽出来的中文常被换行/空格切断（如“跨境电商物\n流”），先去掉全部空白
    text = re.sub(r"\s+", "", text)
    sents = [s for s in SENT_SPLIT.split(text) if s]
    main_sents = [s for s in sents if ("跨境电商" in s or "跨境电子商务" in s)]

    loose_ev, strict_ev = "", ""
    n_neg = n_soft = 0
    for s in main_sents:
        if any(w in s for w in NEG):
            n_neg += 1
            continue
        if any(w in s for w in SOFT):
            n_soft += 1
            continue
        if not loose_ev and any(w in s for w in SUBJ) and any(w in s for w in ACT_W):
            loose_ev = s[:300]
        if not strict_ev:
            for c in CLAUSE_SPLIT.split(s):
                if not re.search(KW, c):
                    continue
                if any(w in c for w in BADCTX) or any(w in c for w in SOFT) or any(w in c for w in NEG):
                    continue
                if any(r.search(c) for r in STRICT_RULES):
                    strict_ev = c[:200]
                    break

    other_hits = {w: text.count(w) for w in DICT_OTHER if text.count(w) > 0}
    return {
        "hits_main": sum(text.count(w) for w in MAIN_WORDS),
        "n_sent_main": len(main_sents),
        "n_neg": n_neg, "n_soft": n_soft,
        "dict_other_kinds": len(other_hits),
        "pass_loose": int(bool(loose_ev)),
        "pass_strict": int(bool(strict_ev)),
        "evidence_loose": loose_ev,
        "evidence_strict": strict_ev,
    }


def main():
    ap = argparse.ArgumentParser(description="文本过滤：两档判定 + 每家公司首次披露年份")
    ap.add_argument("--selected", default=str(ROOT / "out" / "03_selected.csv"), help="第 3 步产出的公告清单")
    ap.add_argument("--text-dir", default=str(ROOT / "data" / "text"), help="公告纯文本目录")
    ap.add_argument("--out-dir", default=str(ROOT / "out"), help="输出目录")
    args = ap.parse_args()

    txt_dir = Path(args.text_dir)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    sel = pd.read_csv(args.selected, dtype={"secCode": str, "announcementId": str})
    if "status" in sel.columns:
        sel = sel[sel["status"] == "ok"].copy()

    rows = []
    for r in sel.itertuples(index=False):
        f = txt_dir / r.secCode / f"{r.date}_{r.announcementId}.txt"
        if not f.exists():
            print("缺文本，跳过:", f)
            continue
        a = analyze(f.read_text(encoding="utf-8", errors="ignore"))
        a.update({"secCode": r.secCode, "secName": r.secName, "date": r.date,
                  "announcementId": r.announcementId, "announcementTitle": r.announcementTitle})
        rows.append(a)

    doc = pd.DataFrame(rows).sort_values(["secCode", "date", "announcementId"]).reset_index(drop=True)
    doc.to_csv(out_dir / "04_doc_flags.csv", index=False, encoding="utf-8-sig")
    print(f"已分析公告 {len(doc)} 篇 | 严格通过 {int(doc.pass_strict.sum())} | 宽松通过 {int(doc.pass_loose.sum())}")

    lines, out_lines = [], []
    for tag, col in (("strict", "pass_strict"), ("loose", "pass_loose")):
        passed = doc[doc[col] == 1].groupby("secCode", sort=True).first().reset_index()
        passed["first_year"] = passed["date"].str[:4].astype(int)
        out = passed[["secCode", "secName", "first_year", "date", "announcementTitle",
                      "evidence_" + tag, "hits_main", "dict_other_kinds"]].rename(
            columns={"evidence_" + tag: "evidence"})
        out.to_csv(out_dir / f"04_firm_cbec_{tag}.csv", index=False, encoding="utf-8-sig")
        s = f"[{tag}] 识别公司 {len(out)} 家 / 有业务类公告公司 {doc['secCode'].nunique()} 家\n"
        s += out["first_year"].value_counts().sort_index().to_string() + "\n"
        print("\n" + s)
        lines.append(s)
        for rr in out.head(30).itertuples(index=False):
            out_lines.append(f"{rr.secCode} {rr.secName} | {rr.date} | {rr.announcementTitle[:42]}\n    证据: {rr.evidence}")

    (out_dir / "04_identify_summary.txt").write_text("\n".join(lines), encoding="utf-8")
    (out_dir / "04_evidence_preview.txt").write_text("\n".join(out_lines), encoding="utf-8")
    print("已写入", out_dir / "04_identify_summary.txt", "与", out_dir / "04_evidence_preview.txt")


if __name__ == "__main__":
    main()
