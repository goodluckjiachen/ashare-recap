# -*- coding: utf-8 -*-
"""跨模块解说词改写：复盘化、去口语/预测措辞、事实 canonical 注入、催化回声。

用法:
    python scripts/rewrite.py --date 20261225 [--no-llm] [--force]

流程:
    1. 对五模块 script.json 的 opening/sections/closing 逐段：
       - 先做确定性规则（去禁用词、修正基线冲突、标题错字）；
       - LLM 改写（复盘视角、去口语、保留事实数字与揭示触发词、注入 A 级催化回声）；
       - 结果 scrubbed（清洗禁用词）后写回 script.json；
       - 同步 audio_manifest.json：narration/cues 重置、text_hash=""（强制重生成 TTS）。
    2. 缓存：data/<date>/cache/rewrite_<module>_<hash>.json（hash=text+factsDigest+linksDigest）。

    确定性兜底：LLM 失败/命中禁用词 → 用确定性 base_text。
    无建议/预测视角：禁用词表与 consistency.py 一致。
"""
from __future__ import annotations

import argparse
import re

from common import (
    MODULES,
    agnes_chat,
    data_dir,
    extract_json_object,
    has_tone_words,
    module_data_dir,
    normalize_date,
    now_iso,
    read_json,
    setup_stdio,
    sha256_text,
    strip_tone_words,
    write_json,
)

FORBIDDEN = (
    "明日", "有望", "或将", "建议", "可博弈", "可关注", "需回避", "可介入",
    "逢低", "低吸", "止损", "操作建议", "策略建议", "建议买入", "建议卖出",
    "布局", "配置", "建仓", "加仓", "减仓",
)

_REPLACE = {
    "可博弈": "跟踪", "可关注": "跟踪", "需回避": "回避", "可介入": "跟踪",
    "逢低": "回调中", "低吸": "承接", "止损": "风险控制", "布局": "跟踪",
    "配置": "关注", "建仓": "买入", "加仓": "加码", "减仓": "减码",
    "明日": "次日", "有望": "可能", "或将": "可能", "建议买入": "买入",
    "建议卖出": "卖出", "操作建议": "参考", "策略建议": "参考", "建议": "参考",
}

# 口语词（去掉，不阻断）；语气词统一由 strip_tone_words 按位置清洗（避免误伤专名）
_COLLOQUIAL = ("哈喽", "然后", "这个", "的话", "就是说", "基本上", "其实", "是不是", "就是")

# 揭示触发词保护：这些段必须保留对应触发词（缺失则回退确定性文本），
# 否则 build_timeline 的 reveal 无法按解说对齐（lhbfp overview / zjzhw 图表与展望）。
REQUIRED_TRIGGERS = {
    ("lhbfp", "closing"): ("市场情绪", "资金结构", "主要战场", "龙头", "出逃"),
    ("zjzhw", "intraday"): ("上证指数",),
    ("zjzhw", "kline"): ("上证指数",),
    ("zjzhw", "outlook"): ("后市资金结构", "短线策略", "中线策略"),
    ("zjzhw", "closing"): ("综合来看", "今天的复盘就到这里"),
    # pmfp（盘面复盘）各段揭示触发词：与 build_timeline.py 的 cue 对齐保持一致
    ("pmfp", "index"): ("开盘", "最高", "下杀", "横盘", "下探", "最低", "托盘", "回落", "形态定性"),
    ("pmfp", "news"): ("人民日报", "台积电", "丰田", "财政部", "欧线集运", "核心逻辑链",
                       "冲高诱多", "获利盘", "杀跌", "探底", "宽基", "回落"),
}


def _pmfp_views(date: str) -> dict:
    try:
        return read_json(module_data_dir("pmfp", date) / "views.json") or {}
    except Exception:  # noqa: BLE001
        return {}


