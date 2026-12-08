"""由 docs/timeline.yaml 生成甘特图（PNG + SVG），并校验总时长与回滚缓冲是否满足判据。"""

import os
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import yaml  # noqa: E402
from matplotlib import font_manager  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FONT_CANDIDATES = [
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/simhei.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/System/Library/Fonts/PingFang.ttc",
]


def setup_cjk_font() -> str:
    """挑选本机可用的中文字体，避免甘特图出现方框。"""
    for candidate in FONT_CANDIDATES:
        if os.path.exists(candidate):
            font_manager.fontManager.addfont(candidate)
            family = font_manager.FontProperties(fname=candidate).get_name()
            matplotlib.rcParams["font.sans-serif"] = [family] + matplotlib.rcParams["font.sans-serif"]
            matplotlib.rcParams["axes.unicode_minus"] = False
            return family
    return "DejaVu Sans"
COLORS = {"P0": "#4C78A8", "P1": "#F58518", "P2": "#54A24B", "P3": "#B279A2"}


def minutes(text: str) -> int:
    hour, minute = text.split(":")[:2]
    return int(hour) * 60 + int(minute)


def main() -> int:
    with open(os.path.join(ROOT, "docs", "timeline.yaml"), encoding="utf-8") as handle:
        doc = yaml.safe_load(handle)
    family = setup_cjk_font()
    window, buffer = doc["window"], doc["buffer"]
    steps = doc["steps"]
    start = minutes(window["start"])

    figure, axis = plt.subplots(figsize=(14, 6.8))
    for index, step in enumerate(steps):
        left = minutes(step["start"]) - start
        width = step["minutes"]
        axis.barh(index, width, left=left, height=0.55, color=COLORS.get(step["phase"], "#888888"),
                  edgecolor="white", linewidth=0.8)
        axis.text(left + width + 0.6, index, f"{step['minutes']}min", va="center", fontsize=7.5, color="#333333")
    axis.set_yticks(range(len(steps)))
    axis.set_yticklabels([f"{step['id']} {step['title']}" for step in steps], fontsize=7.5)
    axis.invert_yaxis()

    total = minutes(window["end"]) - start
    axis.set_xlim(0, total)
    axis.axvspan(minutes(buffer["start"]) - start, total, color="#F2C94C", alpha=0.22, label="回滚缓冲")
    axis.axvline(minutes(window["t_zero"]) - start, color="#D64545", linestyle="--", linewidth=1.2, label="T-0 冻结")
    ticks = list(range(0, total + 1, 30))
    axis.set_xticks(ticks)
    axis.set_xticklabels([f"{(start + tick) // 60:02d}:{(start + tick) % 60:02d}" for tick in ticks], fontsize=7.5)
    axis.set_xlabel("切换窗口时间（Asia/Shanghai）", fontsize=8)
    axis.set_title(f"生产切换甘特图：窗口 {window['start']}–{window['end']}（{window['minutes']} 分钟，"
                   f"回滚缓冲 {buffer['minutes']} 分钟）", fontsize=10)
    axis.grid(axis="x", color="#DDDDDD", linewidth=0.6)
    axis.set_axisbelow(True)
    legend = [Patch(color=COLORS[pid], label=f"{pid} {name}") for pid, name in
              ((p["id"], p["name"]) for p in doc["phases"])]
    legend.append(Patch(color="#F2C94C", alpha=0.5, label=f"回滚缓冲 {buffer['minutes']}min"))
    axis.legend(handles=legend, loc="lower right", fontsize=7.5, frameon=False)
    figure.tight_layout()
    png = os.path.join(ROOT, "docs", "gantt.png")
    svg = os.path.join(ROOT, "docs", "gantt.svg")
    figure.savefig(png, dpi=140)
    figure.savefig(svg)
    plt.close(figure)

    span = minutes(window["end"]) - minutes(window["start"])
    ok = span == window["minutes"] <= window["max_minutes"] and buffer["minutes"] >= 60
    print(f"font={family} window_span={span} declared={window['minutes']} buffer={buffer['minutes']} png={png} svg={svg}")
    print(f"result={'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
