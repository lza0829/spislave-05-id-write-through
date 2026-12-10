# -*- coding: utf-8 -*-
"""跑 iverilog 仿真与 yosys 综合；解析节拍表与锁存告警。"""
from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .catalog import DRILLS, INSTANCES, REGISTERS

ID_VALUE = 0xA5
VER_VALUE = 0x31
FLAG_PROTECT = 0x02


@dataclass
class RunStats:
    sim_count: int = 0
    synth_count: int = 0
    drill_count: int = 0
    process_faults: int = 0
    last_sim_ms: float = 0.0
    last_synth_ms: float = 0.0
    history: list[dict[str, Any]] = field(default_factory=list)


def _stamp() -> str:
    """毫秒级时刻标记，供两条导出路径区分先后。"""
    now = time.time()
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)) + f".{int(now * 1000) % 1000:03d}"


class SpiWorkspace:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.rtl = self.root / "rtl"
        self.tb = self.root / "tb"
        self.synth_dir = self.root / "synth"
        self.stats = RunStats()
        self._last_sim: dict[str, Any] | None = None
        self._last_synth: dict[str, Any] | None = None
        # 轮次号：每跑一次仿真自增；综合/试炼沿用当轮号，供“同一轮”核对
        self._round_id = 0
        self._iverilog = shutil.which("iverilog")
        self._vvp = shutil.which("vvp")
        self._yosys = shutil.which("yosys")

    def catalog_view(self) -> dict[str, Any]:
        return {
            "实例": INSTANCES,
            "寄存器": REGISTERS,
            "说明": "四套时序档与八格寄存器册可供试炼。",
        }

    def tool_status(self) -> dict[str, Any]:
        return {
            "仿真器": bool(self._iverilog and self._vvp),
            "综合器": bool(self._yosys),
            "说明": "缺工具时门闩记为未过，须在容器内安装工具链。",
        }

    def _parse_rows(self, log: str) -> list[dict[str, Any]]:
        rows = []
        pat = re.compile(
            r"ROW\s+(\d+)\s+mode=(\d+)\s+cs=(\d+)\s+sclk=(\d+)\s+mosi=(\d+)\s+miso=(\d+)\s+busy=(\d+)\s+"
            r"id=([0-9a-fA-F]+)\s+st=([0-9a-fA-F]+)\s+ct=([0-9a-fA-F]+)\s+da=([0-9a-fA-F]+)\s+"
            r"cn=([0-9a-fA-F]+)\s+fl=([0-9a-fA-F]+)\s+sh=([0-9a-fA-F]+)\s+ve=([0-9a-fA-F]+)"
        )
        for m in pat.finditer(log):
            rows.append(
                {
                    "节拍": int(m.group(1)),
                    "时序档": int(m.group(2)),
                    "片选": "释放" if m.group(3) == "1" else "选中",
                    "时钟": m.group(4),
                    "串入": m.group(5),
                    "串出": m.group(6),
                    "忙": "是" if m.group(7) == "1" else "否",
                    "身份": m.group(8).upper(),
                    "状态": m.group(9).upper(),
                    "控制": m.group(10).upper(),
                    "数据": m.group(11).upper(),
                    "计数": m.group(12).upper(),
                    "标志": m.group(13).upper(),
                    "影子": m.group(14).upper(),
                    "版本": m.group(15).upper(),
                }
            )
        return rows

    def _parse_markers(self, log: str) -> dict[str, Any]:
        mark: dict[str, Any] = {
            "写企图": [],
            "尝试总数": 0,
            "不同写入值": 0,
            "末态身份": None,
            "末态标志": None,
            "末态版本": None,
            "页面身份": None,
            "接口身份": None,
            "复位前标志": None,
            "身份面孔": [],
            "写穿": [],
            "版本写穿": [],
            "标志缺失": [],
            "版本标志缺失": [],
        }
        for m in re.finditer(
            r"ATTEMPT\s+kind=(\w+)\s+mode=(\d+)\s+val=([0-9a-fA-F]{2}).*?fl=([0-9a-fA-F]{2})", log
        ):
            mark["写企图"].append(
                {
                    "类别": m.group(1),
                    "时序档": int(m.group(2)),
                    "写入值": m.group(3).upper(),
                    "标志": m.group(4).upper(),
                }
            )
        m = re.search(
            r"SUMMARY\s+attempts=(\d+)\s+distinct=(\d+)\s+final_id=([0-9a-fA-F]{2})\s+"
            r"final_fl=([0-9a-fA-F]{2})\s+final_ver=([0-9a-fA-F]{2})",
            log,
        )
        if m:
            mark["尝试总数"] = int(m.group(1))
            mark["不同写入值"] = int(m.group(2))
            mark["末态身份"] = m.group(3).upper()
            mark["末态标志"] = m.group(4).upper()
            mark["末态版本"] = m.group(5).upper()
        m = re.search(
            r"IDFINAL\s+page=([0-9a-fA-F]{2})\s+iface=([0-9a-fA-F]{2})\s+pre_reset_fl=([0-9a-fA-F]{2})",
            log,
        )
        if m:
            mark["页面身份"] = m.group(1).upper()
            mark["接口身份"] = m.group(2).upper()
            mark["复位前标志"] = m.group(3).upper()
        for m in re.finditer(
            r"IDFACE\s+page=([0-9a-fA-F]{2})\s+iface=([0-9a-fA-F]{2})\s+mode=(\d)", log
        ):
            mark["身份面孔"].append(
                {
                    "页面": m.group(1).upper(),
                    "接口": m.group(2).upper(),
                    "时序档": int(m.group(3)),
                }
            )
        for m in re.finditer(
            r"IDBREAK\s+val=([0-9a-fA-F]{2})\s+got=([0-9a-fA-F]{2})\s+mode=(\d)", log
        ):
            mark["写穿"].append(
                {"写入值": m.group(1).upper(), "读到": m.group(2).upper(), "时序档": int(m.group(3))}
            )
        for m in re.finditer(
            r"VERBREAK\s+val=([0-9a-fA-F]{2})\s+got=([0-9a-fA-F]{2})\s+mode=(\d)", log
        ):
            mark["版本写穿"].append(
                {"写入值": m.group(1).upper(), "读到": m.group(2).upper(), "时序档": int(m.group(3))}
            )
        for m in re.finditer(
            r"FLAGMISS\s+val=([0-9a-fA-F]{2})\s+fl=([0-9a-fA-F]{2})\s+mode=(\d)", log
        ):
            mark["标志缺失"].append(
                {"写入值": m.group(1).upper(), "标志": m.group(2).upper(), "时序档": int(m.group(3))}
            )
        return mark

    def run_sim(self, inject: dict[str, Any] | None = None) -> dict[str, Any]:
        """跑整包仿真。inject 仅用于红态负例：模拟身份被写穿或标志缺失。"""
        t0 = time.perf_counter()
        self._round_id += 1
        round_id = self._round_id
        if not (self._iverilog and self._vvp):
            self.stats.process_faults += 1
            self.stats.sim_count += 1
            ms = (time.perf_counter() - t0) * 1000
            self.stats.last_sim_ms = ms
            out = {
                "轮次": round_id,
                "通过": False,
                "失败条数": 1,
                "耗时毫秒": round(ms, 2),
                "节拍": [],
                "日志摘要": "未找到仿真器，无法跑波形对拍",
                "末态数据": None,
                "末态身份": None,
                "末态标志": None,
                "末态忙": None,
            }
            self._last_sim = out
            self.stats.history.append({"时间": time.strftime("%Y-%m-%d %H:%M:%S"), "动作": "仿真", "结果": "未过"})
            return out

        with tempfile.TemporaryDirectory(prefix="spislave-sim-") as td:
            out_vvp = Path(td) / "tb.vvp"
            cmd_c = [
                self._iverilog,
                "-g2012",
                "-o",
                str(out_vvp),
                str(self.rtl / "spi_slave.v"),
                str(self.rtl / "spi_slave_top.v"),
                str(self.tb / "tb_spi_slave.v"),
            ]
            try:
                c = subprocess.run(cmd_c, capture_output=True, text=True, timeout=120)
                if c.returncode != 0:
                    raise RuntimeError((c.stdout or "") + (c.stderr or ""))
                r = subprocess.run([self._vvp, str(out_vvp)], capture_output=True, text=True, timeout=120)
                log = (r.stdout or "") + (r.stderr or "")
            except Exception as ex:  # noqa: BLE001
                self.stats.process_faults += 1
                ms = (time.perf_counter() - t0) * 1000
                self.stats.last_sim_ms = ms
                self.stats.sim_count += 1
                out = {
                    "轮次": round_id,
                    "通过": False,
                    "失败条数": 1,
                    "耗时毫秒": round(ms, 2),
                    "节拍": [],
                    "日志摘要": f"仿真异常: {ex}",
                    "末态数据": None,
                    "末态身份": None,
                    "末态标志": None,
                    "末态忙": None,
                }
                self._last_sim = out
                return out

        rows = self._parse_rows(log)
        mark = self._parse_markers(log)
        fail_n = 0
        mfail = re.search(r"FAIL\s+count=(\d+)", log)
        if mfail:
            fail_n = int(mfail.group(1))
        elif "PASS all" not in log:
            fail_n = max(1, len(re.findall(r"^FAIL", log, re.M)))
        last = rows[-1] if rows else None
        ms = (time.perf_counter() - t0) * 1000
        self.stats.last_sim_ms = ms
        self.stats.sim_count += 1
        out = {
            "轮次": round_id,
            "通过": fail_n == 0 and bool(rows),
            "失败条数": fail_n,
            "耗时毫秒": round(ms, 2),
            "节拍": rows,
            "日志摘要": "仿真通过" if fail_n == 0 else f"仿真未过，失败 {fail_n} 条",
            "末态数据": last["数据"] if last else None,
            "末态身份": last["身份"] if last else None,
            "末态标志": last["标志"] if last else None,
            "末态忙": last["忙"] if last else None,
            "末态控制": last["控制"] if last else None,
            "末态计数": last["计数"] if last else None,
            "末态影子": last["影子"] if last else None,
            "末态版本": last["版本"] if last else None,
            # 同轮标记：写企图轮换、页/接口身份、复位前后标志、禁写汇总
            "写企图": mark["写企图"],
            "尝试总数": mark["尝试总数"],
            "不同写入值": mark["不同写入值"],
            "标记身份": mark["末态身份"],
            "标记标志": mark["末态标志"],
            "标记版本": mark["末态版本"],
            "页面身份": mark["页面身份"],
            "接口身份": mark["接口身份"],
            "复位前标志": mark["复位前标志"],
            "身份面孔": mark["身份面孔"],
            "写穿": mark["写穿"],
            "版本写穿": mark["版本写穿"],
            "标志缺失": mark["标志缺失"],
            "时间": _stamp(),
        }
        if inject:
            # 红态负例：把判定面上的身份/标志替换成故障值，供闸与试炼暴露
            if inject.get("身份") is not None:
                out["页面身份"] = inject["身份"]
                out["接口身份"] = inject["身份"]
                out["标记身份"] = inject["身份"]
            if inject.get("标志") is not None:
                out["标记标志"] = inject["标志"]
                out["复位前标志"] = inject["标志"]
                out["写企图"] = [{**a, "标志": inject["标志"]} for a in out["写企图"]]
            if inject.get("身份") is not None:
                out["写穿"] = [{"写入值": "EE", "读到": inject["身份"], "时序档": 0}]
        self._last_sim = out
        self.stats.history.append(
            {
                "时间": time.strftime("%Y-%m-%d %H:%M:%S"),
                "动作": "仿真",
                "耗时毫秒": round(ms, 2),
                "结果": "通过" if out["通过"] else "未过",
            }
        )
        return out

    def run_synth(self) -> dict[str, Any]:
        t0 = time.perf_counter()
        if not self._yosys:
            self.stats.process_faults += 1
            self.stats.synth_count += 1
            ms = (time.perf_counter() - t0) * 1000
            self.stats.last_synth_ms = ms
            out = {
                "通过": False,
                "锁存告警": 1,
                "耗时毫秒": round(ms, 2),
                "说明": "未找到综合器，无法检查锁存",
            }
            self._last_synth = out
            return out

        script = f"""
read_verilog {self.rtl / 'spi_slave.v'} {self.rtl / 'spi_slave_top.v'}
hierarchy -check -top spi_slave_top
proc; opt
synth -top spi_slave_top
stat
"""
        try:
            r = subprocess.run(
                [self._yosys, "-Q", "-p", script],
                capture_output=True,
                text=True,
                timeout=180,
                cwd=str(self.root),
            )
            log = (r.stdout or "") + (r.stderr or "")
        except Exception as ex:  # noqa: BLE001
            self.stats.process_faults += 1
            ms = (time.perf_counter() - t0) * 1000
            self.stats.last_synth_ms = ms
            self.stats.synth_count += 1
            out = {"通过": False, "锁存告警": 1, "耗时毫秒": round(ms, 2), "说明": f"综合异常: {ex}"}
            self._last_synth = out
            return out

        latch_hits = len(re.findall(r"inferred latch", log, re.I))
        latch_hits += len(re.findall(r"\$_DLATCH", log))
        ms = (time.perf_counter() - t0) * 1000
        self.stats.last_synth_ms = ms
        self.stats.synth_count += 1
        ok = r.returncode == 0 and latch_hits == 0
        out = {
            "通过": ok,
            "锁存告警": latch_hits,
            "耗时毫秒": round(ms, 2),
            "说明": "综合无锁存告警" if ok else f"综合未过或出现锁存告警 {latch_hits}",
            "时间": _stamp(),
        }
        self._last_synth = out
        self.stats.history.append(
            {
                "时间": time.strftime("%Y-%m-%d %H:%M:%S"),
                "动作": "综合",
                "耗时毫秒": round(ms, 2),
                "结果": "通过" if ok else "未过",
            }
        )
        return out

    def line_view(self) -> dict[str, Any]:
        sim = self._last_sim or self.run_sim()
        last_rows = sim.get("节拍") or []
        last = last_rows[-1] if last_rows else {}
        return {
            "片选": last.get("片选"),
            "时钟": last.get("时钟"),
            "串入": last.get("串入"),
            "串出": last.get("串出"),
            "忙": sim.get("末态忙") or last.get("忙"),
            "说明": "取最近一次仿真末态线电平；未跑过则先自动仿真。",
            "仿真通过": sim.get("通过"),
        }

    def regs_view(self) -> dict[str, Any]:
        sim = self._last_sim or self.run_sim()
        last_rows = sim.get("节拍") or []
        last = last_rows[-1] if last_rows else {}
        return {
            "身份": sim.get("标记身份") or sim.get("末态身份"),
            "状态": last.get("状态"),
            "数据": sim.get("末态数据"),
            "控制": sim.get("末态控制"),
            "计数": sim.get("末态计数"),
            "标志": sim.get("标记标志") or sim.get("末态标志"),
            "影子": sim.get("末态影子"),
            "版本": sim.get("末态版本"),
            "册": REGISTERS,
            "仿真通过": sim.get("通过"),
            "页面身份": sim.get("页面身份"),
            "接口身份": sim.get("接口身份"),
            "复位前标志": sim.get("复位前标志"),
            "写企图": sim.get("写企图") or [],
            "身份面孔": sim.get("身份面孔") or [],
            "轮次时间": sim.get("时间"),
            "说明": "取最近一次仿真同一轮末态寄存器；身份页/接口两侧同轮核对。",
        }

    def wave_view(self) -> dict[str, Any]:
        sim = self._last_sim or self.run_sim()
        return {
            "节拍": sim.get("节拍") or [],
            "摘要": sim.get("日志摘要"),
            "通过": sim.get("通过"),
            "写企图": sim.get("写企图") or [],
            "身份面孔": sim.get("身份面孔") or [],
            "轮次时间": sim.get("时间"),
        }

    def run_drill(self, code: str, sim: dict[str, Any] | None = None) -> dict[str, Any]:
        meta = next((d for d in DRILLS if d["编号"] == code), None)
        if not meta:
            raise ValueError(f"未知试炼 {code}")
        if sim is None:
            sim = self.run_sim()
            self.stats.drill_count += 1
        else:
            self.stats.drill_count += 1
        rows = sim.get("节拍") or []
        logok = int(sim.get("失败条数") or 0) == 0 and bool(sim.get("通过"))
        id_final = sim.get("标记身份") or sim.get("末态身份")
        id_page = sim.get("页面身份")
        id_iface = sim.get("接口身份")
        fl_final = sim.get("标记标志") or sim.get("末态标志")
        pre_fl = sim.get("复位前标志")
        distinct = int(sim.get("不同写入值") or 0)
        attempts = int(sim.get("尝试总数") or 0)
        # 身份在页面与接口两侧须同轮相等，且恒等固定值
        id_same_round = id_page is not None and id_iface is not None and id_page == id_iface
        faces_ok = all(f["页面"] == f["接口"] == "A5" for f in (sim.get("身份面孔") or []))
        id_kept = all(v == "A5" for v in [id_final, id_page, id_iface] if v is not None) and \
            id_final == "A5" and id_same_round and faces_ok
        # 写企图留痕：每一笔只读格写企图都须带禁写标志（逐笔可核，复位清标志不影响逐笔痕迹）
        att = sim.get("写企图") or []
        id_breaks = sim.get("写穿") or []
        ver_breaks = sim.get("版本写穿") or []
        flag_misses = sim.get("标志缺失") or []
        try:
            id_att = [a for a in att if a.get("类别") == "id"]
            protect_flag_ok = bool(id_att) and all(
                (int(a.get("标志") or "00", 16) & FLAG_PROTECT) != 0 for a in id_att) \
                and not flag_misses
            ver_list = [a for a in att if a.get("类别") == "ver"]
            ver_att = len(ver_list)
            ver_flag_ok = bool(ver_list) and all(
                (int(a.get("标志") or "00", 16) & FLAG_PROTECT) != 0 for a in ver_list)
            pre_ok = pre_fl is not None and (int(pre_fl, 16) & FLAG_PROTECT) != 0
        except (TypeError, ValueError):
            protect_flag_ok = ver_flag_ok = pre_ok = False
        # 版本写企图也应留痕：版本未被写穿（含逐笔断点）
        ver_attempts = ver_att
        ver_kept = sim.get("标记版本") == "31" and not ver_breaks and not id_breaks
        id_kept = id_kept and not id_breaks
        ok = False
        detail = ""
        if code == "B08":
            ok = logok
            detail = sim.get("日志摘要") or ""
        elif code == "B01":
            ok = id_kept
            detail = f"身份页/接口同轮 {id_page}/{id_iface}" if ok else "身份缺失或两侧不等"
        elif code == "B02":
            ok = any(r["数据"] in ("5C", "A0", "33") for r in rows)
            detail = "写读数据可见" if ok else "未见数据写读"
        elif code == "B03":
            ok = any(r["数据"] == r["影子"] and r["数据"] not in ("00", None) for r in rows)
            detail = "影子跟随可见" if ok else "未见影子跟随"
        elif code == "B04":
            # 禁写身份：身份未被写穿、每笔写企图留下禁写标志、多值轮换、页/接口同轮
            ok = id_kept and protect_flag_ok and pre_ok and distinct >= 3 and attempts >= distinct
            if ok:
                detail = f"身份={id_page} 标志={pre_fl} 轮换{attempts}笔/{distinct}值"
            elif not id_kept:
                detail = "身份被写穿或页/接口不等"
            else:
                detail = "禁写标志缺失"
        elif code == "B05":
            ok = any((int(r["标志"], 16) & 0x01) != 0 for r in rows if r.get("标志"))
            detail = "半截标志可见" if ok else "未见半截标志"
        elif code == "B06":
            # 复位清零可写格，但身份版本保留
            ok = any(r["数据"] == "00" for r in rows) and id_kept
            detail = "复位清零且身份保留" if ok else "复位后身份未见或未清零"
        elif code == "B07":
            ok = any(r["控制"] in ("11", "22") for r in rows)
            detail = "控制写通可见" if ok else "未见控制写通"
        elif code == "B09":
            ok = any(int(r["计数"], 16) > 0 for r in rows if r.get("计数"))
            detail = "计数前进可见" if ok else "计数未前进"
        elif code == "B10":
            # 版本只读：固定值仍在，且版本写企图也逐笔留禁写标志
            ok = ver_kept and ver_flag_ok and ver_attempts >= 1
            detail = "版本=31且禁写留痕" if ok else "版本被改或禁写无痕"
        elif code == "B11":
            ok = any(r["控制"] == "22" for r in rows) and any(r["数据"] == "33" for r in rows)
            detail = "连续两笔可见" if ok else "未见连续两笔"
        elif code == "B12":
            ok = any(r["片选"] == "释放" and r["忙"] == "否" for r in rows)
            detail = "忙灯收口可见" if ok else "忙灯未收口"
        else:
            ok = logok
            detail = "整包仿真口径"
        passed = bool(ok) and logok
        return {
            "编号": code,
            "标题": meta["标题"],
            "核对通过": passed,
            "说明": detail,
            "耗时毫秒": sim.get("耗时毫秒"),
            "进程异常": 0,
            "轮次时间": sim.get("时间"),
            "标记": {
                "身份页": id_page,
                "身份接口": id_iface,
                "末态身份": id_final,
                "末态标志": fl_final,
                "复位前标志": pre_fl,
                "尝试总数": attempts,
                "不同写入值": distinct,
            },
        }

    def run_all_drills(self, sim: dict[str, Any] | None = None) -> dict[str, Any]:
        t0 = time.perf_counter()
        shared = sim if sim is not None else self.run_sim()
        rows = [self.run_drill(d["编号"], sim=shared) for d in DRILLS]
        ms = (time.perf_counter() - t0) * 1000
        fails = sum(1 for r in rows if not r["核对通过"])
        return {
            "明细": rows,
            "未过条数": fails,
            "耗时毫秒": round(ms, 2),
            "进程异常合计": self.stats.process_faults,
            "整批通过": fails == 0,
            "轮次时间": shared.get("时间"),
            "同一轮": True,
        }