def pmfp_required_triggers(date: str, kind: str) -> tuple[str, ...]:
    """pmfp 段揭示触发词（数据驱动：共振板块名 / 板块复盘板块+点名个股 / 连板阶段+跌停个股）。"""
    if kind == "resonance":
        res = ((_pmfp_views(date).get("monitor") or {}).get("resonance") or {})
        out = []
        for side in ("strong", "weak"):
            for item in res.get(side) or []:
                base = str(item.get("name", "")).split("/")[0].strip()
                for suf in ("概念", "板块", "行业"):
                    if base.endswith(suf) and len(base) > len(suf) + 1:
                        base = base[:-len(suf)]
                if base:
                    out.append(base)
        return tuple(out) or ("稀土永磁", "电池", "大金融", "机器人", "半导体", "AI应用", "房地产")
    if kind == "sector":
        boards = ((_pmfp_views(date).get("monitor") or {}).get("boards") or [])
        out = []
        for bd in boards:
            if bd.get("plate"):
                out.append(str(bd["plate"]))
            for st in bd.get("selected") or []:
                if st.get("name"):
                    out.append(str(st["name"]))
        return tuple(out)
    if kind == "ladder":
        ladder = ((_pmfp_views(date).get("jinji") or {}).get("ladder") or {})
        out = ["连板家数", "连板高度"]
        for r in ladder.get("rows") or []:
            out.append({"3进4": "四板", "2进3": "三板", "1进2": "二板", "首板": "首板"}
                       .get(r.get("stage"), str(r.get("stage", ""))))
        out += ["首板封板率", "跌停"]
        out += [str(s["name"]) for s in ladder.get("stocks") or []
                if s.get("kind") == "failDown" and s.get("name")]
        return tuple(out)
    return ()


def required_triggers(date: str, module: str, kind: str) -> tuple[str, ...]:
    if module == "pmfp":
        dyn = pmfp_required_triggers(date, kind)
        if dyn:
            return dyn
    return REQUIRED_TRIGGERS.get((module, kind), ())

# 全片最后一句固定收束语（用户要求：仅在最后部分解说完后保留「复盘完毕」提示，
# 并在解说词中增加「今天的复盘就到这里，谢谢观看。」）
FINAL_LINE = "今天的复盘就到这里，谢谢观看。"

# 基线冲突（v0.2 方案决定）
_BASELINE_FIX = [
    ("4000多亿美元", "4500亿美元"),
    ("12月25日日", "12月25日"),
    ("12月24日日", "12月24日"),
    ("12月23日日", "12月23日"),
]


def scrub(text: str) -> str:
    if not isinstance(text, str):
        return ""
    for k, v in _REPLACE.items():
        text = text.replace(k, v)
    for w in FORBIDDEN:
        if w in text:
            text = text.replace(w, "")
    return strip_tone_words(text)


def hit_forbidden(text: str) -> list[str]:
    return [w for w in FORBIDDEN if w in (text or "")]


def deterministic_fix(text: str, module: str, kind: str) -> str:
    """确定性规则：基线冲突、标题错字、去口语。"""
    for a, b in _BASELINE_FIX:
        text = text.replace(a, b)
    # 注：pmfp 指数复盘素材为 panzh.txt「一、上证指数」，原文即「全天最高点/全天最低点」，
    # 不再做「全天最高→盘中高点」替换（否则与画面卡片/解说触发词不一致）。
    # 去明显口语（仅词，不破坏数字）
    for w in _COLLOQUIAL:
        text = text.replace(w, "")
    return strip_tone_words(text)


def iter_slots(script: dict) -> list[tuple[str, str, dict]]:
    """返回 [(key_path, text, meta)]。key_path: opening / jjlive:i / section:i / closing。

    顺序与 build_audio._build_segments_from_script 一致：opening → jjlive → sections → closing。
    """
    slots: list[tuple[str, str, dict]] = []
    opening = script.get("opening")
    if isinstance(opening, dict) and opening.get("text"):
        slots.append(("opening", str(opening["text"]),
                      {"kind": "opening", "title": opening.get("title", "开场"),
                       "chapter": opening.get("chapter", "盘面总览")}))
    for i, j in enumerate(script.get("jjlive") or []):
        if isinstance(j, dict) and j.get("narration"):
            slots.append((f"jjlive:{i}", str(j["narration"]),
                          {"kind": j.get("kind", "jjlive"), "title": j.get("title", f"jjlive{i}"),
                           "chapter": j.get("chapter") or j.get("title", str(i))}))
    for i, sec in enumerate(script.get("sections") or []):
        if isinstance(sec, dict) and sec.get("narration"):
            slots.append((f"section:{i}", str(sec["narration"]),
                          {"kind": sec.get("kind", "sec"), "title": sec.get("title", str(i)),
                           "chapter": sec.get("chapter") or sec.get("title", str(i))}))
    closing = script.get("closing")
    if isinstance(closing, str):
        slots.append(("closing", closing, {"kind": "closing", "title": "收尾", "chapter": "收尾"}))
    elif isinstance(closing, dict):
        ct = closing.get("text") or closing.get("narration")
        if ct:
            slots.append(("closing", str(ct), {"kind": "closing", "title": "收尾", "chapter": "收尾"}))
    return slots


