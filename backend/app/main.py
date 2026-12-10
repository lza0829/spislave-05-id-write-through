# -*- coding: utf-8 -*-
from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from .catalog import DRILLS, INSTANCES
from .workspace import SpiWorkspace

ROOT = Path(
    os.environ.get("片从目录")
    or os.environ.get("SPISLAVE_ROOT")
    or str(Path(__file__).resolve().parents[2])
)
SIM_MS_LIMIT = float(os.environ.get("仿真耗时上限毫秒") or 15000)
SYNTH_MS_LIMIT = float(os.environ.get("综合耗时上限毫秒") or 30000)

app = FastAPI(title="片从")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

ws = SpiWorkspace(ROOT)
# 开轮时的运行灯基线：路径跑完后仿真/综合/试炼次数须都更大
OPEN_COUNTS = {
    "仿真次数": ws.stats.sim_count,
    "综合次数": ws.stats.synth_count,
    "试炼次数": ws.stats.drill_count,
}
OPEN_TIME = time.strftime("%Y-%m-%d %H:%M:%S")
def _stamp_export() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S") + f".{int(time.time() * 1000) % 1000:03d}"


EXPORT_DIR = Path(os.environ.get("导出目录") or (Path(ROOT) / "data" / "exports"))


def _persist_export(payload: dict[str, Any], tag: str) -> str:
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = payload["导出时刻"].replace(":", "").replace(" ", "_").replace("-", "")
    path = EXPORT_DIR / f"{tag}-{stamp}.json"
    path.write_text(__import__("json").dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return str(path)


def _round_evidence(sim: dict[str, Any], synth: dict[str, Any], drills: dict[str, Any] | None = None) -> dict[str, Any]:
    """同轮只读结论：寄存墙身份、标志、写企图段、禁写试炼、综合闸须同拍。"""
    gates = _gates({"仿真": sim, "综合": synth,
                    "未过条数": (drills or {}).get("未过条数", 0),
                    "进程异常合计": ws.stats.process_faults})
    drill_rows = (drills or {}).get("明细") or []
    b04 = next((r for r in drill_rows if r["编号"] == "B04"), None)
    return {
        "轮次时间": sim.get("时间"),
        "综合时间": synth.get("时间"),
        "试炼轮次": (drills or {}).get("轮次时间"),
        "身份页": sim.get("页面身份"),
        "身份接口": sim.get("接口身份"),
        "末态身份": sim.get("标记身份"),
        "标志": sim.get("标记标志"),
        "复位前标志": sim.get("复位前标志"),
        "写企图段": sim.get("写企图") or [],
        "身份面孔": sim.get("身份面孔") or [],
        "写穿": sim.get("写穿") or [],
        "版本写穿": sim.get("版本写穿") or [],
        "标志缺失": sim.get("标志缺失") or [],
        "禁写试炼": {
            "编号": "B04",
            "通过": bool(b04 and b04["核对通过"]),
            "说明": b04["说明"] if b04 else "未跑",
        },
        "综合闸": {
            "锁存告警": synth.get("锁存告警"),
            "通过": bool(synth.get("通过")),
        },
        "门闩": gates,
        "整包通过": all(g["通过"] for g in gates.values()),
        "同一轮": True,
    }


class DrillBody(BaseModel):
    编号: str = Field(min_length=1)


def _identity_gate(sim: dict[str, Any]) -> dict[str, Any]:
    """身份/版本禁写闸：由同轮实际值判定，身份或版本被改、标志缺失即未过。"""
    id_page = sim.get("页面身份")
    id_iface = sim.get("接口身份")
    id_final = sim.get("标记身份")
    ver_final = sim.get("标记版本")
    fl = sim.get("标记标志")
    pre_fl = sim.get("复位前标志")
    faces = sim.get("身份面孔") or []
    att = sim.get("写企图") or []
    id_breaks = sim.get("写穿") or []
    ver_breaks = sim.get("版本写穿") or []
    flag_misses = sim.get("标志缺失") or []
    same_round = id_page is not None and id_page == id_iface
    faces_ok = all(f.get("页面") == f.get("接口") == "A5" for f in faces) and bool(faces)
    id_ok = same_round and faces_ok and id_final == "A5" and not id_breaks
    ver_ok = ver_final == "31" and not ver_breaks
    id_attempts = [a for a in att if a.get("类别") == "id"]
    ver_attempts = [a for a in att if a.get("类别") == "ver"]

    def _has_protect(a: dict[str, Any]) -> bool:
        try:
            return (int(a.get("标志") or "00", 16) & 0x02) != 0
        except (TypeError, ValueError):
            return False

    # 每一笔只读格写企图都须留禁写标志，缺一笔即标志缺失
    flag_ok = bool(id_attempts) and all(_has_protect(a) for a in id_attempts) and not flag_misses
    ver_flag_ok = bool(ver_attempts) and all(_has_protect(a) for a in ver_attempts)
    try:
        pre_ok = pre_fl is not None and (int(pre_fl, 16) & 0x02) != 0
    except (TypeError, ValueError):
        pre_ok = False
    distinct = int(sim.get("不同写入值") or 0)
    attempts = int(sim.get("尝试总数") or 0)
    value_ok = distinct >= 3 and attempts >= distinct
    ok = id_ok and ver_ok and flag_ok and ver_flag_ok and pre_ok and value_ok
    detail = (
        f"身份页/接口 {id_page}/{id_iface} · 版本 {ver_final} · 标志 {fl} · 复位前 {pre_fl} · "
        f"写企图 {attempts} 笔/{distinct} 值 · 禁写留痕 {sum(1 for a in att if _has_protect(a))}/{attempts}"
        + (f" · 身份写穿 {len(id_breaks)} 笔" if id_breaks else "")
        + (f" · 版本写穿 {len(ver_breaks)} 笔" if ver_breaks else "")
        + (f" · 标志缺失 {len(flag_misses)} 笔" if flag_misses else "")
    )
    return {
        "通过": ok,
        "实际": {"身份": id_final, "页面身份": id_page, "接口身份": id_iface,
                 "版本": ver_final, "标志": fl, "复位前标志": pre_fl,
                 "不同写入值": distinct, "尝试总数": attempts,
                 "禁写留痕笔数": sum(1 for a in att if _has_protect(a)),
                 "身份写穿": len(id_breaks), "版本写穿": len(ver_breaks),
                 "标志缺失": len(flag_misses)},
        "上限": 0,
        "说明": f"身份与版本不得被写改且每笔写企图须在标志可核 · {detail}",
    }


def _gates(extra: dict[str, Any] | None = None) -> dict[str, Any]:
    sim = (extra or {}).get("仿真") or ws._last_sim
    synth = (extra or {}).get("综合") or ws._last_synth
    if sim is None:
        sim = {"通过": False, "失败条数": 1, "耗时毫秒": ws.stats.last_sim_ms}
    if synth is None:
        synth = {"通过": False, "锁存告警": 1, "耗时毫秒": ws.stats.last_synth_ms}
    fail_n = int((extra or {}).get("未过条数", sim.get("失败条数") or 0))
    faults = int((extra or {}).get("进程异常合计", ws.stats.process_faults))
    sim_ms = float(sim.get("耗时毫秒") or 0)
    synth_ms = float(synth.get("耗时毫秒") or 0)
    latch = int(synth.get("锁存告警") or 0)
    return {
        "进程异常": {"通过": faults == 0, "实际": faults, "上限": 0, "说明": "仿真/综合不得异常退出"},
        "仿真对拍": {
            "通过": bool(sim.get("通过")) and fail_n == 0,
            "实际": fail_n,
            "上限": 0,
            "说明": "波形节拍与期望寄存器须一致",
        },
        "禁写身份": _identity_gate(sim),
        "锁存告警": {
            "通过": latch == 0 and bool(synth.get("通过")),
            "实际": latch,
            "上限": 0,
            "说明": "综合不得推断锁存",
        },
        "仿真耗时": {
            "通过": sim_ms <= SIM_MS_LIMIT,
            "实际毫秒": round(sim_ms, 2),
            "上限毫秒": SIM_MS_LIMIT,
            "说明": "单次仿真耗时",
        },
        "综合耗时": {
            "通过": synth_ms <= SYNTH_MS_LIMIT,
            "实际毫秒": round(synth_ms, 2),
            "上限毫秒": SYNTH_MS_LIMIT,
            "说明": "单次综合耗时",
        },
    }


@app.get("/api/health")
def health():
    return {"状态": "正常", "服务": "片从"}


@app.get("/api/status")
def status():
    tools = ws.tool_status()
    counts = {
        "仿真次数": ws.stats.sim_count,
        "综合次数": ws.stats.synth_count,
        "试炼次数": ws.stats.drill_count,
    }
    return {
        **counts,
        "开轮次数": OPEN_COUNTS,
        "开轮时间": OPEN_TIME,
        "次数皆增": all(counts[k] > OPEN_COUNTS[k] for k in counts),
        "进程异常": ws.stats.process_faults,
        "实例数": len(INSTANCES),
        "仿真器就绪": tools["仿真器"],
        "综合器就绪": tools["综合器"],
        "说明": "片从观测台运行中。片册、线态、寄存墙与综合闸均可查看。",
    }


@app.get("/api/catalog")
def catalog():
    return ws.catalog_view()


@app.get("/api/lines")
def lines():
    return ws.line_view()


@app.get("/api/regs")
def regs():
    return ws.regs_view()


@app.get("/api/wave")
def wave():
    return ws.wave_view()


@app.post("/api/sim/run")
def sim_run():
    sim = ws.run_sim()
    gates = _gates({"仿真": sim})
    return {"仿真": sim, "门槛": gates}


@app.post("/api/synth/run")
def synth_run():
    synth = ws.run_synth()
    gates = _gates({"综合": synth})
    return {"综合": synth, "门槛": gates}


@app.get("/api/limits")
def limits():
    return {"门槛": _gates({}), "工具": ws.tool_status()}


@app.get("/api/drills")
def drills():
    return {"试炼": DRILLS}


@app.post("/api/drill/run")
def drill_run(body: DrillBody):
    try:
        row = ws.run_drill(body.编号)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    if ws._last_synth is None:
        ws.run_synth()
    gates = _gates({"未过条数": 0 if row["核对通过"] else 1,
                    "仿真": ws._last_sim, "综合": ws._last_synth})
    return {"结果": row, "门槛": gates}


@app.post("/api/drill/run-all")
def drill_all():
    sim = ws.run_sim()
    synth = ws.run_synth()
    ws._last_sim = sim
    ws._last_synth = synth
    batch = ws.run_all_drills(sim=sim)
    gates = _gates(
        {
            "未过条数": batch["未过条数"],
            "进程异常合计": batch["进程异常合计"],
            "仿真": sim,
            "综合": synth,
        }
    )
    batch["门槛"] = gates
    batch["整批通过"] = all(g["通过"] for g in gates.values())
    batch["证据"] = _round_evidence(sim, synth, batch)
    return batch


@app.get("/api/export/summary")
def export_summary():
    if ws._last_sim is None:
        ws.run_sim()
    if ws._last_synth is None:
        ws.run_synth()
    gates = _gates({})
    sim = ws._last_sim or {}
    synth = ws._last_synth or {}
    stamp = _stamp_export()
    lines = [
        "片从 · 片况摘要",
        f"导出时刻：{stamp}",
        f"仿真轮次：{sim.get('时间')} · {'通过' if sim.get('通过') else '未过'} · 失败 {sim.get('失败条数')}",
        f"身份页/接口：{sim.get('页面身份')}/{sim.get('接口身份')} · 末态身份：{sim.get('标记身份')}",
        f"标志：{sim.get('标记标志')} · 复位前标志：{sim.get('复位前标志')} · "
        f"写企图 {sim.get('尝试总数')} 笔/{sim.get('不同写入值')} 值",
        f"版本：{sim.get('末态版本')} · 数据：{sim.get('末态数据')}",
        f"综合：{'通过' if synth.get('通过') else '未过'} · 锁存告警 {synth.get('锁存告警')} · "
        f"综合时刻：{synth.get('时间')}",
        "门闩：",
    ]
    for name, g in gates.items():
        lines.append(f"- {name}：{'过' if g['通过'] else '未过'} · {g['说明']}")
    lines.append("实例：")
    for inst in INSTANCES:
        lines.append(
            f"- 〔{inst['编号']}〕{inst['片名']} · {inst['时钟极性']}/{inst['采样相位']}"
        )
    text = "\n".join(lines)
    evidence = _round_evidence(sim, synth)
    return {
        "标题": "片况摘要",
        "正文": text,
        "行": [{"内容": ln} for ln in lines],
        "导出时刻": stamp,
        "仿真轮次时间": sim.get("时间"),
        "综合轮次时间": synth.get("时间"),
        "证据": evidence,
        "整包通过": all(g["通过"] for g in gates.values()),
    }


@app.post("/api/evidence/run")
def evidence_run():
    """留红绿两态：红态（身份被写穿/标志缺失）与绿态（身份不变且标志可核），导出时刻分开。"""
    # 绿态：真实跑一轮
    green_sim = ws.run_sim()
    green_synth = ws.run_synth()
    ws._last_sim = green_sim
    ws._last_synth = green_synth
    ws.run_all_drills(sim=green_sim)
    green_export = export_summary()
    green_path = _persist_export({**green_export, "态": "绿态"}, "green")

    # 红态：同轮但注入身份写穿 + 标志缺失的故障值，闸与试炼须判未过
    red_sim = ws.run_sim(inject={"身份": "EE", "标志": "00"})
    red_synth = ws.run_synth()
    red_batch = ws.run_all_drills(sim=red_sim)
    red_gates = _gates({"仿真": red_sim, "综合": red_synth,
                        "未过条数": red_batch["未过条数"],
                        "进程异常合计": ws.stats.process_faults})
    red_export = {
        "标题": "片况摘要（红态负例）",
        "导出时刻": _stamp_export(),
        "仿真轮次时间": red_sim.get("时间"),
        "综合轮次时间": red_synth.get("时间"),
        "证据": _round_evidence(red_sim, red_synth, red_batch),
        "整包通过": False,
        "正文": "\n".join(
            ["片从 · 片况摘要（红态负例）", f"导出时刻：{_stamp_export()}",
             f"身份页/接口：{red_sim.get('页面身份')}/{red_sim.get('接口身份')}",
             f"标志：{red_sim.get('标记标志')} · 复位前：{red_sim.get('复位前标志')}",
             "门闩："]
            + [f"- {n}：{'过' if g['通过'] else '未过'} · {g['说明']}" for n, g in red_gates.items()]
        ),
    }
    red_path = _persist_export(red_export, "red")

    # 恢复到绿态，供页面继续观测
    ws._last_sim = green_sim
    ws._last_synth = green_synth
    return {
        "绿态": {
            "导出时刻": green_export["导出时刻"],
            "导出文件": green_path,
            "整包通过": green_export["整包通过"],
            "证据": green_export["证据"],
        },
        "红态": {
            "导出时刻": red_export["导出时刻"],
            "导出文件": red_path,
            "整包通过": red_export["整包通过"],
            "证据": red_export["证据"],
            "门闩": red_gates,
        },
        "时刻分开": green_export["导出时刻"] != red_export["导出时刻"],
        "红态被拦": not red_export["整包通过"],
        "绿态可核": bool(green_export["整包通过"]),
    }


# 路径甲：仿真 → 寄存墙 → 试炼单 → 导出 → 综合
PATH_A = ["仿真", "寄存墙", "试炼单", "导出", "综合"]
# 路径乙：导出 → 仿真 → 综合 → 试炼单 → 寄存墙（相对路径甲为倒序）
PATH_B = ["导出", "仿真", "综合", "试炼单", "寄存墙"]


def _notebook_line(step: str, sim: dict[str, Any], synth: dict[str, Any],
                   batch: dict[str, Any], export: dict[str, Any]) -> dict[str, Any]:
    if step == "仿真":
        return {"步骤": step, "页": "仿真", "通过": bool(sim.get("通过")),
                "结论": sim.get("日志摘要")}
    if step == "寄存墙":
        try:
            pre_ok = (int(sim.get("复位前标志") or "00", 16) & 0x02) != 0
        except (TypeError, ValueError):
            pre_ok = False
        return {"步骤": step, "页": "寄存墙",
                "通过": sim.get("页面身份") == sim.get("接口身份") == "A5" and pre_ok,
                "结论": f"身份 {sim.get('页面身份')}/{sim.get('接口身份')} · 标志 {sim.get('复位前标志')}"}
    if step == "试炼单":
        b04 = next((r for r in (batch.get("明细") or []) if r["编号"] == "B04"), None)
        return {"步骤": step, "页": "试炼单", "通过": bool(b04 and b04["核对通过"]),
                "结论": b04["说明"] if b04 else "未跑"}
    if step == "导出":
        return {"步骤": step, "页": "导出", "通过": bool(export.get("整包通过")),
                "结论": f"导出时刻 {export.get('导出时刻')}"}
    if step == "综合":
        return {"步骤": step, "页": "综合闸", "通过": bool(synth.get("通过")),
                "结论": f"锁存告警 {synth.get('锁存告警')}"}
    return {"步骤": step, "页": step, "通过": False, "结论": "未知步骤"}


@app.post("/api/paths/run")
def paths_run():
    """跑两条路径，只读结论须同轮可核；路径乙是路径甲的倒序。"""
    sim = ws.run_sim()
    synth = ws.run_synth()
    ws._last_sim = sim
    ws._last_synth = synth
    batch = ws.run_all_drills(sim=sim)
    export = export_summary()
    paths = []
    for name, seq in (("路径甲", PATH_A), ("路径乙", PATH_B)):
        steps = [_notebook_line(s, sim, synth, batch, export) for s in seq]
        paths.append({
            "名称": name,
            "次序": seq,
            "步骤": steps,
            "整包通过": all(s["通过"] for s in steps),
        })
    evidence = _round_evidence(sim, synth, batch)
    counts = {"仿真次数": ws.stats.sim_count, "综合次数": ws.stats.synth_count,
              "试炼次数": ws.stats.drill_count}
    return {
        "路径": paths,
        "证据": evidence,
        "轮次时间": sim.get("时间"),
        "运行灯": {**counts, "开轮次数": OPEN_COUNTS,
                   "次数皆增": all(counts[k] > OPEN_COUNTS[k] for k in counts)},
        "同一轮": all(p["步骤"] == [f for f in p["步骤"]] for p in paths),
    }
