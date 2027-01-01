# -*- coding: utf-8 -*-
"""盘面复盘：合并脚本 + 音频，生成 Remotion video_props.json 与时间轴报告。

无文档滚动，转场只做三视图交叉淡入（视图切换）。每段带 view/focus 驱动交互演示。

产出：
  public/data/<date>/video_props.json   Remotion render/still 的 --props 输入
  public/data/<date>/audio/*.mp3        各段配音（供 staticFile）
  data/<date>/audio/voiceover.mp3       整段配音时间轴（含静音间隔）
  data/<date>/timeline_report.json      时间轴核对报告

用法: python scripts/build_timeline.py --date 20261225
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

from common import data_dir, normalize_date, public_dir, read_json, setup_stdio, write_json
import reveal_triggers as rt

FPS = 30
LEAD = 30        # 开场前停留
HOLD = 24        # 语音结束后停留（0.8s）
XFADE = 18       # 三视图交叉淡入（0.6s）
SETTLE = 6       # 到位后停顿（0.2s）
TAIL = 45        # 收尾后停留


def make_cue_finder(cues: list[dict], audio_frames: int, *, last_at_start: bool = True):
    """按解说顺序在 cue 文本中定位触发词 → 语音窗口相对时间（0-1）。

    支持同一 cue 内多个触发词（如「随后单边下杀，横盘整理后震荡下探」）：
    从上次命中位置继续查找，并按字符位置在 cue 内线性插值（解说到哪个词、画面就在哪出现）。
    最后一个 cue 的触发词默认按 cue 起点揭示（last_at_start=True）；
    个股复盘等需要同一 cue 内逐只点名的场景可设 last_at_start=False 继续按字符插值。
    结果上限 0.93（留足淡入时间，避免刚出现就结束）。找不到返回 None（调用方按叙事位置兜底）。
    """
    af = max(1, int(audio_frames))
    state = {"j": 0, "pos": 0}

    def find(trigger: str) -> float | None:
        j = state["j"]
        pos = state["pos"]
        while j < len(cues):
            text = cues[j].get("text", "")
            idx = text.find(trigger, pos if j == state["j"] else 0)
            if idx >= 0:
                start = int(cues[j].get("startFrame", 0))
                end = int(cues[j].get("endFrame", start))
                if end <= start:
                    end = int(cues[j + 1].get("startFrame", af)) if j + 1 < len(cues) else af
                frac = 0.0 if (j == len(cues) - 1 and last_at_start) else idx / max(1, len(text))
                state["j"] = j
                state["pos"] = idx + len(trigger)
                # 上限 0.93：留足 0.05 淡入时间（画面 reveal 过渡），避免最后一句刚出现就结束
                return min(0.93, (start + max(1, end - start) * frac) / af)
            j += 1
            pos = 0
        return None

    return find


# 指数复盘段（第一部分）：浮层元素 → 解说词触发词（按解说出现顺序）。
# 揭示时机 = 第一个含触发词的 cue 的 start_frame / audio_frames（与 segProgress 对齐），
# 实现「解说到哪、对应文字就在哪出现，已出现的保留」。
# key: "wave"→波段下标， "kp"→kind（high/low）， "shape"→形态定性。
INDEX_REVEAL_ORDER = [
    ("wave", 0, "开盘"),            # ① 冲高（诱多）——"开盘3577.83"
    ("kp", "high", "最高"),         # 全天最高——"九点三十九冲到全天最高3598.28"
    ("wave", 1, "下杀"),            # ② 单边下杀——"随后单边下杀到3577.48"
    ("wave", 2, "横盘"),            # ③ 弱势横盘——"午前又横盘整理到3576.39"
    ("wave", 3, "下探"),            # ④ 震荡下探——"午后一路震荡下探"
    ("kp", "low", "最低"),          # 全天最低——"十三点四十七砸出全天最低3556.00"
    ("wave", 4, "托盘"),            # ⑤ 宽基ETF托盘脉冲反抽——"接着宽基ETF放量托盘"
    ("wave", 5, "回落"),            # ⑥ 跟风不足回落——"尾盘跟风不足再度回落"
    ("shape", None, "形态定性"),    # 形态定性——"形态定性就是冲高回落加弱势下行"
]


def assign_index_reveals(cues: list[dict], audio_frames: int,
                         order: list[tuple], n_waves: int) -> tuple[list[float | None], dict, float | None]:
    """按解说词 cue 给指数复盘段浮层元素分配揭示时机（0-1，相对该段语音窗口）。

    order 由 reveal_triggers.build_index_order(views) 按当日波段/点位时间动态生成。
    返回 (wave_reveals, kp_reveals, shape_reveal)。
    用游标保证单调递增；触发词未命中时按叙事位置在 [0.06, 0.90] 均分兜底。
    """
    find = make_cue_finder(cues, audio_frames)
    waves: list[float | None] = [None] * n_waves
    kps: dict = {}
    shape: float | None = None
    last = 0.0
    total = len(order)
    for pos, (kind, key, trigger) in enumerate(order):
        t = find(trigger)
        if t is None:
            t = 0.06 + (0.90 - 0.06) * (pos / max(1, total))
        t = max(t, last)  # 保证单调递增
        if kind == "wave" and 0 <= key < n_waves:
            waves[key] = t
        elif kind == "kp":
            kps[key] = t
        else:
            shape = t
        last = t
    return waves, kps, shape


# 共振复盘段（第二部分）：浮层元素 → 解说词触发词（按解说出现顺序）。
# 揭示时机 = 第一个含触发词的 cue 的 start_frame / audio_frames（与 segProgress 对齐）。
# 顺序**数据驱动**（views.monitor.resonance.strong/weak 的板块名）：("strong"/"weak", 板块下标, 触发词)。
def resonance_trigger(name: str) -> str:
    """板块名 → 解说触发词：取 '/' 前主名，去掉「概念/板块/行业」后缀（如 机器人概念→机器人）。"""
    base = (name or "").split("/")[0].strip()
    for suf in ("概念", "板块", "行业"):
        if base.endswith(suf) and len(base) > len(suf) + 1:
            base = base[:-len(suf)]
    return base


def build_resonance_order(views: dict) -> list[tuple]:
    res = (views.get("monitor", {}) or {}).get("resonance") or {}
    order = []
    for side in ("strong", "weak"):
        for i, item in enumerate(res.get(side) or []):
            trig = resonance_trigger(item.get("name", ""))
            if trig:
                order.append((side, i, trig))
    return order


def assign_resonance_reveals(cues: list[dict], audio_frames: int,
                             order: list[tuple]) -> tuple[dict, dict]:
    """按解说词 cue 给强/弱势板块卡分配揭示时机（0-1，相对该段语音窗口）。

    返回 (strong_reveals: {idx: t}, weak_reveals: {idx: t})。
    用游标保证单调递增；触发词未命中时按叙事位置在 [0.06, 0.92] 均分兜底。
    """
    find = make_cue_finder(cues, audio_frames)
    strong: dict = {}
    weak: dict = {}
    last = 0.0
    total = len(order)
    for pos, (side, idx, trigger) in enumerate(order):
        t = find(trigger)
        if t is None:
            t = 0.06 + (0.92 - 0.06) * (pos / max(1, total))
        t = max(t, last)  # 保证单调递增
        (strong if side == "strong" else weak)[idx] = t
        last = t
    return strong, weak


# 消息逻辑复盘段（第三部分）：浮层元素 → 解说词触发词（按解说出现顺序）。
# 画面1 = 盘中新闻卡（views.news，逐条揭示）；画面2 = 全天核心逻辑链链路图
# （monitor.logic.chain，逐节点揭示）；split = 两幕切换点（"核心逻辑链" cue）。
LOGIC_REVEAL_ORDER = [
    ("news", 0, "人民日报"),
    ("news", 1, "台积电"),
    ("news", 2, "丰田"),
    ("news", 3, "财政部"),
    ("news", 4, "欧线集运"),
    ("split", None, "核心逻辑链"),
    ("chain", 0, "冲高诱多"),
    ("chain", 1, "获利盘"),
    ("chain", 2, "杀跌"),
    ("chain", 3, "探底"),
    ("chain", 4, "宽基"),
    ("chain", 5, "回落"),
]


def assign_logic_reveals(cues: list[dict], audio_frames: int,
                         order: list[tuple]) -> tuple[dict, dict, float | None]:
    """按解说词 cue 给消息逻辑复盘段分配揭示时机（0-1，相对该段语音窗口）。

    order 由 reveal_triggers.build_logic_order(views) 按当日新闻/链路节点动态生成。
    返回 (news_reveals: {idx: t}, chain_reveals: {idx: t}, chain_split)。
    触发词未命中时按叙事位置在 [0.06, 0.92] 均分兜底。
    """
    find = make_cue_finder(cues, audio_frames)
    news: dict = {}
    chain: dict = {}
    split: float | None = None
    last = 0.0
    total = len(order)
    for pos, (kind, key, trigger) in enumerate(order):
        t = find(trigger)
        if t is None:
            t = 0.06 + (0.92 - 0.06) * (pos / max(1, total))
        t = max(t, last)  # 保证单调递增
        if kind == "news":
            news[key] = t
        elif kind == "chain":
            chain[key] = t
        else:
            split = t
        last = t
    return news, chain, split


# 板块复盘段：解说词按板块顺序叙述，先点到板块（概念下拉切到该板块），再点名个股
# （标签位置闪动小三角）。reveal 顺序**数据驱动**（与 select_boards 选中对齐）：
# 每板块先 ("board", idx, 板块名)，再逐只 ("stock", idx, 个股名)。
# 触发词从解说词 cue 匹配；未命中按叙事位置兜底（assign_board_reveals）。
# SKIP_PLATES（与 build_views.select_boards 一致，画面已排除，此处冗余保护）。
from build_views import SKIP_PLATES  # noqa: E402


def build_board_order(boards: list[dict]) -> list[tuple]:
    """数据驱动板块 reveal 顺序：每板块先 board 触发词（板块名），再点名个股（规则二）。"""
    order = []
    for bi, bd in enumerate(boards):
        if bd.get('plate') in SKIP_PLATES:
            continue
        order.append(('board', bi, bd['plate']))
        for x in bd.get('selected') or []:
            order.append(('stock', bi, x['name']))
    return order


def assign_board_reveals(cues: list[dict], audio_frames: int,
                         order: list[tuple]) -> tuple[dict, dict]:
    """按解说词 cue 给板块复盘段分配揭示时机（0-1，相对该段语音窗口）。

    返回 (board_start: {idx: t}, stock_reveal: {(idx, name): t})。
    用游标保证单调递增（板块先、其后逐只个股）；触发词未命中时按叙事位置在
    [0.06, 0.92] 均分兜底。
    """
    find = make_cue_finder(cues, audio_frames)
    board_start: dict = {}
    stock_reveal: dict = {}
    last = 0.0
    total = len(order)
    for pos, (kind, bi, trigger) in enumerate(order):
        t = find(trigger)
        if t is None:
            t = 0.06 + (0.92 - 0.06) * (pos / max(1, total))
        t = max(t, last)  # 保证单调递增
        if kind == "board":
            board_start[bi] = t
        else:
            stock_reveal[(bi, trigger)] = t
        last = t
    return board_start, stock_reveal


# 连板复盘段（第五部分，shpan.txt「四、连板股表现分析」）：连板速览卡 → 各板行 →
# 被点名个股（按解说词叙述顺序）。("item"/"row"/"stock", key, 触发词)。
# 顺序**数据驱动**（views.jinji.ladder）：速览卡项按 streak→height→sealRate→failDown，
# 各板行按晋级阶段（3进4→四板 / 2进3→三板 / 1进2→二板 / 首板），
# 最后逐只晋级未成反遭跌停个股（个股名 = 触发词）。
_STAGE_TRIGGER = {"3进4": "四板", "2进3": "三板", "1进2": "二板", "首板": "首板"}


def build_ladder_order(ladder: dict) -> list[tuple]:
    order: list[tuple] = [
        ("item", "streak", "连板家数"),
        ("item", "height", "连板高度"),
    ]
    for r in ladder.get("rows") or []:
        stage = r.get("stage", "")
        if stage:
            order.append(("row", stage, rt.stage_board_label(stage)))
    order += [
        ("item", "sealRate", "封板率"),
        ("item", "failDown", "跌停"),
    ]
    for s in ladder.get("stocks") or []:
        if s.get("kind") == "failDown" and s.get("name"):
            order.append(("stock", s["name"], s["name"]))
    return order


def assign_ladder_reveals(cues: list[dict], audio_frames: int,
                          order: list[tuple]) -> tuple[dict, dict, dict]:
    """按解说词 cue 给连板复盘段分配揭示时机（0-1，相对该段语音窗口）。

    返回 (item_reveal: {key: t}, row_reveal: {stage: t}, stock_reveal: {name: t})。
    用游标保证单调递增（速览卡项 → 各板行 → 晋级失败跌停个股逐只）；
    触发词未命中时按叙事位置在 [0.06, 0.92] 均分兜底。
    """
    find = make_cue_finder(cues, audio_frames)
    item_reveal: dict = {}
    row_reveal: dict = {}
    stock_reveal: dict = {}
    last = 0.0
    total = len(order)
    for pos, (kind, key, trigger) in enumerate(order):
        if trigger is None:
            t = last  # 与上一项同 cue 同时揭示
        else:
            t = find(trigger)
            if t is None:
                t = 0.06 + (0.92 - 0.06) * (pos / max(1, total))
            t = max(t, last)
        if kind == "item":
            item_reveal[key] = t
        elif kind == "row":
            row_reveal[key] = t
        else:
            stock_reveal[key] = t
        last = t
    return item_reveal, row_reveal, stock_reveal


def ffmpeg_concat(segments: list[dict], out_path: Path, total_sec: float) -> None:
    inputs: list[str] = []
    for seg in segments:
        inputs += ["-i", str(seg["path"])]
    n = len(segments)
    parts = []
    for i, seg in enumerate(segments):
        start_ms = int(round(seg["voiceStart"] / FPS * 1000))
        parts.append(f"[{i}:a]aresample=44100,adelay={start_ms}|{start_ms}[a{i}]")
    parts.append("".join(f"[a{i}]" for i in range(n)) + f"amix=inputs={n}:normalize=0,apad[mix]")
    filt = ";".join(parts)
    cmd = [
        "ffmpeg", "-y",
        *inputs,
        "-filter_complex", filt,
        "-map", "[mix]",
        "-t", f"{total_sec:.3f}",
        "-c:a", "libmp3lame", "-b:a", "128k",
        str(out_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if res.returncode != 0:
        raise RuntimeError(f"voiceover 拼接失败: {res.stderr[:400]}")


def to_cues(cues: list[dict]) -> list[dict]:
    return [
        {
            "text": c["text"],
            "raw": c.get("raw", c["text"]),
            "startFrame": int(c["start_frame"]),
            "endFrame": int(c["end_frame"]),
        }
        for c in cues
    ]


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    args = ap.parse_args()
    date = normalize_date(args.date)
    d = data_dir(date)
    pub = public_dir(date)

    script = read_json(d / "script.json")
    audio = read_json(d / "audio_manifest.json")
    meta = read_json(d / "meta.json")
    panmian = read_json(d / "panmian.json")
    views = read_json(d / "views.json")

    segments = []
    voice_start = LEAD
    for idx, seg in enumerate(audio["segments"]):
        src = d / "audio" / seg["audio_file"]
        dst = pub / "audio" / seg["audio_file"]
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        frames = int(seg["audio_frames"])
        segments.append({
            "index": seg["index"],
            "kind": seg["kind"],
            "chapter": seg.get("chapter") or seg["title"],
            "title": seg["title"],
            "part": seg.get("part", ""),
            "narration": seg["narration"],
            "view": seg.get("view", "timeaxis"),
            "focus": seg.get("focus", {"mode": "full"}),
            "audioFile": seg["audio_file"],
            "audioSrc": f"data/{date}/audio/{seg['audio_file']}",
            "voiceStart": voice_start,
            "audioFrames": frames,
            "durationFrames": frames,
            "cues": to_cues(seg["cues"]),
        })
        voice_start += frames + (HOLD + XFADE + SETTLE if idx < len(audio["segments"]) - 1 else 0)

    # 指数复盘段：把浮层元素揭示时机对齐到解说词 cue（解说到哪、文字就在哪出现）
    for seg in segments:
        mode = seg["focus"].get("mode")
        if mode == "index":
            index_views = views.get("monitor", {}).get("index") or {}
            if not index_views.get("waves"):
                continue
            idx_order = rt.build_index_order(views) or INDEX_REVEAL_ORDER
            waves, kps, shape = assign_index_reveals(
                seg["cues"], seg["audioFrames"], idx_order, len(index_views["waves"]))
            for i, r in enumerate(waves):
                if r is not None:
                    index_views["waves"][i]["reveal"] = round(r, 4)
            for kp in index_views.get("keyPoints", []):
                r = kps.get(kp.get("kind"))
                if r is not None:
                    kp["reveal"] = round(r, 4)
            if shape is not None and index_views.get("shape"):
                index_views["shape"]["reveal"] = round(shape, 4)
        elif mode == "resonance":
            res_views = views.get("monitor", {}).get("resonance") or {}
            if not res_views.get("strong") and not res_views.get("weak"):
                continue
            res_order = build_resonance_order(views)
            if not res_order:
                continue
            strong, weak = assign_resonance_reveals(seg["cues"], seg["audioFrames"], res_order)
            for i, r in strong.items():
                if i < len(res_views.get("strong", [])):
                    res_views["strong"][i]["reveal"] = round(r, 4)
            for i, r in weak.items():
                if i < len(res_views.get("weak", [])):
                    res_views["weak"][i]["reveal"] = round(r, 4)
        elif mode == "logic":
            logic_views = views.get("monitor", {}).get("logic") or {}
            if not logic_views.get("chain"):
                continue
            logic_order = rt.build_logic_order(views) or LOGIC_REVEAL_ORDER
            news_reveals, chain_reveals, split = assign_logic_reveals(
                seg["cues"], seg["audioFrames"], logic_order)
            for i, r in news_reveals.items():
                if i < len(views.get("news", [])):
                    views["news"][i]["reveal"] = round(r, 4)
            for i, r in chain_reveals.items():
                if i < len(logic_views["chain"]):
                    logic_views["chain"][i]["reveal"] = round(r, 4)
            if split is not None:
                logic_views["chainSplit"] = round(split, 4)
        elif mode == "board":
            boards = views.get("monitor", {}).get("boards") or []
            if not boards:
                continue
            order = build_board_order(boards)
            board_start, stock_reveal = assign_board_reveals(
                seg["cues"], seg["audioFrames"], order)
            for bi, t in board_start.items():
                if bi < len(boards):
                    boards[bi]["start"] = round(t, 4)
            for (bi, sname), t in stock_reveal.items():
                if bi >= len(boards):
                    continue
                for st in boards[bi].get("stocks", []):
                    if st.get("name") == sname:
                        st["reveal"] = round(t, 4)
                        break
        elif mode == "ladder":
            ladder = views.get("jinji", {}).get("ladder") or {}
            if not ladder.get("rows"):
                continue
            item_reveal, row_reveal, stock_reveal = assign_ladder_reveals(
                seg["cues"], seg["audioFrames"], build_ladder_order(ladder))
            for k, t in item_reveal.items():
                for it in ladder.get("summary", {}).get("items", []):
                    if it.get("key") == k:
                        it["reveal"] = round(t, 4)
                        break
            for st, t in row_reveal.items():
                for r in ladder.get("rows", []):
                    if r.get("stage") == st:
                        r["reveal"] = round(t, 4)
                        break
            # 晋级成功个股 = 所在行揭示时机（与「四板/三板/二板…」cue 同步）；
            # 晋级失败跌停个股 = 逐个点名 cue。
            for s in ladder.get("stocks", []):
                if s.get("kind") == "advance":
                    row = next((r for r in ladder.get("rows", [])
                                if r.get("stage") == s.get("stage")), None)
                    if row and row.get("reveal") is not None:
                        s["reveal"] = row["reveal"]
                elif s.get("kind") == "failDown":
                    t = stock_reveal.get(s.get("name"))
                    if t is not None:
                        s["reveal"] = round(t, 4)
        elif mode == "sort":
            # 个股复盘段：按解说词逐只点名 reveal（moversReview 顺序 = 解说顺序）
            mvr = views.get("moversReview") or []
            if not mvr:
                continue
            find = make_cue_finder(seg["cues"], seg["audioFrames"], last_at_start=False)
            last = 0.0
            total = len(mvr)
            for pos, it in enumerate(mvr):
                trig = str(it.get("name") or "")
                t = find(trig) if trig else None
                if t is None:
                    t = 0.06 + (0.92 - 0.06) * (pos / max(1, total))
                t = max(t, last)
                it["reveal"] = round(t, 4)
                last = t

    transitions = []
    for i in range(len(segments) - 1):
        from_seg = segments[i]
        hold_start = from_seg["voiceStart"] + from_seg["durationFrames"]
        transitions.append({
            "fromIndex": i,
            "toIndex": i + 1,
            "holdStart": hold_start,
            "scrollStart": hold_start + HOLD,
            "scrollEnd": hold_start + HOLD + XFADE,
            "settleEnd": hold_start + HOLD + XFADE + SETTLE,
            "nextStart": hold_start + HOLD + XFADE + SETTLE,
        })

    last_end = segments[-1]["voiceStart"] + segments[-1]["durationFrames"]
    total_frames = last_end + TAIL
    total_sec = total_frames / FPS

    props = {
        "date": date,
        "title": meta.get("title") or script.get("title") or "A股盘面复盘",
        "durationInFrames": total_frames,
        "fps": FPS,
        "width": 1920,
        "height": 1080,
        "scale": 1.2,
        "softwareTop": 104,
        "panmian": panmian,
        "views": views,
        "segments": segments,
        "transitions": transitions,
        "lead": LEAD,
        "tail": TAIL,
    }
    write_json(pub / "video_props.json", props)

    # 整轨配音
    vo_segments = [{
        "path": pub / "audio" / seg["audioFile"],
        "voiceStart": seg["voiceStart"],
    } for seg in segments]
    voiceover = d / "audio" / "voiceover.mp3"
    if not voiceover.exists():
        ffmpeg_concat(vo_segments, voiceover, total_sec)
    print(f"[timeline] voiceover={voiceover} ({total_sec:.2f}s)")

    report = {
        "date": date,
        "fps": FPS,
        "lead": LEAD,
        "hold": HOLD,
        "xfade": XFADE,
        "settle": SETTLE,
        "tail": TAIL,
        "total_frames": total_frames,
        "duration_sec": round(total_sec, 3),
        "voiceover_sec": round(audio["voiceover_sec"], 3),
        "segments": [
            {
                "index": s["index"],
                "kind": s["kind"],
                "title": s["title"],
                "view": s["view"],
                "focus": s["focus"],
                "voiceStart": s["voiceStart"],
                "audioFrames": s["audioFrames"],
                "endFrame": s["voiceStart"] + s["durationFrames"],
                "duration_sec": round(s["audioFrames"] / FPS, 3),
            }
            for s in segments
        ],
        "transitions": transitions,
    }
    write_json(d / "timeline_report.json", report)
    print(f"[timeline] 完成：{len(segments)} 段，共 {total_frames} 帧（{total_sec:.2f}s）")
    for s in segments:
        print(f"   段{s['index']} [{s['title']}] view={s['view']} focus={s['focus']} "
              f"voice@{s['voiceStart']} 时长 {s['audioFrames'] / FPS:.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())