def set_slot(script: dict, key_path: str, text: str) -> None:
    if key_path == "opening":
        script["opening"]["text"] = text
    elif key_path.startswith("jjlive:"):
        i = int(key_path.split(":", 1)[1])
        script["jjlive"][i]["narration"] = text
    elif key_path.startswith("section:"):
        i = int(key_path.split(":", 1)[1])
        script["sections"][i]["narration"] = text
    elif key_path == "closing":
        if isinstance(script.get("closing"), dict):
            if "text" in script["closing"]:
                script["closing"]["text"] = text
            else:
                script["closing"]["narration"] = text
        else:
            script["closing"] = text


# ---------------------------------------------------------------------------
# 催化回声
# ---------------------------------------------------------------------------

def _echo_text(module: str, facts: dict, links: dict) -> str:
    """为本模块生成 A 级催化回声（该模块有证据但 narration 未提及）。"""
    catalysts = (links.get("catalysts") or [])
    out: list[str] = []
    for c in catalysts:
        if c.get("grade") != "A":
            continue
        ev = c.get("evidence") or {}
        hit = c.get("echoHit") or {}
        # 该模块有证据、但改写前 narration 未提及 → 需补回声
        if ev.get(module) and not hit.get(module):
            nm = c.get("name", "")
            note = c.get("note", "") or ""
            out.append(f"{nm}（{note}）")
    if not out:
        return ""
    return "。".join(dict.fromkeys(out)) + "。"


def _echo_target(module: str, slots: list[tuple[str, str, dict]]) -> str | None:
    """回声追加到最相关的段落 key_path。"""
    if module == "zjzhw":
        for kp, _, meta in slots:
            if meta["kind"] == "outlook" or "后市" in meta["title"] or "方向" in meta["title"]:
                return kp
        return slots[-1][0] if slots else None
    if module == "lhbfp":
        return "closing" if any(kp == "closing" for kp, _, _ in slots) else (slots[-1][0] if slots else None)
    if module == "pmfp":
        for kp, _, meta in slots:
            if meta["kind"] in ("sector", "plate") or "板块" in meta["title"]:
                return kp
        return slots[-1][0] if slots else None
    if module == "jhjj":
        return slots[0][0] if slots else None
    return slots[-1][0] if slots else None


# ---------------------------------------------------------------------------
# LLM
# ---------------------------------------------------------------------------

def _build_prompt(module: str, seg_meta: dict, text: str, facts: dict, links: dict) -> str:
    sh = (facts.get("index") or {}).get("sh") or {}
    close = facts.get("close") or {}
    lv = facts.get("levels") or {}
    auc = facts.get("auction") or {}
    lhb = facts.get("lhb") or {}
    a_cats = [c for c in (links.get("catalysts") or []) if c.get("grade") == "A"]
    a_txt = "；".join(f"{c['name']}（{'/'.join(c['evidence'].get(module) or [])}）" for c in a_cats[:8]) or "（无）"
    return (
        f"模块：{module}；段落：{seg_meta['title']}（kind={seg_meta['kind']}）。\n"
        f"收盘后复盘视角，禁止预测当日盘中或给出投资建议。\n"
        f"事实层（必须保留/不得改错）：上证 开{sh.get('open')} 高{sh.get('high')} 低{sh.get('low')} "
        f"收{sh.get('close')} 涨跌{sh.get('change')}（{sh.get('changePct')}%）；"
        f"收盘 涨停{close.get('limitUp')} 跌停{close.get('limitDown')} 炸板率{close.get('brokenRate')}% "
        f"成交{close.get('amountText')}；支撑{lv.get('support')} 压力{lv.get('resistance')}；"
        f"竞价 涨停{auc.get('limitUpCount')} 跌停{auc.get('limitDownCount')}；"
        f"龙虎榜 净买{[(r.get('name')) for r in (lhb.get('topNetBuy') or [])[:2]]} "
        f"净卖{[(r.get('name')) for r in (lhb.get('topNetSell') or [])[:2]]}。\n"
        f"盘前催化（A 级，本模块需呼应）：{a_txt}\n"
        f"待改写原文：{text}\n"
    )


_SYS = (
    "你是A股复盘的文字编辑。把解说词改写为收盘后客观复盘口径："
    "保留全部数字、股票名、板块名、时间点、机构席位名、揭示触发词（市场情绪/资金结构/主要战场/龙头/出逃/综合来看等）；"
    "删除口语词（其实、挺、这个、然后等）；删除所有语气词（哈、呢、哦、吧、啊、嘛、呀、啦、哟、咯、哇、嗯、呃、呗、哎等），"
    "全篇一律不得出现任何语气词，句子直接收尾；删除投资建议/预测措辞（禁止词："
    + "、".join(FORBIDDEN) + "）；如段落所属模块对盘前催化有呼应要求，用一句客观陈述自然接入，"
    "不加「建议/可关注」等词。只输出严格 JSON（无 markdown 代码块）：{\"narration\":\"...\"}。"
)


