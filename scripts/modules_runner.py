# -*- coding: utf-8 -*-
"""Vendored 五模块脚本的统一调用 helper（cwd=modules/<m>，原样运行）。"""
from __future__ import annotations

import sys
from pathlib import Path

from common import MODULES, module_root, normalize_date, run_cmd, setup_stdio

PY = sys.executable


def run_script(module: str, script: str, args: list[str] | None = None) -> None:
    root = module_root(module)
    sp = root / "scripts" / script
    if not sp.exists():
        raise RuntimeError(f"模块脚本不存在: {sp}")
    run_cmd([PY, "-X", "utf8", f"scripts/{script}", *(args or [])], cwd=root)


def fetch_module(module: str, date: str, force: bool = False) -> None:
    date = normalize_date(date)
    fl = ["--force"] if force else []
    if module == "pqjy":
        run_script("pqjy", "fetch_docs.py", ["--date", date, *fl])
    elif module == "jhjj":
        run_script("jhjj", "fetch_docs.py", ["--date", date, *fl])
    elif module == "pmfp":
        run_script("pmfp", "fetch_docs.py", ["--date", date, *fl])
        run_script("pmfp", "fetch_archive.py", ["--date", date, *fl])
    elif module == "lhbfp":
        run_script("lhbfp", "fetch_lhb.py", ["--date", date, *fl])
    elif module == "zjzhw":
        run_script("zjzhw", "fetch_docs.py", ["--date", date, *fl])
        run_script("zjzhw", "fetch_market.py", ["--date", date, *fl])
    else:
        raise ValueError(f"未知模块: {module}")


def views_module(module: str, date: str, *, stage: str = "all") -> None:
    """stage: parse（数据/视图/布局）| charts | all"""
    date = normalize_date(date)
    if module == "pqjy":
        if stage in ("parse", "all"):
            run_script("pqjy", "measure_layout.py", ["--date", date])
    elif module == "jhjj":
        if stage in ("parse", "all"):
            run_script("jhjj", "measure_layout.py", ["--date", date])
    elif module == "pmfp":
        if stage in ("parse", "all"):
            run_script("pmfp", "extract_panmian.py", ["--date", date])
            run_script("pmfp", "build_views.py", ["--date", date])
    elif module == "lhbfp":
        if stage in ("parse", "all"):
            run_script("lhbfp", "parse_lhb.py", ["--date", date])
    elif module == "zjzhw":
        if stage in ("parse", "all"):
            run_script("zjzhw", "parse.py", ["--date", date])
        if stage in ("parse", "charts", "all"):
            run_script("zjzhw", "make_charts.py", ["--date", date])
    else:
        raise ValueError(f"未知模块: {module}")


def scripts_module(module: str, date: str, force: bool = False) -> None:
    date = normalize_date(date)
    fl = ["--force"] if force else []
    if module == "pqjy":
        run_script("pqjy", "generate_script.py", ["--date", date, *fl])
    elif module == "jhjj":
        run_script("jhjj", "generate_script.py", ["--date", date, *fl])
    elif module == "pmfp":
        run_script("pmfp", "generate_script.py", ["--date", date, *fl])
        run_script("pmfp", "build_sector_script.py", ["--date", date, "--write"])
        # 个股复盘：6 条规则选股 + 分时/K线图 + 确定性解说词（依赖 views 阶段已生成的 lhbfp/archive）
        run_script("pmfp", "build_movers.py", ["--date", date, *fl])
    elif module == "lhbfp":
        run_script("lhbfp", "build_script.py", ["--date", date])
    elif module == "zjzhw":
        run_script("zjzhw", "build_script.py", ["--date", date])
    else:
        raise ValueError(f"未知模块: {module}")


def audio_module(module: str, date: str, force: bool = False) -> None:
    date = normalize_date(date)
    fl = ["--force"] if force else []
    run_script(module, "build_audio.py", ["--date", date, *fl])


def timeline_module(module: str, date: str) -> None:
    date = normalize_date(date)
    # 删除旧 voiceover 以便按新音频重生成
    vo = module_root(module) / "data" / date / "audio" / "voiceover.mp3"
    if vo.exists():
        try:
            vo.unlink()
        except OSError:
            pass
    run_script(module, "build_timeline.py", ["--date", date])


def run_all_modules(fn, *args, modules: list[str] | None = None, **kwargs) -> None:
    for m in modules or MODULES:
        fn(m, *args, **kwargs)
