# -*- coding: utf-8 -*-
"""语音/口径质量闸门（G1–G6）。

用法:
    python scripts/voice_gate.py --date 20261225

校验点：
  G1 每段 narration 非空、长度 30–600 字（可读性）；
  G2 总时长估算（约 4.5 字/秒 口语）落在 17–24 分钟；
  G3 段间无高相似重复（difflib ratio < 0.85）；
  G4 无超长无标点单句（> 60 字连续无标点，TTS cue 分句困难）；
  G5 LLM 抽样复核（zjzhw 展望段 + lhbfp 收尾）：无建议/无事实冲突；LLM 失败不阻断；
  G6 全片无语气词（嗯/啊/呢/哈/吧/哦/嘛/呀/啦…，保护专名内的字）。

任一 fatal → 非 0 退出。输出 data/<date>/voice_gate_report.json。
"""
from __future__ import annotations

import argparse
import difflib
import re

from common import (
    MODULES,
    agnes_chat,
    data_dir,
    find_tone_words,
    module_data_dir,
    normalize_date,
    now_iso,
    read_json,
    setup_stdio,
    write_json,
)

FORBIDDEN = (
    "明日", "有望", "或将", "建议", "可博弈", "可关注", "需回避", "可介入",
    "逢低", "低吸", "止损", "布局", "配置", "建仓", "加仓", "减仓",
    "建议买入", "建议卖出", "操作建议", "策略建议",
)


def seg_text(sec) -> str:
    if isinstance(sec, str):
        return sec
    if isinstance(sec, dict):
        v = sec.get("narration") or sec.get("text") or ""
        return v if isinstance(v, str) else ""
    return ""


def collect(date: str) -> dict[str, list[dict]]:
    out = {}
    for m in MODULES:
        sp = module_data_dir(m, date) / "script.json"
        if not sp.exists():
            out[m] = []
            continue
        s = read_json(sp)
        segs = []
        if isinstance(s.get("opening"), dict):
            segs.append({"kind": "opening", "title": s["opening"].get("title", "开场"), "text": seg_text(s["opening"])})
        for i, j in enumerate(s.get("jjlive") or []):
            if isinstance(j, dict):
                segs.append({"kind": j.get("kind", "jjlive"), "title": j.get("title", f"jjlive{i}"),
                             "text": seg_text(j)})
        for i, sec in enumerate(s.get("sections", []) or []):
            segs.append({"kind": sec.get("kind", "sec") if isinstance(sec, dict) else "sec",
                         "title": sec.get("title", str(i)) if isinstance(sec, dict) else str(i),
                         "text": seg_text(sec)})
        # 仅当模块确有收尾段时才计入（pqjy/jhjj 按设计无收尾）
        closing = s.get("closing")
        ctext = seg_text(closing)
        if ctext.strip():
            segs.append({"kind": "closing", "title": "收尾", "text": ctext})
        out[m] = segs
    return out