PREDICT_MARKERS = ("预计今日", "预计今天", "今日盘中或", "午后将", "今天可能",
                   "盘中将", "或将继续走高", "有望冲击", "明天", "次日可能", "大概率")


def needs_llm(text: str, module: str, meta: dict, *, is_echo_target: bool) -> bool:
    """仅当有实际清洗/润色需求时才调用 LLM（控制成本与时长）。"""
    if hit_forbidden(text):
        return True
    if has_tone_words(text):
        return True
    if any(w in text for w in _COLLOQUIAL):
        return True
    if any(w in text for w in PREDICT_MARKERS):
        return True
    if is_echo_target:
        return True
    # 长段（>260 字）润色
    if len(text) > 260:
        return True
    return False


def llm_rewrite(module: str, seg_meta: dict, text: str, facts: dict, links: dict, *, attempts: int = 3, required: tuple[str, ...] = ()) -> str:
    prompt = _build_prompt(module, seg_meta, text, facts, links)
    last = ""
    for _ in range(attempts):
        try:
            content, _ = agnes_chat(
                [{"role": "system", "content": _SYS},
                 {"role": "user", "content": prompt}],
                max_tokens=1600, temperature=0.25, json_mode=True,
            )
            obj = extract_json_object(content)
            nar = obj.get("narration")
            if not isinstance(nar, str) or len(nar.strip()) < 20:
                last = "narration 过短"
                continue
            nar = scrub(nar.strip())
            if hit_forbidden(nar):
                last = f"命中禁用词 {hit_forbidden(nar)}"
                continue
            miss = [t for t in required if t not in nar]
            if miss:
                last = f"缺失揭示触发词 {miss}"
                continue
            return nar
        except Exception as e:  # noqa: BLE001
            last = str(e)[:200]
    raise RuntimeError(f"rewrite LLM 失败: {last}")


def ensure_canonical(text: str, module: str, seg_meta: dict, facts: dict) -> str:
    """确保关键事实数字未被改写时丢失：缺失则回退原确定性文本由调用方处理。"""
    if module not in ("zjzhw", "pmfp", "jhjj"):
        return text
    if module == "jhjj":
        # 仅 opening 校验三个竞价数字（generate_script 已确定性注入 opening）；
        # 任一缺失 → 回退确定性文本（即含数字的 base）。
        if seg_meta.get("kind") != "opening":
            return text
        auc = facts.get("auction") or {}
        miss = [str(auc[k]) for k in ("limitUpCount", "limitDownCount", "upCount")
                if auc.get(k) is not None and str(auc[k]) not in text]
        return "" if miss else text
    sh = (facts.get("index") or {}).get("sh") or {}
    close = (facts.get("close") or {})
    need = []
    if sh.get("close"):
        need.append(f"{sh['close']:.2f}")
    if close.get("limitUp") is not None and module == "zjzhw":
        need.append(str(close["limitUp"]))
    miss = [n for n in need if n not in text]
    if miss:
        return ""
    return text


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------

