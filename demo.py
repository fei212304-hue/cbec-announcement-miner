# -*- coding: utf-8 -*-
"""
demo.py —— 不联网，用仓库自带的 18 篇公告示例把第 4、5 步跑一遍，并核对结果

它做的事：
  1) 用 example/selected.csv + example/text/ 跑 04_identify_cbec.py → example/out/
  2) 用 example/panel.csv 跑 05_merge_to_panel.py → example/out/example_panel_cbec.csv
  3) 把这次跑的“逐篇判定结果”和仓库里预存的 example/expected/04_doc_flags.csv 逐列比对

怎么跑（在仓库根目录）：
  python demo.py
  python demo.py --python D:/path/to/python.exe   # 指定解释器
"""
import argparse
import subprocess
import sys
from pathlib import Path

import pandas as pd

sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path(__file__).resolve().parent
EX = ROOT / "example"
OUT = EX / "out"
CHECK_COLS = ["hits_main", "n_sent_main", "n_neg", "n_soft", "dict_other_kinds",
              "pass_loose", "pass_strict", "evidence_loose", "evidence_strict"]


def run(python, args):
    cmd = [python] + [str(a) for a in args]
    print("$", " ".join(Path(c).name if i == 1 else str(c) for i, c in enumerate(cmd)))
    r = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        print(r.stdout)
        print(r.stderr)
        raise SystemExit(f"命令失败，退出码 {r.returncode}")
    return r.stdout


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--python", default=sys.executable, help="用于运行 pipeline 的 Python 解释器")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)

    out = run(args.python, [ROOT / "pipeline" / "04_identify_cbec.py",
                            "--selected", EX / "selected.csv",
                            "--text-dir", EX / "text",
                            "--out-dir", OUT])
    print(out)

    out2 = run(args.python, [ROOT / "pipeline" / "05_merge_to_panel.py",
                             "--panel", EX / "panel.csv",
                             "--meta", EX / "meta_raw.csv",
                             "--strict", OUT / "04_firm_cbec_strict.csv",
                             "--loose", OUT / "04_firm_cbec_loose.csv",
                             "--out", OUT / "example_panel_cbec.csv",
                             "--summary", OUT / "05_merge_summary.txt"])
    print("\n".join(out2.splitlines()[:8]))

    # ---- 自检：与预存结果比对 ----
    got = pd.read_csv(OUT / "04_doc_flags.csv", dtype={"secCode": str, "announcementId": str})
    exp = pd.read_csv(EX / "expected" / "04_doc_flags.csv", dtype={"secCode": str, "announcementId": str})
    key = ["secCode", "announcementId"]
    a = got.set_index(key)[CHECK_COLS].sort_index().fillna("")
    b = exp.set_index(key)[CHECK_COLS].sort_index().fillna("")
    ok = a.equals(b) and len(got) == len(exp)
    print("\n" + "=" * 56)
    print(f"自检: 本次运行 {len(got)} 篇 / 预存 {len(exp)} 篇 | 严格通过 {int(got.pass_strict.sum())} | 宽松通过 {int(got.pass_loose.sum())}")
    if ok:
        print("结果与 example/expected/04_doc_flags.csv 完全一致 ✓")
    else:
        print("结果与预存不一致 ✗（列:", CHECK_COLS, "）")
        print("不一致的公告:", sorted(set(a.index) ^ set(b.index))[:10] or "同键但值不同")
        raise SystemExit(1)
    print("产出位于 example/out/ ：04_doc_flags.csv / 04_firm_cbec_*.csv / example_panel_cbec.csv")


if __name__ == "__main__":
    main()