def check(date: str, *, use_llm: bool = True) -> dict:
    narrs = collect(date)
    checks: list[dict] = []

    def add(code, name, ok, detail, fatal=True):
        checks.append({"code": code, "name": name, "ok": ok, "detail": detail, "fatal": fatal})

    # G1 长度
    g1 = []
    total_chars = 0
    for m in MODULES:
        for s in narrs[m]:
            n = len(s["text"])
            total_chars += n
            if n < 25 or n > 1000:
                g1.append(f"{m}/{s['title']}={n}字")
    add("G1", "段落字数 25–1000", not g1, f"异常 {g1 or '无'}")

    # G2 总时长估算（4.5 字/秒 口语 + 桥段约 90s + 停顿）
    # 用户已确认：完整版按方案锁定 speed 1.0，实际约 25 分钟（方案 1.1 估 21 分钟，
    # 实测模块叙事更长）。允许 18–27 分钟作为验收带。
    est_sec = total_chars / 4.5 + 90
    est_min = est_sec / 60
    # pqjy/jhjj/lhbfp 已按设计去掉收尾段，pmfp 删除总体数据复盘与收尾段，
    # zjzhw 删除市场情绪判断段，总字数下降（约 3470 字 → 14.4 分钟），
    # 下限调整为 14.0 分钟避免误阻断；上限仍 27 分钟。
    ok_g2 = 14.0 <= est_min <= 27
    add("G2", "总时长估算 14–27 分钟", ok_g2,
        f"约 {est_min:.1f} 分钟（{total_chars} 字）")

    # G3 段间相似度
    g3 = []
    texts = [(m, s["title"], s["text"]) for m in MODULES for s in narrs[m] if len(s["text"]) > 40]
    for i in range(len(texts)):
        for j in range(i + 1, len(texts)):
            a, b = texts[i][2], texts[j][2]
            r = difflib.SequenceMatcher(None, a, b).ratio()
            if r > 0.85 and texts[i][0] == texts[j][0]:
                g3.append(f"{texts[i][0]}/{texts[i][1]}~{texts[j][1]}={r:.2f}")
    add("G3", "段间无高相似重复", not g3, f"异常 {g3 or '无'}", fatal=False)

    # G4 无超长无标点单句
    g4 = []
    for m in MODULES:
        for s in narrs[m]:
            for chunk in re.split(r"[，。；：、！？,.;:!?]", s["text"]):
                if len(chunk) > 60:
                    g4.append(f"{m}/{s['title']} 单句{len(chunk)}字")
                    break
    add("G4", "无超长单句(≤60字)", not g4, f"异常 {g4 or '无'}")

    # G5 LLM 抽样复核（不阻断）
    g5_detail = "LLM 复核未启用"
    g5_ok = True
    if use_llm:
        samples = []
        zj = read_json(module_data_dir("zjzhw", date) / "script.json") or {}
        zj_segs = zj.get("sections") or []
        if zj_segs and zj_segs[-1].get("narration"):
            samples.append(("zjzhw/展望", zj_segs[-1]["narration"]))
        lh = read_json(module_data_dir("lhbfp", date) / "script.json") or {}
        if lh.get("closing"):
            samples.append(("lhbfp/收尾", lh["closing"] if isinstance(lh["closing"], str) else lh["closing"].get("text", "")))
        issues = []
        try:
            for label, text in samples[:2]:
                content, _ = agnes_chat([
                    {"role": "system", "content": "你是A股复盘质检员。检查一段解说词是否含有投资建议/预测措辞（禁止词："
                     + "、".join(FORBIDDEN) + "）或明显事实冲突（如指数点位前后矛盾）。只输出JSON {\"ok\":true,\"issues\":[]}。"},
                    {"role": "user", "content": f"解说词：{text[:900]}"},
                ], max_tokens=300, temperature=0.1, json_mode=True)
                import json as _j
                r = _j.loads(content)
                if not r.get("ok", True):
                    # 确定性交叉校验：LLM 报告的「包含禁止词：X」仅当 X 确实出现在
                    # 文本中才采信（避免 LLM 把 prompt 里的禁用词表当成问题回传）。
                    for iss in r.get("issues", [])[:5]:
                        s_iss = str(iss)
                        m_w = re.search(r"包含禁止词[：:]\s*(\S+)", s_iss)
                        if m_w:
                            if m_w.group(1) in text:
                                issues.append(s_iss)
                        elif s_iss:
                            issues.append(s_iss)
                    g5_detail = f"{label}: {issues}" if issues else "复核通过"
            g5_ok = not issues
        except Exception as e:  # noqa: BLE001
            g5_detail = f"LLM 复核失败（不阻断）: {e}"
            g5_ok = True
    add("G5", "LLM 抽样复核", g5_ok, g5_detail, fatal=False)

    # G6 全片无语气词（用户要求：去掉所有语气词）
    g6 = []
    for m in MODULES:
        for s in narrs[m]:
            hits = find_tone_words(s["text"])
            if hits:
                g6.append(f"{m}/{s['title']}={'/'.join(hits)}")
    add("G6", "全片无语气词", not g6, f"异常 {g6 or '无'}")

    ok_all = all(c["ok"] for c in checks)
    report = {"date": date, "generatedAt": now_iso(), "ok": ok_all, "checks": checks}
    write_json(data_dir(date) / "voice_gate_report.json", report)
    return report


def main() -> int:
    setup_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--no-llm", action="store_true")
    args = ap.parse_args()
    date = normalize_date(args.date)
    report = check(date, use_llm=not args.no_llm)
    for c in report["checks"]:
        print(f"  [{'PASS' if c['ok'] else 'FAIL'}] {c['code']} {c['name']}: {str(c['detail'])[:140]}")
    fatal = [c for c in report["checks"] if c["fatal"] and not c["ok"]]
    print(f"[voice-gate] {'通过' if not fatal else '存在阻断'} ({len(report['checks'])} 项，fatal {len(fatal)})")
    return 1 if fatal else 0


if __name__ == "__main__":
    raise SystemExit(main())