def rewrite_module(module: str, date: str, facts: dict, links: dict, *, use_llm: bool = True, force: bool = False) -> dict:
    sp = module_data_dir(module, date) / "script.json"
    if not sp.exists():
        return {"module": module, "segments": 0, "changed": 0, "errors": 0}
    script = read_json(sp)
    # 标题/日期错字修复（「12月25日日」→「12月25日」）
    for tf in ("title", "dateText", "dateCn"):
        if isinstance(script.get(tf), str):
            for a, b in _BASELINE_FIX:
                script[tf] = script[tf].replace(a, b)
    slots = iter_slots(script)
    facts_digest = str(facts.get("factsDigest", ""))
    links_digest = sha256_text(str(links.get("catalysts", [])))[:12]
    changed = 0
    errors = 0
    echo = _echo_text(module, facts, links)
    echo_target = _echo_target(module, slots) if echo else None
    results: list[dict] = []

    for kp, text, meta in slots:
        if module == "pmfp" and meta["kind"] == "movers":
            # 个股复盘段解说词由 build_movers.py 按 6 条规则确定性生成，
            # 禁止 LLM 改写（保证个股点名顺序与画面图表 reveal 一一对应）。
            new_text = scrub(text)
            if new_text != text:
                changed += 1
            results.append({"key_path": kp, "kind": meta["kind"], "title": meta["title"],
                            "before": len(text), "after": len(new_text)})
            set_slot(script, kp, new_text)
            continue
        req = required_triggers(date, module, meta["kind"])
        th = sha256_text(text)
        key = sha256_text(f"{th}|{facts_digest}|{links_digest}")[:12]
        cache = data_dir(date) / "cache" / f"rewrite_{module}_{key}.json"
        new_text = None
        if cache.exists() and not force:
            cached = read_json(cache)
            if cached and cached.get("module") == module and cached.get("key_path") == kp:
                # LLM 模式下不复用 deterministic 缓存（重新生成后覆盖）
                if not use_llm or cached.get("source") == "llm":
                    ct = cached.get("text")
                    if not req or all(t in (ct or "") for t in req):
                        new_text = ct
        if new_text is None:
            base = scrub(deterministic_fix(text, module, meta["kind"]))
            candidate = None
            is_echo_target = (kp == echo_target and bool(echo))
            if use_llm and needs_llm(text, module, meta, is_echo_target=is_echo_target):
                try:
                    candidate = llm_rewrite(module, meta, base, facts, links, required=req)
                except Exception as e:  # noqa: BLE001
                    print(f"  [rewrite] {module}/{kp} LLM 失败，用确定性兜底: {str(e)[:120]}", flush=True)
                    errors += 1
            final = candidate or base
            # 关键事实校验：数字被改写丢失 → 回退确定性 base
            if module in ("zjzhw", "pmfp", "jhjj"):
                if not ensure_canonical(final, module, meta, facts):
                    final = base
            final = scrub(final)
            if not final or len(final) < 20:
                final = base
            # 揭示触发词保护：LLM 重写可能删掉触发词 → 回退确定性 base（含触发词）
            if req and not all(t in final for t in req):
                final = base
            # 全片最后一句固定收束语：zjzhw 收尾段必须以「今天的复盘就到这里。」结尾
            if module == "zjzhw" and meta["kind"] == "closing" and FINAL_LINE not in final:
                final = scrub(final.rstrip("。！!；;，, ") + "。" + FINAL_LINE)
            if kp == echo_target and echo:
                final = scrub(final.rstrip("。") + "。" + echo)
            cache.parent.mkdir(parents=True, exist_ok=True)
            write_json(cache, {"module": module, "key_path": kp, "text": final,
                               "date": date, "source": "llm" if candidate else "deterministic"})
            new_text = final
        if new_text != text:
            changed += 1
        results.append({"key_path": kp, "kind": meta["kind"], "title": meta["title"],
                        "before": len(text), "after": len(new_text)})
        set_slot(script, kp, new_text)

    write_json(sp, script)

    # 同步 audio_manifest：narration/cues 重置，text_hash="" 强制重生成。
    # manifest segment.index 与 iter_slots 顺序一致（opening→jjlive→sections→closing）。
    mp = module_data_dir(module, date) / "audio_manifest.json"
    if mp.exists():
        manifest = read_json(mp)
        slot_texts = [t for _, t, _ in slots]
        for seg in manifest.get("segments") or []:
            idx = seg.get("index")
            if idx is None or idx >= len(slot_texts):
                continue
            seg["narration"] = slot_texts[idx]
            seg["cues"] = []
            seg["text_hash"] = ""
            seg["audio_file"] = ""
            seg["duration_sec"] = 0
            seg["audio_frames"] = 0
        write_json(mp, manifest)

    return {"module": module, "segments": len(slots), "changed": changed, "errors": errors}


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--no-llm", action="store_true")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    date = normalize_date(args.date)
    facts = read_json(data_dir(date) / "facts.json")
    if not facts:
        raise SystemExit("facts.json 缺失，请先运行 build_views.py")
    links = read_json(data_dir(date) / "links.json") or {"catalysts": []}

    total_changed = 0
    total_errors = 0
    for m in MODULES:
        r = rewrite_module(m, date, facts, links, use_llm=not args.no_llm, force=args.force)
        print(f"[rewrite] {m}: 段{r['segments']} 改{r['changed']} 错误{r['errors']}")
        total_changed += r["changed"]
        total_errors += r["errors"]
    rep = {"date": date, "generatedAt": now_iso(), "changed": total_changed, "errors": total_errors}
    write_json(data_dir(date) / "rewrite_report.json", rep)
    print(f"[rewrite] {date} 完成：改动 {total_changed} 段，LLM 错误 {total_errors}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
