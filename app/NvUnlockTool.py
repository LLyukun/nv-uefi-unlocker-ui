# -*- coding: utf-8 -*-
"""
NV 开核工具 (NvUnlockTool)
GUI wrapper around nv-uefi-unlocker for GTX 16 / RTX 20 / RTX 30 / RTX 40 series:
SS/Quadro feature unlock for all four families, plus TPC (and whole-GPC) recovery on Turing.
Requires: Windows 10/11 x64, UEFI boot, admin rights (manifest requireAdministrator).
The sibling folder `nv-uefi-unlocker` supplies ssdiag + make-usbroot.ps1; replace its
contents to update.
"""
import os
import re
import sys
import json
import glob
import time
import shutil
import ctypes
import platform
import threading
import subprocess
import traceback
from pathlib import Path
from datetime import datetime

from PySide6.QtCore import Qt, QThread, Signal, QTimer, QSize
from PySide6.QtGui import QFont, QIcon, QTextCursor
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QLabel, QPushButton, QPlainTextEdit, QMessageBox, QFrame, QSizePolicy,
    QScrollArea, QDialog, QDialogButtonBox, QProgressBar, QFileDialog,
)

APP_NAME = "NV 开核工具"
APP_VER = "1.3.6"
CREATE_NO_WINDOW = 0x08000000

# ---------------------------------------------------------------- paths ------

def app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def resource_path(rel: str) -> Path:
    """定位随程序分发的资源（打包后位于 PyInstaller 的 _MEIPASS 临时目录）。"""
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return Path(base) / rel
    return Path(__file__).resolve().parent / rel


def load_icon() -> QIcon:
    for rel in ("assets/icon.ico", "assets/icon_256.png", "icon.ico"):
        p = resource_path(rel)
        try:
            if p.is_file():
                ic = QIcon(str(p))
                if not ic.isNull():
                    return ic
        except Exception:
            pass
    return QIcon()


def data_dir() -> Path:
    base = os.environ.get("ProgramData", r"C:\ProgramData")
    d = Path(base) / "NvUnlockTool"
    try:
        d.mkdir(parents=True, exist_ok=True)
    except Exception:
        d = Path(os.environ.get("TEMP", ".")) / "NvUnlockTool"
        d.mkdir(parents=True, exist_ok=True)
    return d


UNLOCKER_DIR = app_dir() / "nv-uefi-unlocker"
WORK_DIR = data_dir() / "work"
STATE_FILE = data_dir() / "state.json"

# ------------------------------------------------------------ families -----
# 每 TPC = 2 SM；Turing 每 SM 64 CUDA，Ampere GA10x / Ada 每 SM 128 CUDA。
# tpc_unlock：上游 loader 的 TPC 自动回收（tpc_unlock = all-off）仅在 Turing 上受支持；
# RTX 30（GA10x）默认载荷只支持 SS/Quadro，TPC 需实验性定制载荷；RTX 40（Ada）需系统内
# ssdiag --ovr-race 路线，固件默认路线不回收 TPC。
FAMILIES = {
    "tu10x": {"series": "RTX 20", "arch": "turing", "arch_cn": "Turing", "cuda_per_sm": 64,
              "tpc_unlock": True, "gpc_unlock": True, "label": "Turing · tu10x（RTX 20 系）"},
    "tu11x": {"series": "GTX 16", "arch": "turing", "arch_cn": "Turing", "cuda_per_sm": 64,
              "tpc_unlock": True, "gpc_unlock": True, "label": "Turing · tu11x（GTX 16 系）"},
    "ga102": {"series": "RTX 30", "arch": "ampere", "arch_cn": "Ampere", "cuda_per_sm": 128,
              "tpc_unlock": False, "gpc_unlock": False, "label": "Ampere · ga102（RTX 30 系）"},
    "ad102": {"series": "RTX 40", "arch": "ada", "arch_cn": "Ada", "cuda_per_sm": 128,
              "tpc_unlock": False, "gpc_unlock": False, "label": "Ada · ad102（RTX 40 系）"},
}

# 满 die 规格：每 GPC 的物理 TPC 宽度（与 ssdiag 的 die 表一致；AD103 的 GPC3 为 4 TPC）。
DIES = {
    "TU102": {"family": "tu10x", "widths": [6, 6, 6, 6, 6, 6],     "models": "RTX 2080 Ti / TITAN RTX"},
    "TU104": {"family": "tu10x", "widths": [4, 4, 4, 4, 4, 4],     "models": "RTX 2080 SUPER / 2080 / 2070 SUPER / 2060"},
    "TU106": {"family": "tu10x", "widths": [6, 6, 6],              "models": "RTX 2070 / 2060 SUPER / 2060"},
    "TU116": {"family": "tu11x", "widths": [4, 4, 4],              "models": "GTX 1660 Ti / 1660 SUPER / 1660 / 1650 SUPER"},
    "TU117": {"family": "tu11x", "widths": [4, 4],                 "models": "GTX 1650 / 1630 / MX"},
    "GA102": {"family": "ga102", "widths": [6] * 7,                "models": "RTX 3090 Ti / 3090 / 3080 Ti / 3080"},
    "GA103": {"family": "ga102", "widths": [5] * 6,                "models": "RTX 3080 Ti Laptop / 3060 Ti（GA103）"},
    "GA104": {"family": "ga102", "widths": [4] * 6,                "models": "RTX 3070 Ti / 3070 / 3060 Ti"},
    "GA106": {"family": "ga102", "widths": [5] * 3,                "models": "RTX 3060 / 3050 8GB"},
    "GA107": {"family": "ga102", "widths": [5] * 2,                "models": "RTX 3050 / 3050 Ti Laptop / 2050"},
    "AD102": {"family": "ad102", "widths": [6] * 12,               "models": "RTX 4090 / 4090 D"},
    "AD103": {"family": "ad102", "widths": [6, 6, 6, 4, 6, 6, 6], "models": "RTX 4080 SUPER / 4080 / 4070 Ti SUPER"},
    "AD104": {"family": "ad102", "widths": [6] * 5,                "models": "RTX 4070 Ti / 4070 SUPER / 4070"},
    "AD106": {"family": "ad102", "widths": [6] * 3,                "models": "RTX 4060 Ti / 4060 Ti 16GB / 4070 Laptop"},
    "AD107": {"family": "ad102", "widths": [4] * 3,                "models": "RTX 4060 / 4060 Laptop / 4050 Laptop"},
}


def dev_family(dev):
    """PCI device ID → make-usbroot 家族 token（与上游 Get-UnlockFamily 的分段一致）。"""
    try:
        n = int(str(dev), 16)
    except Exception:
        return ""
    if 0x1E02 <= n <= 0x1F80:
        return "tu10x"
    if 0x1F81 <= n <= 0x1FFF or 0x2182 <= n <= 0x21D1:
        return "tu11x"
    if 0x2200 <= n <= 0x223F or 0x2400 <= n <= 0x25FF:
        return "ga102"
    if 0x2600 <= n <= 0x28FF:
        return "ad102"
    return ""


def die_spec(die):
    """已知 die 的满规格；未知返回 None。"""
    info = DIES.get((die or "").upper())
    if not info:
        return None
    w = info["widths"]
    return {"family": info["family"], "widths": w, "gpc": len(w), "tpc": max(w),
            "full_tpc": sum(w), "full_sm": sum(w) * 2, "models": info.get("models", "")}


def layout_text(spec):
    w = spec["widths"]
    if len(set(w)) == 1:
        return f"{len(w)} GPC × {w[0]} TPC × 2 SM"
    return f"{len(w)} GPC（{'/'.join(str(x) for x in w)} TPC/GPC）× 2 SM"


def family_of_scan(d):
    """当前结果的家族 token（优先 die，其次 PCI device ID）。"""
    sp = die_spec(d.get("die"))
    if sp:
        return sp["family"]
    return dev_family(d.get("dev") or "")


def family_meta(token):
    return FAMILIES.get(token or "")


SUPPORTED_SERIES_TEXT = ("GTX 16 系（TU116/TU117）、RTX 20 系（TU102/TU104/TU106）、"
                         "RTX 30 系（GA102/GA103/GA104/GA106/GA107）、"
                         "RTX 40 系（AD102/AD103/AD104/AD106/AD107）")

# ---------------------------------------------------------------- utils ------

def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def run_hidden(args, cwd=None, timeout=300, enc=None):
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 0
    p = subprocess.run(args, cwd=str(cwd) if cwd else None, capture_output=True,
                       timeout=timeout, creationflags=CREATE_NO_WINDOW, startupinfo=si)
    def dec(b):
        if not b:
            return ""
        for e in ([enc] if enc else []) + ["utf-8", "mbcs", "gbk"]:
            try:
                return b.decode(e)
            except Exception:
                continue
        return b.decode("utf-8", "replace")
    return p.returncode, dec(p.stdout), dec(p.stderr)


def run_ps_text(script_text: str, extra_args=None, cwd=None, timeout=300):
    """Write an ASCII-only .ps1 (UTF-8 BOM) to the work dir and execute it."""
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    name = "ps_" + str(abs(hash(script_text)) % 10**8) + ".ps1"
    p = WORK_DIR / name
    p.write_bytes(b"\xef\xbb\xbf" + script_text.encode("utf-8"))
    args = ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(p)]
    if extra_args:
        args += [str(a) for a in extra_args]
    return run_hidden(args, cwd=cwd, timeout=timeout, enc="utf-8")


def run_ps_file(path, extra_args=None, cwd=None, timeout=300):
    args = ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(path)]
    if extra_args:
        args += [str(a) for a in extra_args]
    return run_hidden(args, cwd=cwd, timeout=timeout, enc="utf-8")


ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")


def _dec_console(b):
    """Decode a console/output byte chunk: UTF-8 first, then OEM code page (CP936/437), ANSI, GBK."""
    if not b:
        return ""
    for e in ("utf-8", "oem", "mbcs", "gbk"):
        try:
            return b.decode(e)
        except Exception:
            continue
    return b.decode("utf-8", "replace")


def run_ps_file_stream(path, extra_args=None, cwd=None, timeout=1200, on_line=None):
    """Run a PowerShell script and stream each output line to on_line as it arrives.
    Returns (returncode, collected_text, timed_out)."""
    args = ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(path)]
    if extra_args:
        args += [str(a) for a in extra_args]
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 0
    p = subprocess.Popen(args, cwd=str(cwd) if cwd else None, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, creationflags=CREATE_NO_WINDOW, startupinfo=si)
    state = {"timed_out": False}

    def _kill():
        state["timed_out"] = True
        try:
            p.kill()
        except Exception:
            pass

    timer = threading.Timer(timeout, _kill)
    timer.daemon = True
    timer.start()
    chunks = []
    try:
        for raw in iter(p.stdout.readline, b""):
            line = ANSI_RE.sub("", _dec_console(raw)).rstrip("\r\n")
            if not line.strip():
                continue
            chunks.append(line)
            if on_line:
                try:
                    on_line(line)
                except Exception:
                    pass
        p.wait()
    finally:
        timer.cancel()
        try:
            p.stdout.close()
        except Exception:
            pass
    rc = p.returncode if p.returncode is not None else -1
    return rc, "\n".join(chunks), state["timed_out"]


def parse_kv(text):
    kv = {}
    for line in text.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            k = k.strip().upper()
            if re.fullmatch(r"[A-Z_]+", k):
                kv[k] = v.strip()
    return kv


# ------------------------------------------------------- component lookup ----

def find_ssdiag():
    if not UNLOCKER_DIR.is_dir():
        return None
    cands = list(UNLOCKER_DIR.glob("ssdiag*.exe")) + list(UNLOCKER_DIR.glob("**/ssdiag*.exe"))
    uniq = []
    for c in cands:
        if c.is_file() and c not in uniq:
            uniq.append(c)
    if not uniq:
        return None

    def ver_key(p):
        m = re.findall(r"(\d+)\.(\d+)\.(\d+)", p.name)
        if m:
            return tuple(int(x) for x in m[-1])
        return (0, 0, 0)
    uniq.sort(key=ver_key, reverse=True)
    return uniq[0]


def find_make_script():
    p = UNLOCKER_DIR / "make-usbroot.ps1"
    return p if p.is_file() else None


def pkg_info():
    parts = []
    sd = find_ssdiag()
    parts.append("ssdiag " + (re.sub(r"^ssdiag-x86_64-windows-|\.exe$", "", sd.name) if sd else "缺失"))
    ms = find_make_script()
    parts.append("make-usbroot.ps1 就绪" if ms else "make-usbroot.ps1 缺失")
    return " · ".join(parts)


# ------------------------------------------------------------ ssdiag parse ---

def _hex(s):
    try:
        return int(s, 16)
    except Exception:
        return None


def parse_ssdiag(text: str) -> dict:
    d = {
        "raw": text, "driver_failed": False, "driver_fail_line": "",
        "gpu_name": "", "gpu_id": "", "dev": "", "die": "", "gpc_n": 0, "tpc_n": 0,
        "full_tpc": 0, "active_tpc": 0, "active_sm": 0, "off": 0, "def": 0, "rec": 0,
        "gpc_off": 0, "gpc_off_pos": [], "unknown_off": 0,
        "family": "", "arch": "", "series": "", "layout": "", "families": [], "all_devs": [],
        "family_line": "", "sm_per_tpc": 2,
        "matrix": [], "row_active": [], "off_pos": [],
        "verdict_raw": "", "verdict_state": "", "ss0": "", "ss1": "", "feat_plm": "",
        "plm_open": 0, "plm_unread": 0, "plm_closed": 0, "plm_total": 0,
        "en_sw": "", "reverse_pass": False, "reverse_line": "", "canary": "",
        "rebar_ok": False, "secure_boot": "", "gsp_mode": "", "gsp_raw": "",
        "driver": "", "driver_raw": "", "driver_short": "", "driver_ver4": "", "driver_date": "",
        "vbios": "", "rtd3": "", "platform_ok": True, "raw_lines": 0,
        "verify": {}, "gr_sum": 0, "gr_gpc_readable": "", "gr_status": "", "gr_match": False,
        "gr_line": "", "topo_ok": False, "plm_unread_names": [], "rebar_line": "", "live": "",
    }
    if not text:
        return d
    d["raw"] = text
    # 若输出带 ANSI 颜色码（例如在真实控制台运行并重定向），解析前先剥离
    text = re.sub(r"\x1b\[[0-9;]*m", "", text)
    lines = text.replace("\r\n", "\n").split("\n")
    d["raw_lines"] = len(lines)
    for ln in lines:
        s = ln.strip()
        if "StartService failed" in s:
            d["driver_failed"] = True
            d["driver_fail_line"] = s
        if s.startswith("GPU ") and ": " in s and " GPU " not in s[:5]:
            pass
    m = re.search(r"^GPU \d+:\s*(.+)$", text, re.M)
    if m:
        d["gpu_name"] = m.group(1).strip()
    m = re.search(r"^GPU \d+ PCI:\s*([0-9a-fA-F]{4}):([0-9a-fA-F]{4})", text, re.M)
    if m:
        d["gpu_id"] = f"{m.group(1).lower()}:{m.group(2).lower()}"
        d["dev"] = m.group(2).lower()
    # 机器上全部 NVIDIA 显卡的 device ID → 生成 make-usbroot 的 -Family 列表
    for pm in re.finditer(r"^GPU \d+ PCI:\s*[0-9a-fA-F]{4}:([0-9a-fA-F]{4})", text, re.M):
        dv = pm.group(1).lower()
        if dv not in d["all_devs"]:
            d["all_devs"].append(dv)
        ft = dev_family(dv)
        if ft and ft not in d["families"]:
            d["families"].append(ft)
    m = re.search(r"^GPU \d+ VBIOS:\s*(\S+)", text, re.M)
    if m:
        d["vbios"] = m.group(1)
    m = re.search(r"^GPU \d+ driver:\s*(.+)$", text, re.M)
    if m:
        raw = m.group(1).strip()
        d["driver"] = raw
        d["driver_raw"] = raw
        mv = re.search(r"(\d+\.\d+\.\d+\.\d+)", raw)
        if mv:
            d["driver_ver4"] = mv.group(1)
        ms = re.search(r"\((\d{2,3}\.\d{1,2})\)", raw)
        if ms:
            d["driver_short"] = ms.group(1)
        md = re.search(r"dated\s+(\d{1,2})-(\d{1,2})-(\d{4})", raw)
        if md:
            d["driver_date"] = f"{md.group(3)}-{int(md.group(1)):02d}-{int(md.group(2)):02d}"
        gm = re.search(r"EnableGpuFirmware\s*=\s*(\S+)", raw)
        if gm:
            val = gm.group(1).strip()
            if val.lower().startswith("unset") or val == "-":
                d["gsp_mode"] = "UNSET"
                d["gsp_raw"] = "未设置 EnableGpuFirmware（按驱动默认）"
            else:
                d["gsp_mode"] = "GSP" if val == "1" else ("LEGACY" if val == "0" else val)
                d["gsp_raw"] = ("GSP 模式（EnableGpuFirmware=1）" if val == "1"
                                else f"Legacy 模式（EnableGpuFirmware={val}）")
        elif "unset" in raw:
            d["gsp_mode"] = "UNSET"
            d["gsp_raw"] = "未设置 EnableGpuFirmware（按驱动默认）"
    m = re.search(r"^GPU \d+ RTD3:\s*(.+)$", text, re.M)
    if m:
        d["rtd3"] = m.group(1).strip()
    m = re.search(r"Secure Boot\s*=\s*(\w+)", text)
    if m:
        d["secure_boot"] = m.group(1)
    m = re.search(r"^GPU \d+ family:\s*(.+)$", text, re.M)
    if m:
        d["family_line"] = m.group(1).strip()
    # topology：ssdiag 0.9.x 输出 "DIE topology: <DIE> = ..."；Turing 检查段/旧版输出 "TPC die: <DIE> (...)"
    m = re.search(r"^\s*DIE topology:\s*([A-Za-z0-9_-]+)\s*=", text, re.M)
    if m and m.group(1).upper() != "UNKNOWN":
        d["die"] = m.group(1).upper()
    if not d["die"]:
        m2 = re.search(r"TPC die:\s*([A-Za-z0-9_-]+)", text)
        if m2:
            d["die"] = m2.group(1)
    spec = die_spec(d["die"])
    if spec:
        d["die"] = (d["die"] or "").upper()
        d["gpc_n"], d["tpc_n"] = spec["gpc"], spec["tpc"]
        d["full_tpc"], d["full_sm"] = spec["full_tpc"], spec["full_sm"]
        d["layout"] = layout_text(spec)
        d["family"] = spec["family"]
    else:
        m3 = re.search(r"DIE topology:[^\n]*?(\d+)\s*GPC\s*(?:x|×)\s*(\d+)\s*TPC\s*x\s*(\d+)\s*SM", text)
        if m3:
            d["gpc_n"], d["tpc_n"], d["sm_per_tpc"] = int(m3.group(1)), int(m3.group(2)), int(m3.group(3))
            d["full_tpc"] = d["gpc_n"] * d["tpc_n"]
            d["full_sm"] = d["full_tpc"] * 2
            d["layout"] = f"{d['gpc_n']} GPC × {d['tpc_n']} TPC × {d['sm_per_tpc']} SM"
        if not d["family"]:
            d["family"] = dev_family(d["dev"] or "")
    fam = FAMILIES.get(d["family"] or "")
    if fam:
        d["arch"], d["series"] = fam["arch"], fam["series"]
    # matrix rows
    for m in re.finditer(r"^\s*(GPC\d+)\s+((?:\[[^\]]+\]\s*)+)\s+(\d+)\s*TPC\s*/\s*(\d+)\s*SM([^\n]*)$", text, re.M):
        gname = m.group(1)
        cells = [c.strip() for c in re.findall(r"\[([^\]]+)\]", m.group(2))]
        toks = []
        for c in cells:
            cu = c.upper().replace(" ", "")
            if cu.startswith("ON"):
                toks.append("ON")
            elif "DEF" in cu:
                toks.append("DEF")
            elif "OFF" in cu:
                toks.append("OFF")
            elif "REC" in cu:
                toks.append("REC")
            else:
                toks.append("UNK")
        tail = m.group(5) or ""
        d["matrix"].append({"name": gname, "cells": toks, "active": int(m.group(3)), "sm": int(m.group(4)),
                            "gpc_disabled": "GPC disabled" in tail, "unmapped": "DEF/CP map n/a" in tail})
    if d["matrix"]:
        for gi, row in enumerate(d["matrix"]):
            for ti, t in enumerate(row["cells"]):
                if t == "OFF":
                    pos = f"{row['name']}.TPC{ti}"
                    if row.get("unmapped"):
                        # DEF/CP 映射不可读：只是 OFF 显示，不能当作健康候选
                        d["unknown_off"] += 1
                    elif row.get("gpc_disabled"):
                        # 整 GPC 关闭行：Turing 可用 gpc_unlock = all-off 与 TPC 层配对回收
                        d["gpc_off"] += 1
                        d["gpc_off_pos"].append(pos)
                    else:
                        d["off"] += 1
                        d["off_pos"].append(pos)
                elif t == "DEF":
                    d["def"] += 1
                elif t == "REC":
                    d["rec"] += 1
    m = re.search(r"total:\s*(\d+)/(\d+) TPC active\s*=\s*(\d+)/(\d+) SM", text)
    if m:
        d["active_tpc"] = int(m.group(1))
        d["full_tpc"] = d["full_tpc"] or int(m.group(2))
        d["active_sm"] = int(m.group(3))
        d["full_sm"] = d["full_sm"] or int(m.group(4))
    else:
        d["full_sm"] = d["full_tpc"] * 2
        if d["matrix"]:
            d["active_tpc"] = sum(r["active"] for r in d["matrix"])
            d["active_sm"] = d["active_tpc"] * 2
    # VERDICT
    vm = list(re.finditer(r"VERDICT\s*\[(\w+)\]:\s*(\S+)([^\n]*)", text))
    for m in vm:
        if m.group(1).lower() in ("turing",) or not d["verdict_state"]:
            d["verdict_raw"] = (m.group(2) + m.group(3)).strip()
            d["verdict_state"] = m.group(2)
    if not d["verdict_state"]:
        vm2 = re.search(r"^\s*VERDICT[^\n]*?:\s*(NOT_UNLOCKED|UNLOCKED)", text, re.M)
        if vm2:
            d["verdict_state"] = vm2.group(1)
            d["verdict_raw"] = vm2.group(0).strip()
    d["unlocked"] = d["verdict_state"].upper() == "UNLOCKED"
    # FEAT block (0x00409650= PLM, 0x00409664= SS0, 0x0040966c= SS1)
    m = (re.search(r"0x0*409664\s*=\s*(0x[0-9a-fA-F]+)", text)
         or re.search(r"SS0\s+0x[0-9a-fA-F]+=\s*(0x[0-9a-fA-F]+)", text)
         or re.search(r"\bSS0=(0x[0-9a-fA-F]+)", text))
    if m:
        d["ss0"] = m.group(1)
    m = (re.search(r"0x0*40966c\s*=\s*(0x[0-9a-fA-F]+)", text)
         or re.search(r"SS1\s+0x[0-9a-fA-F]+=\s*(0x[0-9a-fA-F]+)", text)
         or re.search(r"\bSS1=(0x[0-9a-fA-F]+)", text))
    if m:
        d["ss1"] = m.group(1)
    m = (re.search(r"0x0*409650\s*=\s*(0x[0-9a-fA-F]+)", text)
         or re.search(r"FEAT_PLM\s*=\s*(0x[0-9a-fA-F]+)", text)
         or re.search(r"\bFEAT_PLM=(0x[0-9a-fA-F]+)", text))
    if m:
        d["feat_plm"] = m.group(1)
    # PLM gates block
    m = re.search(r"PLM gates\s*\(([^)]*)\)", text)
    if m:
        gm = re.search(r"(\d+)/(\d+)\s*OPEN,\s*(\d+)\s*UNREADABLE,\s*(\d+)\s*CLOSED", m.group(1))
        if gm:
            d["plm_open"], d["plm_total"] = int(gm.group(1)), int(gm.group(2))
            d["plm_unread"], d["plm_closed"] = int(gm.group(3)), int(gm.group(4))
    # reverse shadow
    m = re.search(r"\[(PASS|FAIL)\]\s*TPC reverse shadow:\s*active_tpcs=(\d+)\s*active_sms=(\d+)\s*\(EN_SW_OVERRIDE=(0x[0-9a-fA-F]+)", text)
    if m:
        d["reverse_pass"] = m.group(1) == "PASS"
        d["reverse_line"] = m.group(0)
        d["en_sw"] = m.group(4)
        if not d["active_tpc"]:
            d["active_tpc"] = int(m.group(2))
            d["active_sm"] = int(m.group(3))
    m = re.search(r"EN_SW_OVERRIDE\s+0x[0-9a-f]+=\s*(0x[0-9a-fA-F]+)", text)
    if m and not d["en_sw"]:
        d["en_sw"] = m.group(1)
    if not d["en_sw"]:
        m = re.search(r"EN_SW_OVERRIDE\(0x[0-9a-fA-F]+\)=\s*(0x[0-9a-fA-F]+)", text)
        if m:
            d["en_sw"] = m.group(1)
    m = re.search(r"CANARY_A/B[^\n]*=\s*(\S+)/(\S+)\s*->\s*(\w+)", text)
    if m:
        d["canary"] = m.group(3)
    m = re.search(r"\[(PASS|FAIL)\]\s*ReBAR[^\n]*", text)
    if m:
        d["rebar_ok"] = m.group(1) == "PASS"
        d["rebar_line"] = m.group(0).strip()
    # 流水线校验（[PASS]/[FAIL] 条目）
    vf = {}
    for m in re.finditer(r"^\s*\[(PASS|FAIL)\]\s*(.+?)\s*$", text, re.M):
        lab = m.group(2)
        if lab.startswith("SS:"):
            vf["ss"] = m.group(1)
        elif lab.startswith("PLM gates"):
            vf["plm"] = m.group(1)
        elif lab.startswith("TPC reverse shadow") or lab.startswith("TPC scan"):
            vf["tpc"] = m.group(1)
        elif lab.startswith("ReBAR"):
            vf["rebar"] = m.group(1)
    d["verify"] = vf
    # GR 枚举交叉校验 / TOPO
    m = re.search(r"GR_UNIT_TPC sum=(\d+)\s*\(readable (\d+)/(\d+) GPCs\)\s+STATUS_OPT_TPC_GPC active=(\d+)/(\d+)\s*\(?(MATCH|MISMATCH)?\)?", text)
    if m:
        d["gr_sum"] = int(m.group(1))
        d["gr_gpc_readable"] = f"{m.group(2)}/{m.group(3)}"
        d["gr_status"] = f"{m.group(4)}/{m.group(5)}"
        d["gr_match"] = (m.group(6) or "") == "MATCH"
        d["gr_line"] = m.group(0)
    if re.search(r"TOPO CHECK:.*consistent", text):
        d["topo_ok"] = True
    for m in re.finditer(r"^\s*(\w+)\s*=\s*(0xbadf[0-9a-fA-F]+)\s*\[UNREADABLE", text, re.M):
        d["plm_unread_names"].append(m.group(1))
    return d


def _unlock_steps(turing):
    """部署步骤文案（Turing 需要 GSP；RTX 30/40 不需要强制 GSP）。"""
    if turing:
        reg = "  ② 显卡注册表设为 GSP 模式、关闭 RTD3 与快速启动（防止掉锁）；\n"
    else:
        reg = "  ② 显卡注册表关闭 RTD3 与快速启动（30/40 系无需强制 GSP，驱动模式保持原样）；\n"
    return ("点击“开始开核”将执行：\n"
            "  ① 在空闲磁盘空间新建 512 MB FAT32 分区 NVUEFI，写入由本机驱动固件生成的解锁器（含 GTX 16 / RTX 20 / 30 / 40 全家族载荷，同一分区可通用）；\n"
            + reg +
            "  ③ 添加固件启动项 NVUEFI-Unlocker 并置顶 —— 以后每次开机自动解锁（5 秒倒计时，按任意键可跳过）。\n"
            "完成后需要重启电脑一次。")


def classify(d: dict):
    """Return (kind, title, detail, color_key). kind in err/can/done/no."""
    if d.get("driver_failed"):
        return ("err", "驱动加载失败，无法读取核心状态",
                "ssdiag 的只读驱动被拦截：\n  " + d["driver_fail_line"] +
                "\n\n常见原因：腾讯电脑管家 / ACE 反作弊等安全软件拦截了临时内核驱动。\n"
                "请退出或暂停这些安全软件（或加入信任区）后点“重新检查”；如仍失败，重启后再试。", "err")
    if not d.get("gpu_name") and not d.get("matrix"):
        return ("err", "未检测到可读取的 NVIDIA 显卡",
                "ssdiag 没有返回显卡与核心信息。请确认显卡驱动已安装、且工具以管理员身份运行。", "err")
    die = d.get("die", "") or ""
    spec = die_spec(die)
    fam_tok = spec["family"] if spec else dev_family(d.get("dev") or "")
    fam = FAMILIES.get(fam_tok or "")
    name = short_gpu(d.get("gpu_name") or "") or "此显卡"
    if not spec or not fam:
        return ("no", f"此显卡不在支持范围（{die or name}）",
                f"检测到 {name}（芯片 {die or '未知'}）。\n本工具支持 {SUPPORTED_SERIES_TEXT}；\n"
                f"Pascal 及更早、GA100、RTX 50 系（Blackwell）不在支持范围。", "no")
    if not (d.get("matrix") or d.get("active_tpc")):
        return ("no", "未能读取核心矩阵",
                f"识别到芯片 {die}，但 ssdiag 没有返回 GPC/TPC 矩阵与活动核心数。\n"
                "请确认以管理员身份运行、未被安全软件拦截探针驱动；必要时重启后再试。", "no")
    full = d.get("full_tpc") or spec["full_tpc"]
    act = d.get("active_tpc") or 0
    sm = d.get("active_sm") or act * 2
    fsm = d.get("full_sm") or full * 2
    off = d.get("off") or 0
    gpc_off = d.get("gpc_off") or 0
    deff = d.get("def") or 0
    unl = bool(d.get("unlocked"))
    series, arch_cn, label = fam["series"], fam["arch_cn"], fam["label"]
    turing = fam["tpc_unlock"]
    reclaim = (off + gpc_off) if turing else 0
    pos = list(d.get("off_pos") or []) + (list(d.get("gpc_off_pos") or []) if turing else [])
    steps = _unlock_steps(turing)

    if full and act >= full and unl:
        det = ("所有核心均已激活，SS / Quadro 特性覆盖生效。\n"
               "本机每次开机都会由固件自动重新解锁（5 秒倒计时画面）；睡眠请避免使用，关机/重启均会重新自动解锁。") if turing else \
              (f"当前已满 die（{act}/{full} TPC = {sm}/{fsm} SM），SS / Quadro 特性覆盖已生效。\n"
               "本机每次开机都会由固件自动重新解锁（5 秒倒计时画面）；睡眠请避免使用，关机/重启均会重新自动解锁。")
        return ("done", f"已开核 · 满血（{act}/{full} TPC = {sm}/{fsm} SM）", det, "done")

    if turing:
        if reclaim > 0:
            pct = int(round(reclaim * 2 * 100.0 / max(1, sm)))
            pos_txt = "、".join(pos)
            gpc_note = ""
            if gpc_off > 0:
                gpc_note = (f"\n其中 {gpc_off} 个位于整组关闭的 GPC 行（{'、'.join(d.get('gpc_off_pos') or [])}）："
                            "会同时应用 gpc_unlock = all-off 与 tpc_unlock = all-off 两段式回收整组 GPC。")
            if not unl:
                return ("can", f"可以开核 —— 可回收 {reclaim} 个 TPC（+{reclaim * 2} SM）",
                        f"检测到 {reclaim} 个被熔丝关闭、但没有缺陷标记的健康 TPC：{pos_txt}。{gpc_note}\n"
                        f"当前 {act}/{full} TPC = {sm}/{fsm} SM；开核后预计达到 {full} TPC / {fsm} SM（约 +{pct}% 算力），并解锁 SS 速率 / Quadro 特性。\n\n"
                        + steps, "can")
            return ("can", f"已解锁特性，仍有 {reclaim} 个 TPC 可回收",
                    f"SS / Quadro 覆盖已生效，但 {pos_txt} 仍被关闭。{gpc_note}\n"
                    f"执行开核会补上 TPC 阶段：{act} → {full} TPC（{sm} → {fsm} SM）。完成后需重启一次。\n\n" + steps, "can")
        # Turing，但没有健康 OFF 可回收
        if unl:
            extra = (f"关闭的 {deff} 个 TPC 带缺陷 / 保护标记（[DEF]），强行开启有风险，本工具不会触碰。"
                     if deff else "当前没有可回收的健康 TPC。")
            return ("done", f"已解锁 · 特性生效（{act}/{full} TPC = {sm}/{fsm} SM）",
                    f"SS / Quadro 特性覆盖已生效；{extra}\n"
                    "本机每次开机都会由固件自动重新解锁（5 秒倒计时画面）。", "done")
        extra = (f"（关闭的 {deff} 个 TPC 带缺陷 / 保护标记 [DEF]，本工具不会触碰它们）"
                 if deff else "（未检测到健康 OFF 位置）")
        return ("can", "可以开核 —— 解锁 SS / Quadro 特性（核心数不变）",
                f"当前 {act}/{full} TPC = {sm}/{fsm} SM，没有可回收的健康 TPC {extra}。\n"
                f"开核会解锁 SS 速率 / Quadro 特性（Tensor 等性能路径），核心数保持 {act}/{full} TPC。\n\n" + steps, "can")

    # ---- RTX 30（Ampere GA10x）/ RTX 40（Ada）：默认固件路线只解锁 SS / Quadro 特性，不回收 TPC
    cuts = off + gpc_off + d.get("rec", 0)
    tpc_note = ""
    if cuts > 0:
        tpc_note = (f"\n矩阵中检测到 {off + gpc_off} 个关闭的 TPC（出厂屏蔽）、{d.get('rec', 0)} 个 [REC]；"
                    f"{series} 系默认固件路线不回收 TPC 核心，核心数保持 {act}/{full} TPC = {sm}/{fsm} SM。")
    elif deff > 0:
        tpc_note = (f"\n矩阵中检测到 {deff} 个带缺陷 / 保护标记的 TPC（[DEF]，不可开启）；"
                    f"{series} 系默认固件路线不回收 TPC 核心，核心数保持 {act}/{full} TPC = {sm}/{fsm} SM。")
    if unl:
        return ("done", f"已解锁 · 特性生效（{act}/{full} TPC = {sm}/{fsm} SM）",
                f"{label}：SS / Quadro 特性覆盖已生效（Tensor 等性能路径解锁）。{tpc_note}\n"
                "本机每次开机都会由固件自动重新解锁（5 秒倒计时画面）；睡眠请避免使用，关机/重启均会重新自动解锁。", "done")
    return ("can", f"可以开核 —— 解锁 SS / Quadro 特性（{series} {arch_cn}）",
            f"{label}：解锁 SS 速率 / Quadro 特性（Tensor 等性能路径），当前 VERDICT={d.get('verdict_state') or 'NOT_UNLOCKED'}。{tpc_note}\n\n"
            + steps, "can")


# --------------------------------------------------- performance position ---
# 参考卡（名称, CUDA 核心数, SM 数）：同一架构内按 CUDA 数线性换算。
# 每 SM CUDA：Turing 64；Ampere GA10x / Ada 128。
PERF_REFS = {
    "turing": [
        ("TITAN RTX", 4608, 72),
        ("RTX 2080 Ti", 4352, 68),
        ("RTX 2080 SUPER", 3072, 48),
        ("RTX 2080", 2944, 46),
        ("RTX 2070 SUPER", 2560, 40),
        ("RTX 2070", 2304, 36),
        ("RTX 2060 SUPER", 2176, 34),
        ("RTX 2060", 1920, 30),
        ("GTX 1660 Ti", 1536, 24),
        ("GTX 1660 SUPER", 1408, 22),
        ("GTX 1660", 1408, 22),
        ("GTX 1650 SUPER", 1280, 20),
        ("GTX 1650", 896, 14),
    ],
    "ampere": [
        ("RTX 3050 Laptop", 2048, 16),
        ("RTX 3050 6GB", 2304, 18),
        ("RTX 3050 8GB", 2560, 20),
        ("RTX 3060", 3584, 28),
        ("RTX 3060 Laptop", 3840, 30),
        ("RTX 3060 Ti", 4864, 38),
        ("RTX 3070 Laptop", 5120, 40),
        ("RTX 3070", 5888, 46),
        ("RTX 3070 Ti", 6144, 48),
        ("RTX 3080 Ti Laptop", 7424, 58),
        ("RTX 3080", 8704, 68),
        ("RTX 3080 12GB", 8960, 70),
        ("RTX 3080 Ti", 10240, 80),
        ("RTX 3090", 10496, 82),
        ("RTX 3090 Ti", 10752, 84),
    ],
    "ada": [
        ("RTX 4050 Laptop", 2560, 20),
        ("RTX 4060", 3072, 24),
        ("RTX 4060 Ti", 4352, 34),
        ("RTX 4070 Laptop", 4608, 36),
        ("RTX 4070", 5888, 46),
        ("RTX 4070 SUPER", 7168, 56),
        ("RTX 4080 Laptop", 7424, 58),
        ("RTX 4070 Ti", 7680, 60),
        ("RTX 4070 Ti SUPER", 8448, 66),
        ("RTX 4080", 9728, 76),
        ("RTX 4080 SUPER", 10240, 80),
        ("RTX 4090", 16384, 128),
    ],
}


def _equiv_for_cuda(cuda: int, refs):
    """返回 (等效参考卡名, 参考卡 CUDA 数, 百分比)。选“不小于当前 CUDA 的最小参考卡”，百分比落在 1~100。"""
    if cuda <= 0 or not refs:
        return ("", 0, 0)
    asc = sorted(refs, key=lambda x: x[1])
    pick = asc[-1]
    for ref in asc:
        if ref[1] >= cuda:
            pick = ref
            break
    name, rc, _ = pick
    pct = int(round(cuda * 100.0 / rc))
    if pct > 100:
        pct = 100
    return (name, rc, pct)


def _factory_ref(gpu_name: str, refs):
    """从出厂型号名里找出参考卡（用于计算“相比出厂提升”）。返回 (名称, CUDA)。"""
    up = (gpu_name or "").upper()
    if not up:
        return ("", 0)
    # 先匹配较长的名字（RTX 2070 SUPER 优先于 RTX 2070）
    for name, cuda, _sm in sorted(refs, key=lambda x: -len(x[0])):
        if name.upper() in up:
            return (name, cuda)
    return ("", 0)


def perf_position(d: dict):
    """根据当前激活的核心数估算性能定位（同架构内按 CUDA 数线性换算）。返回 dict。"""
    sm = int(d.get("active_sm") or 0)
    fsm = int(d.get("full_sm") or 0)
    die = (d.get("die") or "").upper()
    fam_tok = family_of_scan(d)
    fam = FAMILIES.get(fam_tok or "")
    spec = die_spec(die)
    if not fam or not spec:
        return {"ok": False, "why": f"芯片 {die or '未知'} 不在支持范围（支持 GTX 16 / RTX 20 / 30 / 40 系列）"}
    if sm <= 0:
        return {"ok": False}
    cps = fam["cuda_per_sm"]       # 每 SM 的 CUDA 数：Turing 64，Ampere/Ada 128
    refs = PERF_REFS.get(fam["arch"], [])
    cuda = sm * cps
    equiv, eq_cuda, pct = _equiv_for_cuda(cuda, refs)
    fac_name, fac_cuda = _factory_ref(d.get("gpu_name") or "", refs)
    delta = None
    if fac_cuda:
        dd = int(round((cuda - fac_cuda) * 100.0 / fac_cuda))
        delta = dd if abs(dd) >= 3 else None   # ±3% 以内视为同档（显存容量/微调型号）
    filled = int(round(sm * 100.0 / fsm)) if fsm else 0
    fac_sm = fac_cuda // cps if fac_cuda else 0
    pre_filled = int(round(fac_cuda * 100.0 / (fsm * cps))) if (fac_cuda and fsm) else filled
    gain_equiv, gain_pct = "", 0
    if fam["tpc_unlock"] and fsm and sm < fsm:
        gcuda = fsm * cps
        gain_equiv, _gc, _gp = _equiv_for_cuda(gcuda, refs)
        gain_pct = int(round((gcuda - cuda) * 100.0 / cuda))
    return {
        "ok": True, "cuda": cuda, "sm": sm, "sm_full": fsm, "die": d.get("die") or "",
        "equiv": equiv, "equiv_cuda": eq_cuda, "pct": pct, "filled": filled,
        "factory": fac_name, "delta": delta, "fac_sm": fac_sm, "pre_filled": pre_filled,
        "gain_equiv": gain_equiv, "gain_pct": gain_pct, "cuda_per_sm": cps,
        "arch_cn": fam["arch_cn"], "series": fam["series"], "tpc_unlock": fam["tpc_unlock"],
        "unlocked": bool(d.get("unlocked")), "full": bool(fsm and sm >= fsm),
    }


def norm_hex(v):
    """0x00000008 -> 0x8（仅显示用）；无法解析时原样返回。"""
    try:
        return hex(int(str(v), 16))
    except Exception:
        return v or "--"


def short_gpu(name):
    s = (name or "").strip()
    for pre in ("NVIDIA GeForce ", "NVIDIA ", "GeForce "):
        if s.upper().startswith(pre.upper()):
            s = s[len(pre):]
            break
    return s or "--"


def verify_summary(d):
    """返回 ([(文本, ok/bad/warn)], 备注)。"""
    v = d.get("verify") or {}
    segs = []
    if v.get("ss"):
        segs.append(("SS 覆盖", "ok" if v["ss"] == "PASS" else "bad"))
    if v.get("plm"):
        segs.append(("PLM 门", "ok" if v["plm"] == "PASS" else "bad"))
    if v.get("tpc"):
        turing_v = bool((FAMILIES.get(d.get("family") or "") or {}).get("tpc_unlock"))
        segs.append(("TPC 影子" if turing_v else "TPC 扫描", "ok" if v["tpc"] == "PASS" else "bad"))
    if v.get("rebar"):
        segs.append(("ReBAR", "ok" if v["rebar"] == "PASS" else "warn"))
    if d.get("gr_sum"):
        ok = bool(d.get("gr_match"))
        segs.append((f"驱动枚举 {d.get('gr_sum')} TPC（{d.get('gr_gpc_readable')} GPC）" + ("一致" if ok else "不一致"),
                     "ok" if ok else "bad"))
    if d.get("topo_ok"):
        segs.append(("TOPO 一致", "ok"))
    bits = []
    un = d.get("plm_unread_names") or []
    if un:
        bits.append(f"{len(un)} 个 PLM 门系统侧不可解码≠关闭（EFI 侧为准）")
    if v.get("rebar") == "FAIL":
        bits.append("ReBAR 未过属平台限制")
    return segs, "；".join(bits)


def verify_plain(d):
    segs, note = verify_summary(d)
    if not segs:
        return "--"
    m = {"ok": "PASS", "bad": "FAIL", "warn": "FAIL(平台限制)"}
    txt = " · ".join(f"{t} {m.get(k, '')}" for t, k in segs)
    return txt + (f"（{note}）" if note else "")


def detect_deployment():
    """探测本机开核部署状态：tool（本工具部署）/ manual（手工或其它方式）/ partition（仅分区）/ none。"""
    st = load_state()
    if st and st.get("deployed_at"):
        return {"mode": "tool", "deployed_at": st.get("deployed_at", ""), "guid": st.get("fw_entry_guid", ""),
                "letter": (st.get("stick") or {}).get("letter", ""), "state": st}
    guid = ""
    try:
        for g, desc, _blk in fw_entries():
            du = (desc or "").upper()
            if "NVUEFI" in du or "UNLOCKER" in du:
                guid = g
                break
    except Exception:
        guid = ""
    letter = ""
    try:
        letter = find_nvuefi_letter() or ""
    except Exception:
        letter = ""
    if guid:
        return {"mode": "manual", "deployed_at": "", "guid": guid, "letter": letter, "state": st or {}}
    if letter:
        return {"mode": "partition", "deployed_at": "", "guid": "", "letter": letter, "state": st or {}}
    return {"mode": "none", "deployed_at": "", "guid": "", "letter": "", "state": st or {}}


# ------------------------------------------------------- boot diagnostics ----
# 开机后“仍然未解锁”的常见原因只有三类：
#   ① 解锁器根本没执行（启动项没生效 / Secure Boot 开着）→ NVUEFI 分区上没有 loader.log；
#   ② 解锁器执行了但没作用于本卡（载荷家族缺失、倒计时内按键中止）→ loader.log 有判定行；
#   ③ EFI 侧解锁成功、进 Windows 后被清（驱动/平台复位、睡眠、快速启动）。
# loader.log 每次开机由解锁器覆盖写入到 NVUEFI 分区根目录（上游文档：盘上没有 loader.log
# 说明 EFI 根本没被执行）。这里读它 + 读固件启动顺序，把三类原因直接区分出来。

LOADER_LOG_READ_LIMIT = 400_000
_LOADER_FAMILY_RE = re.compile(r"TX: device ([0-9a-fA-F:]+) -> asset family '([^']+)'")


def _nvuefi_letters(letter=""):
    out = []

    def _add(v):
        v = str(v or "").strip()
        if re.match(r"^[A-Za-z](?::[\\/]?|[\\/])?$", v):
            lt = v[0].upper() + ":"
            if lt not in out:
                out.append(lt)

    if letter:
        _add(letter)
    try:
        f = find_nvuefi_letter()
        if f:
            _add(f)
    except Exception:
        pass
    return out


def read_loader_log(letter=""):
    """读取 NVUEFI 分区根目录的 loader.log，解析 EFI 侧解锁判定（每次开机覆盖写入）。"""
    info = {"exists": False, "path": "", "size": 0, "mtime": 0.0, "mtime_str": "",
            "tail": [], "key_lines": [], "summary": "", "outcome": "none",
            "efi_unlocked": None, "family": "", "attempted": None, "skipped": None,
            "aborted": False, "proceeded": False, "after_deploy": None}
    if letter and (os.sep in str(letter) or "/" in str(letter)):
        cands = [Path(str(letter)) / "loader.log"]
    else:
        cands = [Path(lt + "\\loader.log") for lt in _nvuefi_letters(letter)]
    if not cands:
        return info
    p = None
    for cand in cands:
        if cand.is_file():
            p = cand
            break
    if p is None:
        try:
            info["path"] = str(cands[0])
        except Exception:
            info["path"] = "loader.log"
        return info
    try:
        st = p.stat()
        with open(p, "rb") as fh:
            try:
                fh.seek(max(0, st.st_size - LOADER_LOG_READ_LIMIT))
            except Exception:
                pass
            raw = fh.read()
        text = raw.decode("utf-8", errors="replace")
    except Exception as e:
        info["path"] = str(p)
        info["summary"] = "无法读取 loader.log：" + str(e)
        return info
    lines = [ln.rstrip() for ln in text.replace("\r\n", "\n").split("\n") if ln.strip()]
    info.update({
        "exists": True, "path": str(p), "size": st.st_size, "mtime": st.st_mtime,
        "mtime_str": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
        "tail": lines[-25:],
    })
    for ln in lines:
        m = _LOADER_FAMILY_RE.search(ln)
        if m:
            info["family"] = m.group(2)
            info["key_lines"].append(ln.strip())
            continue
        if "multi-GPU pass complete" in ln:
            m2 = re.search(r"\((\d+)\s*target\(s\):\s*(\d+)\s*attempted,\s*(\d+)\s*skipped", ln)
            if m2:
                info["attempted"] = int(m2.group(2))
                info["skipped"] = int(m2.group(3))
            info["key_lines"].append(ln.strip())
            continue
        if "HANDOFF-OUT:" in ln:
            info["key_lines"].append(ln.strip())
            tail = ln.split("HANDOFF-OUT:", 1)[1]
            if re.search(r"ss0_unlock=true", tail) or re.search(r"tu10x:unlock=true", tail):
                info["efi_unlocked"] = True
            elif re.search(r"ss0_unlock=false", tail) or re.search(r"tu10x:unlock=false", tail):
                info["efi_unlocked"] = False
            continue
        if "POST-GOP:" in ln and ("CANARY=" in ln or "unlock" in ln.lower()):
            info["key_lines"].append(ln.strip())
            continue
        if "CONFIRM:" in ln:
            low = ln.lower()
            # 横幅里的 “ANY key aborts” 只是说明文字，不是中止事件
            if "any key aborts" in low and "proceed" not in low and "elapsed" not in low:
                continue
            if "proceed" in low or "elapsed" in low:
                info["proceeded"] = True
            elif any(k in low for k in ("abort", "cancel", "timeout", "no key", "declin")):
                info["aborted"] = True
            continue
        if "CHAIN-BOOT: BootOrder" in ln or "CHAIN-BOUNDARY: StartImage" in ln:
            info["key_lines"].append(ln.strip())
            continue
        if "loader::logging: nv-uefi-unlocker" in ln:
            info["key_lines"].append(ln.strip())
    parts = []
    if info["family"]:
        parts.append(f"资产家族 {info['family']}")
    if info["attempted"] is not None:
        parts.append(f"处理 {info['attempted']} 张 / 跳过 {info['skipped']} 张")
    if info["efi_unlocked"] is True:
        parts.append("EFI 侧解锁成功（unlock=true）")
    elif info["efi_unlocked"] is False:
        parts.append("EFI 侧解锁未生效（unlock=false）")
    if info["aborted"]:
        parts.append("倒计时内被按键中止")
    elif info["proceeded"]:
        parts.append("倒计时结束已自动执行")
    if not parts:
        parts.append("日志存在，但未识别到 TX 判定行（可能中途退出或仅进入确认屏）")
    info["summary"] = " · ".join(parts)
    if info["efi_unlocked"] is True:
        info["outcome"] = "unlocked"
    elif info["efi_unlocked"] is False:
        info["outcome"] = "not_unlocked"
    elif info["aborted"]:
        info["outcome"] = "aborted"
    elif info["skipped"]:
        info["outcome"] = "skipped"
    elif info["proceeded"]:
        info["outcome"] = "unknown"
    else:
        info["outcome"] = "confirm_only"
    return info


def fw_boot_order():
    """读取 UEFI 固件启动顺序（{fwbootmgr} displayorder），定位 NVUEFI-Unlocker 的位置。"""
    out = {"ok": False, "order": [], "our_pos": -1, "first": "", "our_guid": "", "error": ""}
    try:
        rc, txt = bcd(["/enum", "{fwbootmgr}"])
    except Exception as e:
        out["error"] = str(e)
        return out
    if rc != 0:
        out["error"] = re.sub(r"\s+", " ", (txt or "").strip())[:120] or f"exit {rc}"
        return out
    lines = (txt or "").replace("\r\n", "\n").split("\n")
    order = []
    i = 0
    while i < len(lines):
        m = re.match(r"^\s*displayorder\s+(\{[0-9a-fA-F-]{36}\})\s*$", lines[i], re.I)
        if m:
            order.append(m.group(1).lower())
            j = i + 1
            while j < len(lines):
                m2 = re.match(r"^\s+(\{[0-9a-fA-F-]{36}\})\s*$", lines[j])
                if not m2:
                    break
                order.append(m2.group(1).lower())
                j += 1
            i = j
            continue
        i += 1
    if not order:
        out["error"] = "未解析到 displayorder"
        return out
    descs = {}
    try:
        for g, desc, _blk in fw_entries():
            descs[g.lower()] = desc
    except Exception:
        pass
    out["ok"] = True
    out["order"] = [{"guid": g, "desc": re.sub(r"[\x00-\x1f^]+", "", descs.get(g, "")).strip()} for g in order]
    out["first"] = out["order"][0]["desc"] if out["order"] else ""
    for idx, it in enumerate(out["order"]):
        nm = (it["desc"] or "").lower()
        if "nvuefi" in nm or "unlocker" in nm:
            out["our_pos"] = idx
            out["our_guid"] = it["guid"]
            break
    return out


def deploy_diagnostics(di=None):
    """汇总开机解锁诊断：loader.log 是否写入、EFI 侧判定、固件启动项位置、与部署时间的先后。"""
    di = di if di is not None else detect_deployment()
    mode = di.get("mode", "none")
    st = di.get("state") or {}
    dep = st.get("deployed_at") or ""
    letter = di.get("letter") or ""
    log = read_loader_log(letter)
    fw = fw_boot_order()
    if fw.get("ok"):
        g = (st.get("fw_entry_guid") or "").lower()
        if fw.get("our_pos", -1) < 0 and g:
            for idx, it in enumerate(fw.get("order") or []):
                if it.get("guid") == g:
                    fw["our_pos"] = idx
                    fw["our_guid"] = g
                    break
    if log.get("exists") and dep:
        try:
            dep_ts = datetime.fromisoformat(dep).timestamp()
            log["after_deploy"] = log["mtime"] >= dep_ts - 180
        except Exception:
            log["after_deploy"] = None
    return {"mode": mode, "deployed_at": dep, "letter": letter, "log": log, "fw": fw}


def boot_diag_hint(bd, unlocked=False):
    """未解锁时，给结论卡片补一句定位提示；无需提示时返回空串。"""
    bd = bd or {}
    if unlocked:
        return ""
    mode = bd.get("mode", "none")
    log = bd.get("log") or {}
    fw = bd.get("fw") or {}
    if mode not in ("tool", "manual") and not log.get("exists"):
        return ""
    if not log.get("exists"):
        h = "\n⚠ 开机解锁记录：NVUEFI 分区上没有 loader.log —— 重启时解锁器没被执行（启动项未生效或 Secure Boot 仍开启），详情见下方运行日志。"
        if fw.get("ok") and fw.get("our_pos", -1) > 0:
            h = f"\n⚠ 开机解锁记录：NVUEFI 分区上没有 loader.log，且启动项 NVUEFI-Unlocker 排在第 {fw['our_pos'] + 1} 位 —— 重启时没被执行，请重新部署置顶。"
        elif fw.get("ok") and fw.get("our_pos", -1) < 0:
            h = "\n⚠ 开机解锁记录：NVUEFI 分区上没有 loader.log，固件启动顺序里也没有 NVUEFI-Unlocker 启动项 —— 请点“开始开核 →”重新部署修复。"
        return h
    if log.get("after_deploy") is False:
        return (f"\n⚠ 开机解锁记录：loader.log 仍是部署前的旧记录（最后写入 {log.get('mtime_str')}）—— 部署后的重启没运行解锁器，详情见下方运行日志。")
    oc = log.get("outcome")
    if oc == "unlocked":
        return ("\n⚠ 开机解锁记录：解锁器本次已成功解锁（loader.log: unlock=true），进 Windows 后被平台复位/掉电清除；请用关机再开机冷启动、不要睡眠，详情见运行日志。")
    if oc == "not_unlocked":
        return ("\n⚠ 开机解锁记录：解锁器已运行但本卡未生效（loader.log: unlock=false）；请把 X:\\loader.log 发我，详情见运行日志。")
    if oc == "aborted":
        return "\n⚠ 开机解锁记录：解锁器在 5 秒倒计时内被按键中止，本次开机没有执行解锁；重启时请不要按键。"
    if oc == "skipped":
        return ("\n⚠ 开机解锁记录：解锁器已运行但跳过了本显卡（未找到对应家族载荷）；请重新部署并把 X:\\loader.log 发我。")
    if oc == "confirm_only":
        return "\n⚠ 开机解锁记录：解锁器只走到确认屏、事务未完成（倒计时被中止或中途退出）；重启时不要按键，详情见运行日志。"
    return ""


def boot_diag_log_lines(bd, unlocked=False):
    """把诊断结果生成运行日志行（列表）。"""
    bd = bd or {}
    out = []
    fw = bd.get("fw") or {}
    log = bd.get("log") or {}
    mode = bd.get("mode", "none")
    if fw.get("ok"):
        names = [it.get("desc") or it.get("guid") for it in (fw.get("order") or [])]
        out.append("固件启动顺序：" + " → ".join(names[:6]) + (" …" if len(names) > 6 else ""))
        if fw.get("our_pos", -1) < 0:
            out.append("    ⚠ 固件启动顺序里没有 NVUEFI-Unlocker 启动项（开机不会自动解锁）→ 点“开始开核 →”重新部署修复。")
        elif fw.get("our_pos", -1) > 0:
            out.append(f"    ⚠ NVUEFI-Unlocker 在启动顺序第 {fw['our_pos'] + 1} 位，不在第一位（可能被其它启动项抢先）→ 重新部署可置顶。")
        else:
            out.append("    ✔ NVUEFI-Unlocker 位于固件启动顺序第 1 位")
    elif mode != "none":
        out.append("固件启动顺序：读取失败（" + (fw.get("error") or "未知") + "）")
    if log.get("exists"):
        out.append(f"开机解锁日志：{log['path']}（{log['size'] / 1024:.1f} KB，写入于 {log['mtime_str']}）")
        out.append("    判定：" + (log.get("summary") or "--"))
        if log.get("after_deploy") is False:
            out.append("    ⚠ 该日志早于部署时间（" + str(bd.get("deployed_at") or "").replace("T", " ") + "）：部署后的重启没有运行解锁器")
        for kl in (log.get("key_lines") or [])[-4:]:
            out.append("    │ " + (kl if len(kl) <= 220 else kl[:217] + "..."))
        if not unlocked and log.get("tail"):
            out.append("    loader.log 末尾：" + log["tail"][-1][:220])
    elif mode in ("tool", "manual"):
        out.append(f"⚠ 未找到开机解锁日志 {bd.get('letter') or 'NVUEFI:'}\\loader.log —— 部署后重启时解锁器没有运行（启动项未生效或 Secure Boot 仍开启）")
    return out


def boot_diag_report_lines(bd, unlocked=False):
    """诊断报告里的 [开机解锁诊断] 段。"""
    bd = bd or {}
    fw = bd.get("fw") or {}
    log = bd.get("log") or {}
    mode = bd.get("mode", "none")
    if mode == "none" and not log.get("exists"):
        return []
    L = []
    L.append(f"部署记录：{mode}" + (f" · 部署时间 {str(bd.get('deployed_at') or '').replace('T', ' ')}" if bd.get("deployed_at") else "")
             + (f" · NVUEFI 分区 {bd.get('letter')}" if bd.get("letter") else ""))
    if fw.get("ok"):
        for idx, it in enumerate((fw.get("order") or [])[:8]):
            nm = it.get("desc") or "(无描述)"
            mark = "  ← NVUEFI-Unlocker" if idx == fw.get("our_pos") else ""
            L.append(f"  启动顺序[{idx}] {nm}{mark}")
        if fw.get("our_pos", -1) < 0:
            L.append("  ⚠ 启动顺序里没有 NVUEFI-Unlocker 启动项")
        elif fw.get("our_pos", -1) > 0:
            L.append(f"  ⚠ NVUEFI-Unlocker 不在第一位（第 {fw['our_pos'] + 1} 位）")
    else:
        L.append("  启动顺序：读取失败（" + (fw.get("error") or "未知") + "）")
    if log.get("exists"):
        L.append(f"loader.log：存在（{log['size']} 字节，写入于 {log['mtime_str']}）")
        L.append(f"  判定：{log.get('summary') or '--'}")
        if log.get("after_deploy") is False:
            L.append("  ⚠ loader.log 早于部署时间：部署后的重启没有运行解锁器")
        for kl in log.get("key_lines") or []:
            L.append("  │ " + kl[:300])
        if log.get("tail"):
            L.append("  loader.log 末尾 12 行：")
            for tl in log["tail"][-12:]:
                L.append("    " + tl[:240])
    else:
        L.append(f"loader.log：不存在（{log.get('path') or (bd.get('letter') or 'NVUEFI:') + chr(92) + 'loader.log'}）")
        if mode in ("tool", "manual"):
            L.append("  → 说明上次重启时解锁器（EFI 程序）没有执行；此时显卡上没有任何写入。")
    return L


def smi_snapshot():
    """nvidia-smi 实时快照（温度/功耗/频率/占用）；失败返回空串。"""
    q = "temperature.gpu,power.draw,power.limit,clocks.gr,clocks.mem,utilization.gpu"
    row = ""
    for cand in ("nvidia-smi.exe", r"C:\Windows\System32\nvidia-smi.exe"):
        try:
            rc, out, _err = run_hidden([cand, "--query-gpu=" + q, "--format=csv,noheader,nounits"], timeout=8)
            if rc == 0 and out.strip():
                row = out.strip().splitlines()[0]
                break
        except Exception:
            continue
    if not row:
        return ""
    parts = [x.strip() for x in row.split(",")]
    if len(parts) < 6:
        return ""

    def num(x):
        try:
            return str(int(round(float(x))))
        except Exception:
            return x

    return (f"GPU 实时状态：{num(parts[0])} °C · 功耗 {num(parts[1])} / {num(parts[2])} W · "
            f"核心 {num(parts[3])} MHz · 显存 {num(parts[4])} MHz · 占用 {num(parts[5])}%")


# ------------------------------------------------------------ powershell ----

PS_PARTITION = r"""
param([int]$SizeMB = 512)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
function Emit([string]$k, [string]$v) { Write-Output ($k + '=' + $v) }
function Run-Dp([string]$txt) {
  $f = Join-Path $env:TEMP ('nvu_dp_' + [guid]::NewGuid().ToString('N') + '.txt')
  Set-Content -Path $f -Value $txt -Encoding ASCII -Force
  $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
  $o = ''
  try { $o = (& diskpart.exe /s $f 2>&1 | Out-String) } catch { $o = [string]$_.Exception.Message }
  $ErrorActionPreference = $old
  Remove-Item $f -ErrorAction SilentlyContinue
  return $o
}
function Dp-Tail([string]$o) {
  if (-not $o) { return '' }
  return (($o -split "`r?`n" | ForEach-Object { $_.Trim() } | Where-Object { $_ -and $_ -notmatch '^(Microsoft DiskPart|Copyright|On computer|DISKPART>)' } | Select-Object -Last 3) -join ' / ')
}
$script:VolMap = @{}
function Add-Vol($letter, $fs, $free, $size, $label, [string]$src) {
  $L = ([string]$letter).Trim().TrimEnd(':').ToUpper()
  if ($L.Length -ne 1) { return }
  if (-not $script:VolMap.ContainsKey($L)) {
    $script:VolMap[$L] = [pscustomobject]@{ Letter=$L; FileSystem=''; Free=[int64]0; Size=[int64]0; Label=''; Source='' }
  }
  $o = $script:VolMap[$L]
  if ($fs -and -not $o.FileSystem) { $o.FileSystem = ([string]$fs).Trim() }
  if ($label -and -not $o.Label) { $o.Label = ([string]$label).Trim() }
  try { if ($null -ne $free -and [int64]$free -gt $o.Free) { $o.Free = [int64]$free } } catch {}
  try { if ($null -ne $size -and [int64]$size -gt $o.Size) { $o.Size = [int64]$size } } catch {}
  if ($o.Source -notmatch ($src + ',')) { $o.Source = $o.Source + $src + ',' }
}
function Get-FixedVols {
  $script:VolMap = @{}
  # 1) .NET DriveInfo：不依赖 WMI / Storage 模块
  try {
    foreach ($d in [System.IO.DriveInfo]::GetDrives()) {
      try {
        if ($d.DriveType -eq [System.IO.DriveType]::Fixed -and $d.IsReady) {
          Add-Vol $d.Name $d.DriveFormat $d.AvailableFreeSpace $d.TotalSize $d.VolumeLabel 'net'
        }
      } catch {}
    }
  } catch {}
  # 2) Win32_Volume
  try {
    foreach ($d in @(Get-CimInstance Win32_Volume -ErrorAction Stop)) {
      try {
        if ($d.DriveLetter -and [int]$d.DriveType -eq 3) {
          Add-Vol $d.DriveLetter $d.FileSystem $d.FreeSpace $d.Capacity $d.Label 'vol'
        }
      } catch {}
    }
  } catch {}
  # 3) Win32_LogicalDisk（CIM 与旧 WMI）
  try {
    foreach ($d in @(Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=3' -ErrorAction Stop)) {
      try { Add-Vol $d.DeviceID $d.FileSystem $d.FreeSpace $d.Size $d.VolumeName 'cim' } catch {}
    }
  } catch {}
  try {
    foreach ($d in @(Get-WmiObject Win32_LogicalDisk -Filter 'DriveType=3' -ErrorAction Stop)) {
      try { Add-Vol $d.DeviceID $d.FileSystem $d.FreeSpace $d.Size $d.VolumeName 'wmi' } catch {}
    }
  } catch {}
  # 4) Get-PSDrive
  try {
    foreach ($d in @(Get-PSDrive -PSProvider FileSystem -ErrorAction Stop)) {
      try {
        if ($d.Name.Length -eq 1 -and $null -ne $d.Free) {
          $sz = [int64]0
          if ($null -ne $d.Used) { $sz = [int64]$d.Free + [int64]$d.Used }
          Add-Vol $d.Name '' $d.Free $sz '' 'psd'
        }
      } catch {}
    }
  } catch {}
  return @($script:VolMap.Values | Sort-Object Letter)
}
function Get-FreeLetter {
  $used = @{}
  try {
    foreach ($d in [System.IO.DriveInfo]::GetDrives()) {
      try {
        $L = ([string]$d.Name).Replace('\', '').Replace(':', '').ToUpper()
        if ($L.Length -eq 1) { $used[$L] = $true }
      } catch {}
    }
  } catch {}
  foreach ($L in @('X','Y','W','V','U','T','S','R','Q','P','O','N','M','L','K','J','I','H','G','F')) {
    if (-not $used.ContainsKey($L)) {
      $exists = $false
      try { $exists = Test-Path ($L + ':\') } catch {}
      if (-not $exists) { return $L }
    }
  }
  return $null
}
function Resolve-PartIds([string]$dl) {
  try {
    $p = Get-Partition -DriveLetter $dl -ErrorAction Stop | Select-Object -First 1
    if ($p) { return @{ Disk = [string]$p.DiskNumber; Part = [string]$p.PartitionNumber } }
  } catch {}
  try {
    $ld = Get-CimInstance Win32_LogicalDisk -Filter ("DeviceID='" + $dl + ":'") -ErrorAction Stop
    if ($ld) {
      $part = Get-CimAssociatedInstance -InputObject $ld -ResultClassName Win32_DiskPartition -ErrorAction Stop | Select-Object -First 1
      if ($part) { return @{ Disk = [string]$part.DiskIndex; Part = [string]([int]$part.Index + 1) } }
    }
  } catch {}
  return $null
}
try {
  $vols = @(Get-FixedVols)
  # 1) 复用已有 NVUEFI 分区（按卷标，或退而按根目录里已有 EFI\BOOT\BOOTX64.EFI 的小 FAT32 卷）
  $nv = $null
  foreach ($v in $vols) {
    if ($v.Label -eq 'NVUEFI' -and $v.FileSystem -eq 'FAT32') { $nv = $v; break }
  }
  if (-not $nv) {
    foreach ($v in $vols) {
      if ($v.FileSystem -eq 'FAT32' -and $v.Size -gt 0 -and $v.Size -lt 2GB) {
        try { if (Test-Path ($v.Letter + ':\EFI\BOOT\BOOTX64.EFI')) { $nv = $v; break } } catch {}
      }
    }
  }
  if ($nv) {
    $ids = Resolve-PartIds $nv.Letter
    Emit 'RESULT' 'REUSE'
    Emit 'LETTER' $nv.Letter
    if ($ids) { if ($ids.Disk) { Emit 'DISKN' $ids.Disk }; if ($ids.Part) { Emit 'PARTN' $ids.Part } }
    exit 0
  }
  $need = [int64]$SizeMB * 1MB
  $pad = [int64]256 * 1MB
  $errs = @()
  # 2) 候选盘符：枚举到的 NTFS 卷（已知剩余空间大的排前）+ 直接探测 C..L 盘符（枚举失败时也不影响）
  $cands = @()
  $seen = @{}
  $good = @($vols | Where-Object { $_.FileSystem -eq 'NTFS' -and $_.Free -gt ($need + $pad) } | Sort-Object Free -Descending)
  $rest = @($vols | Where-Object { $_.FileSystem -eq 'NTFS' } | Sort-Object Letter)
  foreach ($v in @($good + $rest)) {
    if (-not $seen.ContainsKey($v.Letter)) { $seen[$v.Letter] = $true; $cands += $v.Letter }
  }
  foreach ($L in @('C','D','E','F','G','H','I','J','K','L')) {
    if (-not $seen.ContainsKey($L)) {
      $okp = $false
      try { $okp = Test-Path ($L + ':\') } catch {}
      if ($okp) { $seen[$L] = $true; $cands += $L }
    }
  }
  foreach ($v in $vols) {
    $errs += ("{0}: {1} free={2:N2}GB size={3:N1}GB [{4}]" -f $v.Letter, $v.FileSystem, ($v.Free / 1GB), ($v.Size / 1GB), $v.Source.Trim(','))
  }
  foreach ($dl in $cands) {
    $letter = Get-FreeLetter
    if (-not $letter) { $errs += 'no free drive letter available'; break }
    # ---- 方法 A：Storage cmdlets（Get-Partition / Resize-Partition / Format-Volume）
    $didShrink = $false
    $np = $null
    $errA = ''
    try {
      $p = Get-Partition -DriveLetter $dl -ErrorAction Stop | Where-Object { $_.Type -eq 'Basic' } | Select-Object -First 1
      if (-not $p) { throw 'no basic partition' }
      $sup = Get-PartitionSupportedSize -DriveLetter $dl -ErrorAction Stop
      $newSize = [int64]([math]::Floor(($p.Size - $need) / 1MB) * 1MB)
      if ($newSize -lt $sup.SizeMin) { throw ('shrink below minimum (shrinkable=' + [math]::Round(($p.Size - $sup.SizeMin) / 1GB, 2) + 'GB)') }
      Resize-Partition -DriveLetter $dl -Size $newSize -ErrorAction Stop
      $didShrink = $true
      $np = New-Partition -DiskNumber $p.DiskNumber -Offset ($p.Offset + $newSize) -Size $need -DriveLetter $letter -ErrorAction Stop
      Format-Volume -Partition $np -FileSystem FAT32 -NewFileSystemLabel 'NVUEFI' -Confirm:$false -Force -ErrorAction Stop | Out-Null
      Emit 'RESULT' 'CREATED'
      Emit 'LETTER' ([string]$letter)
      Emit 'DISKN' ([string]$np.DiskNumber)
      Emit 'PARTN' ([string]$np.PartitionNumber)
      Emit 'SRC_LETTER' $dl
      Emit 'METHOD' 'storage'
      exit 0
    } catch {
      $errA = $_.Exception.Message
      if ($np) { try { Remove-Partition -DiskNumber $np.DiskNumber -PartitionNumber $np.PartitionNumber -Confirm:$false -ErrorAction SilentlyContinue } catch {} }
      if ($didShrink) { try { $mx = (Get-PartitionSupportedSize -DriveLetter $dl).SizeMax; Resize-Partition -DriveLetter $dl -Size $mx -ErrorAction SilentlyContinue } catch {} }
    }
    # ---- 方法 B：diskpart（不依赖 Storage 模块 / WMI，对文件系统未知的盘也直接尝试）
    $dpOut = ''
    try {
      $dpTxt = "select volume=$dl`r`nshrink desired=$SizeMB minimum=$SizeMB`r`ncreate partition primary size=$SizeMB`r`nformat fs=fat32 quick label=NVUEFI`r`nassign letter=$letter`r`nexit`r`n"
      $dpOut = Run-Dp $dpTxt
      Start-Sleep -Milliseconds 900
      $okNew = $false
      try {
        if (Test-Path ($letter + ':\')) {
          $pf = Join-Path ($letter + ':\') 'nvu_probe.tmp'
          Set-Content -Path $pf -Value 'ok' -Encoding ASCII -Force -ErrorAction Stop
          Remove-Item $pf -Force -ErrorAction SilentlyContinue
          $okNew = $true
        }
      } catch { $okNew = $false }
      if ($okNew) {
        $ids = Resolve-PartIds $letter
        Emit 'RESULT' 'CREATED'
        Emit 'LETTER' ([string]$letter)
        if ($ids) { if ($ids.Disk) { Emit 'DISKN' $ids.Disk }; if ($ids.Part) { Emit 'PARTN' $ids.Part } }
        Emit 'SRC_LETTER' $dl
        Emit 'METHOD' 'diskpart'
        exit 0
      }
      # 尽力回滚：删掉半成品分区并扩回源分区
      [void](Run-Dp ("select volume=$letter`r`ndelete partition override`r`nexit`r`n"))
      [void](Run-Dp ("select volume=$dl`r`nextend`r`nexit`r`n"))
      $errs += ($dl + ': storage=[' + $errA + '] diskpart=[' + (Dp-Tail $dpOut) + ']')
    } catch {
      $errs += ($dl + ': storage=[' + $errA + '] diskpart=[' + $_.Exception.Message + ']')
    }
  }
  Emit 'RESULT' 'NOSPACE'
  Emit 'DETAIL' ($errs -join ' | ')
  exit 2
} catch {
  Emit 'RESULT' 'ERROR'
  Emit 'DETAIL' $_.Exception.Message
  exit 1
}
"""

PS_REMOVE_PARTITION = r"""
param([int]$DiskNumber = -1, [int]$PartitionNumber = -1, [string]$Letter = '', [string]$SrcLetter = '')
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
function Emit([string]$k, [string]$v) { Write-Output ($k + '=' + $v) }
function Run-Dp([string]$txt) {
  $f = Join-Path $env:TEMP ('nvu_dp_' + [guid]::NewGuid().ToString('N') + '.txt')
  Set-Content -Path $f -Value $txt -Encoding ASCII -Force
  $oldEap = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
  $o = (& diskpart.exe /s $f 2>&1 | Out-String)
  $ErrorActionPreference = $oldEap
  Remove-Item $f -ErrorAction SilentlyContinue
  return $o
}
try {
  # method A: Storage cmdlets with disk/partition numbers
  if ($DiskNumber -ge 0 -and $PartitionNumber -ge 0) {
    try {
      $parts = @(Get-Partition -DiskNumber $DiskNumber -ErrorAction Stop | Sort-Object Offset)
      $idx = -1
      for ($i=0; $i -lt $parts.Count; $i++) { if ($parts[$i].PartitionNumber -eq $PartitionNumber) { $idx = $i } }
      if ($idx -lt 0) { Emit 'RESULT' 'NOTFOUND'; exit 0 }
      $prev = $null
      for ($i = $idx - 1; $i -ge 0; $i--) { if ($parts[$i].PartitionNumber -ne $PartitionNumber) { $prev = $parts[$i]; break } }
      $hasPrevLetter = $false
      if ($prev -and $prev.DriveLetter -and ([string]$prev.DriveLetter).Length -ge 1) { $hasPrevLetter = $true }
      Remove-Partition -DiskNumber $DiskNumber -PartitionNumber $PartitionNumber -Confirm:$false -ErrorAction Stop
      Emit 'RESULT' 'REMOVED'
      if ($hasPrevLetter) {
        try {
          $mx = (Get-PartitionSupportedSize -DriveLetter $prev.DriveLetter -ErrorAction Stop).SizeMax
          Resize-Partition -DriveLetter $prev.DriveLetter -Size $mx -ErrorAction Stop
          Emit 'EXTEND' ('OK ' + $prev.DriveLetter)
        } catch { Emit 'EXTEND' ('FAILED ' + $_.Exception.Message) }
      } else { Emit 'EXTEND' 'SKIPPED' }
      exit 0
    } catch { }
  }
  # method B: diskpart by drive letter (works even if Storage module is broken)
  if ($Letter) {
    $o = Run-Dp ("select volume=$Letter`r`ndelete partition override`r`nexit`r`n")
    Start-Sleep -Milliseconds 700
    $still = $null
    try { $still = Get-CimInstance Win32_LogicalDisk -Filter ("DeviceID='" + $Letter + ":'") -ErrorAction SilentlyContinue } catch {}
    if ($still) {
      $tail = ($o -split "`r?`n" | ForEach-Object { $_.Trim() } | Where-Object { $_ } | Select-Object -Last 2) -join ' / '
      Emit 'RESULT' 'ERROR'
      Emit 'DETAIL' ('diskpart delete failed: ' + $tail)
      exit 1
    }
    Emit 'RESULT' 'REMOVED'
    Emit 'EXTEND' ('SKIPPED')
    if ($SrcLetter) {
      try { [void](Run-Dp ("select volume=$SrcLetter`r`nextend`r`nexit`r`n")); Emit 'EXTEND' ('DISKPART ' + $SrcLetter) } catch {}
    }
    exit 0
  }
  Emit 'RESULT' 'NOTFOUND'
  exit 0
} catch {
  Emit 'RESULT' 'ERROR'
  Emit 'DETAIL' $_.Exception.Message
  exit 1
}
"""


# ------------------------------------------------------------- registry ------

CLS_PATH = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
PWR_PATH = r"SYSTEM\CurrentControlSet\Control\Session Manager\Power"

import winreg  # noqa: E402


def reg_get(subkey, name, root=winreg.HKEY_LOCAL_MACHINE):
    try:
        with winreg.OpenKey(root, subkey, 0, winreg.KEY_READ) as k:
            v, t = winreg.QueryValueEx(k, name)
            return v
    except OSError:
        return None


def reg_set_dword(subkey, name, value, root=winreg.HKEY_LOCAL_MACHINE):
    with winreg.CreateKeyEx(root, subkey, 0, winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, name, 0, winreg.REG_DWORD, int(value))


def reg_delete_value(subkey, name, root=winreg.HKEY_LOCAL_MACHINE):
    try:
        with winreg.OpenKey(root, subkey, 0, winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, name)
        return True
    except OSError:
        return False


def find_gpu_class_key(dev):
    dev = dev.lower().lstrip("0")
    want = f"ven_10de&dev_{dev}"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, CLS_PATH, 0, winreg.KEY_READ) as k:
            i = 0
            while True:
                try:
                    sub = winreg.EnumKey(k, i)
                except OSError:
                    break
                i += 1
                if re.fullmatch(r"\d{4}", sub):
                    md = reg_get(CLS_PATH + "\\" + sub, "MatchingDeviceId")
                    if md and want in str(md).lower():
                        return sub
    except OSError:
        pass
    return None


# ------------------------------------------------------------- bcdedit ------

def bcd(args, timeout=60):
    rc, out, err = run_hidden(["bcdedit.exe"] + list(args), timeout=timeout, enc="mbcs")
    return rc, (out or "") + (err or "")


def fw_has_bootmgr():
    rc, out = bcd(["/enum", "{fwbootmgr}"])
    return rc == 0 and ("{fwbootmgr}" in out or "displayorder" in out)


def fw_entries():
    rc, out = bcd(["/enum", "firmware"])
    if rc != 0:
        return []
    res = []
    for block in re.split(r"\r?\n\s*\r?\n", out):
        m = re.search(r"(\{[0-9a-fA-F-]{36}\})", block)
        if not m:
            continue
        dm = re.search(r"description\s+(.+)", block)
        desc = dm.group(1).strip() if dm else ""
        res.append((m.group(1), desc, block))
    return res


def fw_delete_named(name_sub="NVUEFI-Unlocker"):
    deleted = []
    for guid, desc, _ in fw_entries():
        if name_sub.lower() in desc.lower():
            rc, out = bcd(["/delete", guid])
            if rc != 0:
                rc, out = bcd(["/delete", guid, "/f"])
            if rc == 0:
                deleted.append(guid)
    return deleted


# ---------------------------------------------------------- stick volume -----

def find_nvuefi_letter():
    try:
        k32 = ctypes.windll.kernel32
        buf = ctypes.create_unicode_buffer(64)
        fsbuf = ctypes.create_unicode_buffer(32)
        for c in "DEFGHIJKLMNOPQRSTUVWXYZXYZW":
            root = c + ":\\"
            ok = k32.GetVolumeInformationW(ctypes.c_wchar_p(root), buf, 64, None, None, None, fsbuf, 32)
            if ok and buf.value.strip().upper() == "NVUEFI":
                return c + ":"
    except Exception:
        pass
    return None


def list_stick_root(letter):
    """Return drive letter of NVUEFI volume (or None)."""
    if letter and os.path.isdir(letter + "\\"):
        return letter
    return find_nvuefi_letter()


# ---------------------------------------------------------------- state ------

def load_state():
    try:
        if STATE_FILE.is_file():
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except Exception:
        pass
    return None


def save_state(st):
    STATE_FILE.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")


# ================================================================ workers ====

class CheckWorker(QThread):
    sig_log = Signal(str)
    sig_ok = Signal(object)
    sig_err = Signal(str)

    def run(self):
        try:
            exe = find_ssdiag()
            if not exe:
                raise RuntimeError("未找到 ssdiag 程序：请确认本程序同目录下存在 nv-uefi-unlocker 文件夹（内含 ssdiag-*.exe）。")
            if not is_admin():
                raise RuntimeError("需要管理员权限：请右键程序 → 以管理员身份运行。")
            WORK_DIR.mkdir(parents=True, exist_ok=True)
            self.sig_log.emit(f"运行只读诊断：{exe.name}（临时加载探针驱动，约 30~90 秒）...")
            try:
                rc, out, err = run_hidden([str(exe)], cwd=WORK_DIR, timeout=420)
            except subprocess.TimeoutExpired:
                raise RuntimeError("ssdiag 运行超时（7 分钟）。请确认当前没有其他安全软件/反作弊拦截驱动，重试或重启后重试。")
            text = out
            if err.strip():
                text += "\n" + err
            try:
                (WORK_DIR / "last_ssdiag.txt").write_text(text, encoding="utf-8")
            except Exception:
                pass
            d = parse_ssdiag(text)
            try:
                if d.get("gpu_name"):
                    d["live"] = smi_snapshot()
            except Exception:
                pass
            self.sig_ok.emit(d)
        except Exception as e:
            self.sig_err.emit(str(e))


class DeployWorker(QThread):
    sig_log = Signal(str)
    sig_done = Signal(object)
    sig_err = Signal(str)

    def __init__(self, dev, tpc_unlock=True, auto_run=5, gpc_unlock=False, family="tu10x", families=None):
        super().__init__()
        self.dev = dev
        self.family = family or ""
        self.families = list(families or [])
        self.tpc_unlock = bool(tpc_unlock)
        self.gpc_unlock = bool(gpc_unlock)
        # Turing（RTX 20 / GTX 16）需要 Windows GSP 前置；RTX 30 / 40 无需强制
        self.gsp = self.family in ("tu10x", "tu11x")
        self.auto_run = auto_run

    def log(self, s):
        self.sig_log.emit(s)

    def run(self):
        try:
            self.sig_done.emit(self._deploy())
        except Exception as e:
            tb = traceback.format_exc(limit=3)
            self.sig_err.emit(str(e) + "\n" + tb.splitlines()[-1] if str(e) else tb)

    def _deploy(self):
        exe = find_ssdiag()
        script = find_make_script()
        if not exe or not script:
            raise RuntimeError("nv-uefi-unlocker 文件夹不完整：需要 ssdiag-*.exe 与 make-usbroot.ps1（请替换为完整的新版本目录）。")
        if not is_admin():
            raise RuntimeError("需要管理员权限，请右键程序 → 以管理员身份运行。")
        if not fw_has_bootmgr():
            raise RuntimeError("当前系统未检测到 UEFI 固件启动管理器（可能是 Legacy/BIOS 启动或 MBR 磁盘）。本工具仅支持 UEFI 启动的 Windows 10/11 x64。")
        if not self.dev:
            raise RuntimeError("缺少显卡设备 ID，请先完成“检查核心”。")

        # ---- 1. partition
        self.log("▶ [1/5] 准备 NVUEFI 启动分区（512 MB FAT32）...")
        rc, out, err = run_ps_text(PS_PARTITION, ["-SizeMB", "512"], timeout=300)
        kv = parse_kv(out)
        res = kv.get("RESULT", "")
        if res == "REUSE":
            self.log(f"    已存在 NVUEFI 分区（{kv.get('LETTER')}:，磁盘{kv.get('DISKN')} 分区{kv.get('PARTN')}），直接复用。")
            stick_created = False
        elif res == "CREATED":
            self.log(f"    已新建分区 {kv.get('LETTER')}:（磁盘{kv.get('DISKN')} 分区{kv.get('PARTN')}），从 {kv.get('SRC_LETTER')}: 尾部压缩 512 MB。")
            stick_created = True
        else:
            detail = kv.get("DETAIL") or (out + err).strip()[-600:]
            raise RuntimeError(
                f"创建 NVUEFI 分区失败（{res or '未知错误'}）：{detail}\n"
                "分区只需 512 MB（解锁载荷约 70 MB）。工具会依次尝试压缩所有 NTFS 固定分区，但每个盘都未能腾出空间。\n"
                "请任选其一处理后重试：\n"
                "· 清理磁盘：清空回收站、删除临时文件；管理员命令行执行 powercfg /h off 释放休眠文件 hiberfil.sys；\n"
                "· 若磁盘有多个分区，把其它 NTFS 分区腾出 ≥ 1 GB 空闲空间；\n"
                "· 在“磁盘管理”里对 C: 右键“压缩卷”看最大可压缩量，若为 0 说明碎片/不可移动文件占满了尾部空间。")
        letter = kv.get("LETTER", "").strip().rstrip(":") + ":"
        dst = Path(letter + "\\")
        if not dst.is_dir():
            raise RuntimeError(f"分区 {letter} 不可访问。")

        # ---- 2. build usbroot with make-usbroot.ps1
        self.log("▶ [2/5] 调用 nv-uefi-unlocker/make-usbroot.ps1 生成解锁载荷（从本机驱动提取固件，约 20~60 秒）...")
        build = WORK_DIR / "build"
        if build.exists():
            shutil.rmtree(build, ignore_errors=True)
        shutil.copytree(UNLOCKER_DIR, build)
        for junk in ("usbroot",):
            jp = build / junk
            if jp.exists():
                shutil.rmtree(jp, ignore_errors=True)
        # 始终生成全家族载荷（tu10x + tu11x + ga102 + ad102）：同一 NVUEFI 分区可在
        # GTX 16 / RTX 20 / 30 / 40 任意一张卡上使用，loader 按卡的家族自动选择资产。
        self.log("    -Family all：生成 GTX 16 / RTX 20 / RTX 30 / RTX 40 全家族载荷（loader 按显卡家族自动选择）")
        inp = build / "inputs"
        cached = []
        for nm in ("NVIDIA-kernel-module-source-610.43.03.tar.xz", "gsp_rm_boot_dbg.bin"):
            fp = inp / nm
            if fp.is_file() and fp.stat().st_size > 0:
                cached.append(f"{nm}（{fp.stat().st_size / 1048576:.2f} MB）")
        if cached:
            self.log("    离线输入已随包附带，校验哈希后直接使用、不联网下载：" + "、".join(cached))
        else:
            self.log("    提示：未随包找到 inputs/ 离线输入，首次需联网下载约 26 MB 的 NVIDIA 内核模块源码包（网速慢时可能数分钟）；"
                     "可把该文件放到 nv-uefi-unlocker\\inputs\\ 后重试。")
        args = ["-Family", "all", "-NoInstallPrompt", "-AutoRun", str(self.auto_run), "-ChainTarget", "windows"]
        tail_lines = []

        def _on_build_line(line):
            s = ANSI_RE.sub("", line).strip()
            if not s:
                return
            tail_lines.append(s)
            del tail_lines[:-60]
            self.log("    │ " + (s if len(s) <= 240 else s[:237] + "..."))

        try:
            rc, out_text, timed_out = run_ps_file_stream(build / "make-usbroot.ps1", args, cwd=build,
                                                         timeout=900, on_line=_on_build_line)
        except Exception as e:
            raise RuntimeError(f"make-usbroot.ps1 启动失败：{e}")
        if timed_out:
            raise RuntimeError("make-usbroot.ps1 运行超时（15 分钟未结束）。最后几行输出：\n" + "\n".join(tail_lines[-8:]))
        usbroot = build / "usbroot"
        if not (usbroot / "tx.ini").is_file():
            tail = "\n".join(tail_lines[-15:]) or out_text[-1200:]
            raise RuntimeError("make-usbroot.ps1 未生成 usbroot 载荷（退出码 %s）。\n%s" % (rc, tail))
        self.log("    usbroot 生成完成：" + ", ".join(sorted(p.name for p in usbroot.iterdir() if p.is_file())[:8]) + " ...")

        # ---- 3. tx.ini tweaks: tpc_unlock / gpc_unlock（仅 Turing）+ keep auto-run
        tx = usbroot / "tx.ini"
        txt = tx.read_text(encoding="utf-8-sig", errors="replace")
        lines = [l for l in txt.splitlines()]
        if not any(re.match(r"\s*i_know_what_i_am_doing\s*=", l) for l in lines):
            lines.append(f"i_know_what_i_am_doing = {self.auto_run}")
        if not any(l.strip().lower().startswith("chain_target") for l in lines):
            lines.append(r"chain_target = \EFI\Microsoft\Boot\bootmgfw.efi")
        # tpc_unlock / gpc_unlock 仅 Turing 支持（上游 tx-ini：GA102 拒绝 all-off，Ada 只走系统内 OVR 路线）
        if self.gpc_unlock and not any(l.strip().lower().startswith("gpc_unlock") for l in lines):
            lines.append("gpc_unlock = all-off")
        if self.tpc_unlock and not any(l.strip().lower().startswith("tpc_unlock") for l in lines):
            lines.append("tpc_unlock = all-off")
        tx.write_text("\r\n".join(lines) + "\r\n", encoding="utf-8")
        self.log("    tx.ini 配置：" + " ; ".join(l.strip() for l in lines if l.strip() and not l.strip().startswith("#")))
        for need in ("EFI/BOOT/BOOTX64.EFI", "tx.ini"):
            if not (usbroot / need).is_file():
                raise RuntimeError(f"usbroot 缺少必要文件：{need}")
        if self.tpc_unlock:
            payload = "v67-tu11x-four-plm.bin" if self.family == "tu11x" else "v67-tu10x-four-plm.bin"
            if not (usbroot / payload).is_file():
                raise RuntimeError(f"usbroot 缺少 Turing all-gates 载荷 {payload}，无法执行 TPC 解锁。")
            self.log(f"    TPC 回收载荷就绪：{payload}（tpc_unlock = all-off" + ("，gpc_unlock = all-off" if self.gpc_unlock else "") + "）")
        else:
            self.log("    该系列（RTX 30 / 40）由默认固件载荷只解锁 SS / Quadro 特性；不写入 tpc_unlock（TPC 回收不在默认路线内）。")

        # ---- 4. copy to stick
        self.log(f"▶ [3/5] 复制解锁器文件到 {letter} ...")
        count = 0
        for src in usbroot.rglob("*"):
            rel = src.relative_to(usbroot)
            target = dst / rel
            if src.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, target)
                count += 1
        if not (dst / "EFI" / "BOOT" / "BOOTX64.EFI").is_file():
            raise RuntimeError("复制后未在分区根目录找到 EFI\\BOOT\\BOOTX64.EFI。")
        self.log(f"    已复制 {count} 个文件。")

        # ---- 5. registry
        self.log("▶ [4/5] 写入驱动注册表（" + ("GSP 模式 + " if self.gsp else "") + "关闭 RTD3 + 关闭快速启动）...")
        sub = find_gpu_class_key(self.dev)
        if not sub:
            raise RuntimeError(f"未在注册表找到显卡类键（VEN_10DE&DEV_{self.dev.upper()}）。")
        class_key = CLS_PATH + "\\" + sub
        orig = {
            "EnableRuntimePowerManagement": reg_get(class_key, "EnableRuntimePowerManagement"),
            "HiberbootEnabled": reg_get(PWR_PATH, "HiberbootEnabled"),
        }
        if self.gsp:
            orig["EnableGpuFirmware"] = reg_get(class_key, "EnableGpuFirmware")
        prev = load_state() or {}
        prev_reg = (prev.get("reg") or {})
        if prev_reg.get("subkey") == sub and prev_reg.get("orig"):
            for kk in list(orig.keys()):
                if kk in prev_reg["orig"]:
                    orig[kk] = prev_reg["orig"][kk]
        if (prev.get("stick") or {}).get("created_by_tool"):
            stick_created = True
        if self.gsp:
            reg_set_dword(class_key, "EnableGpuFirmware", 1)
        reg_set_dword(class_key, "EnableRuntimePowerManagement", 0)
        reg_set_dword(PWR_PATH, "HiberbootEnabled", 0)
        if (self.gsp and reg_get(class_key, "EnableGpuFirmware") != 1) or reg_get(class_key, "EnableRuntimePowerManagement") != 0:
            raise RuntimeError("注册表写入校验失败。")
        self.log(f"    键 {sub}: " + ("EnableGpuFirmware=1, " if self.gsp else "EnableGpuFirmware 保持原样, ")
                 + "EnableRuntimePowerManagement=0, HiberbootEnabled=0（原值已备份）")

        # ---- 6. firmware entry
        self.log("▶ [5/5] 注册固件启动项 NVUEFI-Unlocker 并置顶 ...")
        old = fw_delete_named()
        if old:
            self.log("    已清理旧启动项：" + ", ".join(old))
        rc, out = bcd(["/copy", "{bootmgr}", "/d", "NVUEFI-Unlocker"])
        m = re.search(r"\{[0-9a-fA-F-]{36}\}", out)
        if rc != 0 or not m:
            raise RuntimeError("bcdedit /copy {bootmgr} 失败：" + out.strip()[:300])
        guid = m.group(0)
        for args2, label in ((["/set", guid, "device", "partition=" + letter], "device"),
                             (["/set", guid, "path", r"\EFI\BOOT\BOOTX64.EFI"], "path")):
            rc, out = bcd(args2)
            if rc != 0:
                raise RuntimeError(f"bcdedit /set {label} 失败：" + out.strip()[:300])
        rc, out = bcd(["/set", "{fwbootmgr}", "displayorder", guid, "/addfirst"])
        if rc != 0:
            raise RuntimeError("bcdedit displayorder 失败：" + out.strip()[:300])
        self.log(f"    固件启动项：NVUEFI-Unlocker {guid} → partition={letter} \\EFI\\BOOT\\BOOTX64.EFI（已置顶）")

        # ---- 7. state
        st = {
            "app_version": APP_VER,
            "deployed_at": datetime.now().isoformat(timespec="seconds"),
            "gpu": {"name": "", "dev": self.dev},
            "stick": {"letter": letter, "created_by_tool": stick_created,
                      "disk": kv.get("DISKN"), "partition": kv.get("PARTN"),
                      "src_letter": kv.get("SRC_LETTER", "")},
            "reg": {"subkey": sub, "orig": orig},
            "fw_entry_guid": guid,
            "auto_run": self.auto_run,
            "family": self.family,
            "tpc_unlock": self.tpc_unlock,
            "gpc_unlock": self.gpc_unlock,
        }
        save_state(st)
        self.log("✔ 部署完成。")
        return st


class RevertWorker(QThread):
    sig_log = Signal(str)
    sig_done = Signal(object)
    sig_err = Signal(str)

    def __init__(self, remove_partition=False):
        super().__init__()
        self.remove_partition = remove_partition

    def log(self, s):
        self.sig_log.emit(s)

    def run(self):
        try:
            self.sig_done.emit(self._revert())
        except Exception as e:
            self.sig_err.emit(str(e))

    def _revert(self):
        if not is_admin():
            raise RuntimeError("需要管理员权限，请右键程序 → 以管理员身份运行。")
        st = load_state() or {}
        summary = []

        # 1) firmware entries
        self.log("▶ [1/4] 移除固件启动项 NVUEFI-Unlocker ...")
        deleted = fw_delete_named()
        if deleted:
            self.log("    已删除：" + ", ".join(deleted))
            summary.append("固件启动项已删除")
        else:
            self.log("    未找到 NVUEFI-Unlocker 启动项（可能已删除）。")
        if fw_has_bootmgr():
            rc, out = bcd(["/set", "{fwbootmgr}", "displayorder", "{bootmgr}", "/addfirst"])
            self.log("    Windows Boot Manager 已重新置顶。" if rc == 0 else "    Windows 启动项置顶返回码 %s" % rc)

        # 2) registry
        self.log("▶ [2/4] 恢复显卡驱动注册表 ...")
        reg = st.get("reg") or {}
        sub = reg.get("subkey")
        orig = reg.get("orig") or {}
        if not sub:
            dev = (st.get("gpu") or {}).get("dev")
            if dev:
                sub = find_gpu_class_key(dev.lstrip("0") or dev)
        if sub:
            ck = CLS_PATH + "\\" + sub
            if "EnableGpuFirmware" in orig:
                o = orig.get("EnableGpuFirmware")
                if o is None:
                    reg_delete_value(ck, "EnableGpuFirmware")
                else:
                    reg_set_dword(ck, "EnableGpuFirmware", o)
            if "EnableRuntimePowerManagement" in orig:
                o = orig.get("EnableRuntimePowerManagement")
                if o is None:
                    reg_delete_value(ck, "EnableRuntimePowerManagement")
                else:
                    reg_set_dword(ck, "EnableRuntimePowerManagement", o)
            if "HiberbootEnabled" in orig:
                o = orig.get("HiberbootEnabled")
                if o is None:
                    reg_delete_value(PWR_PATH, "HiberbootEnabled")
                else:
                    reg_set_dword(PWR_PATH, "HiberbootEnabled", o)
            self.log(f"    已恢复注册表键 {sub}（" + " / ".join(orig.keys()) + "）")
            summary.append("注册表已恢复")
        else:
            # fallback: strip our signature values from any NVIDIA class key
            n = 0
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, CLS_PATH, 0, winreg.KEY_READ) as k:
                    i = 0
                    while True:
                        try:
                            s2 = winreg.EnumKey(k, i)
                        except OSError:
                            break
                        i += 1
                        if re.fullmatch(r"\d{4}", s2):
                            ck2 = CLS_PATH + "\\" + s2
                            if reg_get(ck2, "EnableGpuFirmware") == 1 and reg_get(ck2, "EnableRuntimePowerManagement") == 0:
                                reg_delete_value(ck2, "EnableGpuFirmware")
                                reg_delete_value(ck2, "EnableRuntimePowerManagement")
                                n += 1
                if n:
                    self.log(f"    已清除 {n} 个显卡键上的开核相关值。")
                    summary.append("注册表已清理")
                else:
                    self.log("    没有找到需要恢复的注册表值。")
            except OSError as e:
                self.log("    注册表清理跳过：" + str(e))

        # 3) stick files
        self.log("▶ [3/4] 清理解锁器文件 ...")
        letter = (st.get("stick") or {}).get("letter") or find_nvuefi_letter()
        stick = list_stick_root(letter)
        if stick:
            root = Path(stick + "\\")
            removed = 0
            for item in root.iterdir():
                nm = item.name.upper()
                if nm in ("SYSTEM VOLUME INFORMATION", "$RECYCLE.BIN"):
                    continue
                try:
                    if item.is_dir():
                        shutil.rmtree(item)
                    else:
                        item.unlink()
                    removed += 1
                except Exception:
                    pass
            self.log(f"    已清理 {stick} 上的 {removed} 项解锁器文件。")
            summary.append(f"已清理 {stick} 文件")
        else:
            self.log("    未找到 NVUEFI 分区，跳过文件清理。")

        # 4) optional partition removal
        if self.remove_partition:
            self.log("▶ [4/4] 删除 NVUEFI 分区并回收空间 ...")
            stk = st.get("stick") or {}
            disk, part = stk.get("disk"), stk.get("partition")
            lt = (stk.get("letter") or "").strip().rstrip(":")
            src_lt = (stk.get("src_letter") or "").strip().rstrip(":")
            try:
                disk_i = int(str(disk)) if disk not in (None, "", "None") else -1
            except Exception:
                disk_i = -1
            try:
                part_i = int(str(part)) if part not in (None, "", "None") else -1
            except Exception:
                part_i = -1
            if disk_i < 0 and not lt:
                self.log("    没有分区记录，跳过。")
            else:
                rc, out, err = run_ps_text(PS_REMOVE_PARTITION,
                                           ["-DiskNumber", str(disk_i), "-PartitionNumber", str(part_i),
                                            "-Letter", lt, "-SrcLetter", src_lt], timeout=180)
                kv = parse_kv(out)
                if kv.get("RESULT") == "REMOVED":
                    ext = kv.get("EXTEND", "")
                    self.log(f"    已删除 NVUEFI 分区；空间回收：{ext}")
                    summary.append("NVUEFI 分区已删除")
                else:
                    self.log(f"    删除分区未完成：{kv.get('DETAIL') or kv.get('RESULT') or (out + err)[-300:]}")
        else:
            self.log("▶ [4/4] 保留 NVUEFI 分区（512 MB FAT32，可选下次开核直接复用）。")

        if STATE_FILE.is_file():
            try:
                STATE_FILE.unlink()
            except Exception:
                pass
        self.log("✔ 还原完成。请重启电脑，驱动将回到出厂模式（40 SM / 未解锁）。")
        return {"summary": summary}


# ================================================================== UI =======

STYLE = """
* { font-family: "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", sans-serif; }
QMainWindow, QWidget#root { background: #0b1220; }
QLabel#title { color: #f8fafc; font-size: 24px; font-weight: 700; }
QLabel#subtitle { color: #94a3b8; font-size: 12px; }
QLabel#pill { border-radius: 11px; padding: 4px 14px; font-size: 12px; font-weight: 600; }
QFrame#card { background: #111c30; border: 1px solid #1e2d47; border-radius: 12px; }
QLabel#cardcap { color: #8aa0bd; font-size: 11px; letter-spacing: 1px; }
QLabel#cardval { color: #f1f5f9; font-size: 17px; font-weight: 700; }
QLabel#cardsub { color: #94a3b8; font-size: 11px; }
QLabel#sechead { color: #cbd5e1; font-size: 13px; font-weight: 700; }
QLabel#kvk { color: #9fb0c8; font-size: 12px; }
QLabel#kvv { color: #e2e8f0; font-size: 12px; font-weight: 600; }
QLabel#cell { border-radius: 7px; font-size: 12px; font-weight: 700; }
QLabel#rowtag { color: #a9b8cc; font-size: 12px; font-weight: 600; }
QLabel#concltitle { font-size: 17px; font-weight: 700; }
QLabel#conclbody { font-size: 12px; color: #cbd5e1; }
QFrame#perfcard { background: #111c30; border: 1px solid #1e2d47; border-radius: 12px; }
QLabel#perfcap { color: #8aa0bd; font-size: 11px; letter-spacing: 1px; font-weight: 700; }
QLabel#perfmain { color: #f8fafc; font-size: 20px; font-weight: 700; }
QLabel#perfdata { color: #cbd5e1; font-size: 12px; }
QLabel#perfsub { color: #8296b4; font-size: 11px; }
QLabel#perfpct { font-size: 30px; font-weight: 800; }
QLabel#perfpctcap { color: #8aa0bd; font-size: 11px; font-weight: 600; }
QLabel#verify { color: #cbd5e1; font-size: 12px; }
QLabel#livedata { color: #94a3b8; font-size: 12px; }
QPushButton#primary { background: #16a34a; color: white; border: none; border-radius: 9px; padding: 11px 24px; font-size: 14px; font-weight: 700; }
QPushButton#primary:hover { background: #15803d; }
QPushButton#primary:disabled { background: #1f2c42; color: #5c6d85; }
QPushButton#ghost { background: #16233a; color: #cbd5e1; border: 1px solid #2a3b59; border-radius: 9px; padding: 11px 20px; font-size: 13px; font-weight: 600; }
QPushButton#ghost:hover { background: #1c2c47; }
QPushButton#ghost:disabled { color: #56657d; }
QPushButton#danger { background: transparent; color: #f87171; border: 1px solid #7f1d1d; border-radius: 9px; padding: 11px 20px; font-size: 13px; font-weight: 600; }
QPushButton#danger:hover { background: #2a1315; }
QPushButton#danger:disabled { color: #5d4a4a; border-color: #3a2222; }
QPushButton#mini { background: transparent; color: #93c5fd; border: 1px solid #2a3b59; border-radius: 6px; padding: 3px 10px; font-size: 11px; font-weight: 600; }
QPushButton#mini:hover { background: #1c2c47; }
QPlainTextEdit#log { background: #070d18; color: #9fb3cc; border: 1px solid #1b2a42; border-radius: 10px; font-family: Consolas, "Courier New", monospace; font-size: 12px; padding: 5px; }
QProgressBar#busy { background: #101c31; border: none; border-radius: 2px; }
QProgressBar#busy::chunk { background: #3b82f6; border-radius: 2px; }
QScrollBar:vertical { background: #0b1220; width: 8px; border-radius: 4px; }
QScrollBar::handle:vertical { background: #2b3d5c; border-radius: 4px; min-height: 24px; }
"""

CELL_STYLES = {
    "ON": "background:#0f261c; border:1px solid #1f8a53; color:#86efac;",
    # Turing（GTX 16 / RTX 20）的 OFF：被熔丝关闭但健康可回收，开核时由 tpc_unlock = all-off 点亮
    "OFF": "background:#4a2c0a; border:1px solid #f59e0b; color:#fde68a; font-size:11px;",
    # 非 Turing 家族（RTX 30/40）的 OFF：出厂熔丝屏蔽，本家族不回收 TPC，用虚线与“可回收”的琥珀色区分
    "OFF_FIX": "background:#33241a; border:1px dashed #b45309; color:#e2c08c; font-size:11px;",
    # DEF/CP 映射不可读的行：OFF 无法判定是否健康，单独用灰蓝虚线，不能当作可回收
    "OFF_UNK": "background:#242b38; border:1px dashed #64748b; color:#cbd5e1; font-size:11px;",
    "DEF": "background:#4c1414; border:1px solid #ef4444; color:#fecaca;",
    "REC": "background:#3b2f4a; border:1px solid #a78bfa; color:#ddd6fe;",
    "UNK": "background:#1c2637; border:1px solid #475569; color:#94a3b8;",
}
CELL_TEXT = {"ON": "ON", "OFF": "OFF·可回收", "OFF_FIX": "OFF·出厂", "OFF_UNK": "OFF·未判",
             "DEF": "DEF", "REC": "REC", "UNK": "??"}
CELL_TIP = {"ON": "已启用 · 2 SM", "OFF": "被熔丝关闭 · 健康可回收（开核后点亮）",
            "OFF_FIX": "出厂熔丝屏蔽 · 本家族不回收 TPC", "OFF_UNK": "DEF/CP 映射不可读（无法判定是否健康）",
            "DEF": "缺陷位 · 受保护", "REC": "RECONF 屏蔽", "UNK": "未知"}


def matrix_cell_view(d, row, ci, tok):
    """矩阵单元格显示键与 tooltip。

    OFF 分三态：
      · OFF（Turing，GTX 16 / RTX 20）—— 被熔丝关闭但健康可回收，开核由 tpc_unlock = all-off 点亮；
      · OFF_FIX（RTX 30 / 40，上游不写 tpc_unlock / gpc_unlock）—— 出厂屏蔽，本家族不回收；
      · OFF_UNK（DEF/CP 映射不可读行）—— 无法判定是否健康，不计入可回收。
    """
    fam = FAMILIES.get((d or {}).get("family") or "") or {}
    tpc_ok = bool(fam.get("tpc_unlock"))
    series = fam.get("series") or "本家族"
    name = row.get("name", "?")
    if tok == "OFF":
        if row.get("unmapped"):
            shown = "OFF_UNK"
        elif tpc_ok:
            shown = "OFF"
        else:
            shown = "OFF_FIX"
    else:
        shown = tok
    tip = f"{name}.TPC{ci} · {CELL_TIP.get(shown, '')}"
    if row.get("unmapped"):
        tip = f"{name}.TPC{ci} · DEF/CP 映射不可读（无法判定是否健康）"
    elif row.get("gpc_disabled"):
        tip = f"{name}.TPC{ci} · 整组 GPC 关闭（GPC disabled）"
        tip += " · 健康可回收（gpc_unlock = all-off 两段式）" if tpc_ok else " · 出厂屏蔽，本家族不回收 TPC"
    elif shown == "OFF_FIX":
        tip = f"{name}.TPC{ci} · 出厂熔丝屏蔽（{series} 不回收 TPC，核心数保持出厂规格）"
    elif shown == "OFF":
        tip = f"{name}.TPC{ci} · 被熔丝关闭 · 健康可回收（开核后由 tpc_unlock 点亮）"
    return shown, tip


PILL_STYLES = {
    "can": "background:#123a26; color:#4ade80; border:1px solid #22c55e;",
    "done": "background:#123a26; color:#4ade80; border:1px solid #22c55e;",
    "no": "background:#3b1d1d; color:#fca5a5; border:1px solid #ef4444;",
    "err": "background:#3b1d1d; color:#fca5a5; border:1px solid #ef4444;",
    "idle": "background:#1b2a42; color:#93c5fd; border:1px solid #3b82f6;",
}
PILL_TEXT = {"can": "● 可以开核", "done": "● 已开核 · 满血", "no": "● 不可开核", "err": "● 检查异常", "idle": "● 检查中"}

CONCL_COLORS = {
    "can": ("#0f2b1c", "#22c55e", "#86efac"),
    "done": ("#0f2b1c", "#22c55e", "#86efac"),
    "no": ("#2a1515", "#ef4444", "#fca5a5"),
    "err": ("#2a1515", "#ef4444", "#fca5a5"),
    "idle": ("#13213a", "#3b82f6", "#93c5fd"),
}


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} v{APP_VER}")
        try:
            _ic = load_icon()
            if not _ic.isNull():
                self.setWindowIcon(_ic)
        except Exception:
            pass
        self._init_window_size()
        self.d = None
        self.kind = "idle"
        self.worker = None
        self.busy = False
        self.busy_kind = ""
        self.deploy_info = {"mode": "none"}
        self.boot_diag = {}
        self._diag_compact = False
        self._busy_t0 = 0.0
        self.log_expanded = False
        self._tick = QTimer(self)
        self._tick.setInterval(1000)
        self._tick.timeout.connect(self._on_tick)
        self._build_ui()
        self._refresh_static()
        QTimer.singleShot(250, self.do_check)

    # ---------- ui construction
    def _init_window_size(self):
        """按内容与屏幕可用区域定初始窗口大小（无滚动条，窗口可以更大）。"""
        w, h = 1280, 1000
        try:
            scr = QApplication.primaryScreen()
            if scr is not None:
                av = scr.availableGeometry()
                w = min(w, max(920, av.width() - 32))
                h = min(h, max(760, av.height() - 48))
        except Exception:
            pass
        self.resize(w, h)

    def _fit_window_height(self):
        """按当前内容自然高度贴合窗口，避免内容被裁切（不出现滚动条）。"""
        try:
            if not self.isVisible():
                return
            cw = self.centralWidget()
            if cw is None:
                return
            lay = cw.layout()
            if lay is not None:
                lay.activate()
            need = cw.minimumSizeHint().height()
            frame = max(0, self.frameGeometry().height() - self.geometry().height())
            target = need + frame + 2
            scr = self.screen()
            if scr is not None:
                target = min(target, scr.availableGeometry().height())
            target = max(640, int(target))
            if abs(target - self.height()) >= 2:
                self.resize(self.width(), target)
        except Exception:
            pass

    def _build_ui(self):
        root = QWidget(objectName="root")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(22, 10, 22, 8)
        outer.setSpacing(8)

        self._outer = outer
        self._outer.setSpacing(8)

        # header (图标 + 标题 + 计时 + 状态徽章)
        h = QHBoxLayout()
        h.setSpacing(10)
        ic_lbl = QLabel()
        try:
            pm = load_icon().pixmap(32, 32)
            if pm is not None and not pm.isNull():
                ic_lbl.setPixmap(pm)
                ic_lbl.setFixedSize(32, 32)
                h.addWidget(ic_lbl, 0, Qt.AlignVCenter)
        except Exception:
            pass
        left = QVBoxLayout()
        left.setSpacing(1)
        t = QLabel(APP_NAME, objectName="title")
        left.addWidget(t)
        self.lbl_sub = QLabel("支持 GTX 16 · RTX 20 / 30 / 40 系列 · 核心检查 / 开核 / 还原", objectName="subtitle")
        left.addWidget(self.lbl_sub)
        h.addLayout(left)
        h.addStretch(1)
        self.lbl_elapsed = QLabel("", objectName="subtitle")
        h.addWidget(self.lbl_elapsed, 0, Qt.AlignVCenter)
        self.pill = QLabel(PILL_TEXT["idle"], objectName="pill")
        self.pill.setStyleSheet(PILL_STYLES["idle"])
        h.addWidget(self.pill, 0, Qt.AlignVCenter)
        outer.addLayout(h)

        # 忙碌时的细进度条（不确定进度）
        self.pbar = QProgressBar(objectName="busy")
        self.pbar.setRange(0, 0)
        self.pbar.setTextVisible(False)
        self.pbar.setFixedHeight(4)
        self.pbar.hide()
        outer.addWidget(self.pbar)

        # performance position banner
        self.perf_card = QFrame(objectName="perfcard")
        pl = QHBoxLayout(self.perf_card)
        pl.setContentsMargins(18, 8, 18, 8)
        pl.setSpacing(14)
        pv = QVBoxLayout()
        pv.setSpacing(1)
        pv.addWidget(QLabel("性能定位（按当前激活核心数估算）", objectName="perfcap"))
        self.perf_main = QLabel("正在评估性能定位…", objectName="perfmain")
        self.perf_main.setWordWrap(True)
        self.perf_data = QLabel("", objectName="perfdata")
        self.perf_data.setWordWrap(True)
        self.perf_sub = QLabel("同架构按 CUDA 数线性估算，实际受核心频率与显存带宽影响", objectName="perfsub")
        self.perf_sub.setWordWrap(True)
        pv.addWidget(self.perf_main)
        pv.addWidget(self.perf_data)
        pv.addWidget(self.perf_sub)
        pl.addLayout(pv, 1)
        pr = QVBoxLayout()
        pr.setSpacing(0)
        self.perf_pct = QLabel("--%", objectName="perfpct")
        self.perf_pct.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        pcap2 = QLabel("状态", objectName="perfpctcap")
        pcap2.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        pr.addWidget(self.perf_pct)
        pr.addWidget(pcap2, 0, Qt.AlignRight)
        pl.addLayout(pr)
        self.perf_card.setStyleSheet("QFrame#perfcard { background:#111c30; border:1px solid #1e2d47; border-radius:12px; }")
        self.perf_pct.setStyleSheet("color:#64748b;")
        outer.addWidget(self.perf_card)

        # metric cards
        cards = QHBoxLayout()
        cards.setSpacing(10)
        self.card_tpc = self._mk_card("已激活 TPC", "-- / --", "每 TPC = 2 SM")
        self.card_sm = self._mk_card("已激活 SM / CUDA 核心", "-- / --", "Turing 64 CUDA/SM · Ampere/Ada 128 CUDA/SM")
        self.card_plm = self._mk_card("PLM 门", "--", "读取 8 个 PLM 门状态")
        self.card_ver = self._mk_card("解锁判定（FEAT 覆盖）", "--", "SS / Quadro 覆盖状态")
        for c in (self.card_tpc, self.card_sm, self.card_plm, self.card_ver):
            cards.addWidget(c[0], 1)
        outer.addLayout(cards)

        # matrix card
        mcard = QFrame(objectName="card")
        ml = QVBoxLayout(mcard)
        ml.setContentsMargins(16, 8, 16, 10)
        ml.setSpacing(5)
        mh = QHBoxLayout()
        mh.addWidget(QLabel("核心开关矩阵（GPC × TPC）", objectName="sechead"))
        mh.addStretch(1)
        self.lbl_matrix_note = QLabel("")
        self.lbl_matrix_note.setStyleSheet("color:#94a3b8; font-size:12px;")
        self.lbl_matrix_note.setWordWrap(True)
        self.lbl_matrix_note.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        mh.addWidget(self.lbl_matrix_note, 1)
        ml.addLayout(mh)
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(8)
        self.grid.setVerticalSpacing(5)
        ml.addLayout(self.grid)
        self._render_matrix_placeholder()
        outer.addWidget(mcard)

        # conclusion card
        self.ccard = QFrame(objectName="card")
        cl = QVBoxLayout(self.ccard)
        cl.setContentsMargins(18, 9, 18, 9)
        cl.setSpacing(4)
        self.concl_title = QLabel("正在检查核心情况…", objectName="concltitle")
        self.concl_body = QLabel("请稍候，正在运行只读诊断（不会修改任何设置）。", objectName="conclbody")
        self.concl_body.setWordWrap(True)
        self.concl_body.setTextInteractionFlags(Qt.TextSelectableByMouse)
        cl.addWidget(self.concl_title)
        cl.addWidget(self.concl_body)
        outer.addWidget(self.ccard)

        # details card (3 列 × 4 行 + 校验条 + 实时状态)
        dcard = QFrame(objectName="card")
        dl = QVBoxLayout(dcard)
        dl.setContentsMargins(16, 8, 16, 9)
        dl.setSpacing(4)
        dh = QHBoxLayout()
        dh.addWidget(QLabel("检测明细", objectName="sechead"))
        dh.addStretch(1)
        self.lbl_state = QLabel("", objectName="subtitle")
        self.lbl_state.setWordWrap(True)
        self.lbl_state.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.lbl_state.setTextInteractionFlags(Qt.TextSelectableByMouse)
        dh.addWidget(self.lbl_state, 1)
        dl.addLayout(dh)
        g = QGridLayout()
        g.setHorizontalSpacing(10)
        g.setVerticalSpacing(4)
        self.kv = {}
        keys = [
            ("gpu", "显卡"), ("driver", "驱动版本"), ("vbios", "VBIOS"), ("ss", "FEAT 覆盖"),
            ("chip", "芯片 / 规格"), ("gsp", "驱动模式"), ("secure", "安全启动"), ("plm", "FEAT_PLM"),
            ("ensw", "EN_SW_OVERRIDE"), ("canary", "金丝雀"), ("rebar", "ReBAR"), ("rtd3", "RTD3 电源"),
        ]
        self._kv_caps = keys
        for i, (k, cap) in enumerate(keys):
            c, r = divmod(i, 4)
            kl = QLabel(cap, objectName="kvk")
            vl = QLabel("--", objectName="kvv")
            vl.setWordWrap(True)
            vl.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            vl.setTextInteractionFlags(Qt.TextSelectableByMouse)
            g.addWidget(kl, r, c * 2)
            g.addWidget(vl, r, c * 2 + 1)
            g.setColumnMinimumWidth(c * 2, 74)
            g.setColumnStretch(c * 2 + 1, 1)
            self.kv[k] = vl
        dl.addLayout(g)
        self.lbl_verify = QLabel("流水线校验：--", objectName="verify")
        self.lbl_verify.setTextFormat(Qt.RichText)
        self.lbl_verify.setWordWrap(True)
        dl.addWidget(self.lbl_verify)
        self.lbl_live = QLabel("", objectName="livedata")
        self.lbl_live.setWordWrap(True)
        self.lbl_live.hide()
        dl.addWidget(self.lbl_live)
        outer.addWidget(dcard)

        # buttons
        bh = QHBoxLayout()
        bh.setSpacing(10)
        self.btn_check = QPushButton("重新检查")
        self.btn_check.setObjectName("ghost")
        self.btn_check.clicked.connect(self.do_check)
        self.btn_unlock = QPushButton("开始开核")
        self.btn_unlock.setObjectName("primary")
        self.btn_unlock.clicked.connect(self.ask_unlock)
        self.btn_unlock.setEnabled(False)
        self.btn_revert = QPushButton("还原 / 回退")
        self.btn_revert.setObjectName("danger")
        self.btn_revert.clicked.connect(self.ask_revert)
        self.btn_revert.setEnabled(False)
        bh.addWidget(self.btn_revert)
        bh.addStretch(1)
        bh.addWidget(self.btn_check)
        bh.addWidget(self.btn_unlock)
        outer.addLayout(bh)

        # log header + log
        lh = QHBoxLayout()
        lh.setSpacing(8)
        lh.addWidget(QLabel("运行日志", objectName="sechead"))
        lh.addStretch(1)
        self.btn_copy = QPushButton("复制报告")
        self.btn_copy.setObjectName("mini")
        self.btn_copy.clicked.connect(self.copy_report)
        self.btn_export = QPushButton("导出报告")
        self.btn_export.setObjectName("mini")
        self.btn_export.clicked.connect(self.export_report)
        self.btn_log = QPushButton("展开 ▾")
        self.btn_log.setObjectName("mini")
        self.btn_log.clicked.connect(self.toggle_log)
        lh.addWidget(self.btn_copy)
        lh.addWidget(self.btn_export)
        lh.addWidget(self.btn_log)
        outer.addLayout(lh)
        self.log = QPlainTextEdit(objectName="log")
        self.log.setReadOnly(True)
        self.log.setFixedHeight(56)
        self.log.setPlainText("就绪。")
        outer.addWidget(self.log)

        # footer（分两行，可换行，避免长路径撑宽窗口）
        ft = QVBoxLayout()
        ft.setSpacing(1)
        self.lbl_foot = QLabel("", objectName="subtitle")
        self.lbl_foot.setWordWrap(True)
        self.lbl_foot.setTextInteractionFlags(Qt.TextSelectableByMouse)
        ft.addWidget(self.lbl_foot)
        self.lbl_foot2 = QLabel("开核会修改驱动注册表、磁盘分区与固件启动项，请先阅读说明", objectName="subtitle")
        self.lbl_foot2.setWordWrap(True)
        self.lbl_foot2.setAlignment(Qt.AlignRight)
        ft.addWidget(self.lbl_foot2)
        outer.addLayout(ft)
        outer.addStretch(1)

    def _apply_perf(self, d, kind):
        """顶部性能定位横幅：主句 + 数据行 + 估算口径说明。"""
        p = d.get("perf") if d else None
        base = "QFrame#perfcard { background:#111c30; border:1px solid #1e2d47; border-radius:12px; }"
        default_sub = "同架构按 CUDA 数线性估算，实际受核心频率与显存带宽影响"
        if p and p.get("why"):
            self.perf_main.setText("性能定位不适用")
            self.perf_data.setText("")
            self.perf_sub.setText(p["why"])
            self.perf_pct.setText("--%")
            self.perf_pct.setStyleSheet("color:#64748b;")
            self.perf_card.setStyleSheet(base)
            return
        if not p or not p.get("ok"):
            self.perf_main.setText("性能定位不可用（未读到核心状态）")
            self.perf_data.setText("")
            self.perf_sub.setText("请先完成核心检查")
            self.perf_pct.setText("--%")
            self.perf_pct.setStyleSheet("color:#64748b;")
            self.perf_card.setStyleSheet(base)
            return
        self.perf_main.setText(f"目前显卡性能约等于 {p['equiv']}")
        self.perf_pct.setText(f"{p['pct']}%")
        head = f"{p['sm']}/{p['sm_full']} SM · {p['cuda']} CUDA · 满血度 {p['filled']}%"
        gain = ""
        if kind == "done":
            if p.get("delta") is not None and p["delta"] > 0 and p.get("factory"):
                gain = (f" · 收益对比：出厂 {p['factory']}（{p.get('fac_sm', '?')}/{p['sm_full']} SM · {p.get('pre_filled', '?')}%）"
                        f" → 现在 {p['equiv']}（{p['sm']}/{p['sm_full']} SM · {p['filled']}%），约 +{p['delta']}%")
            elif p.get("delta"):
                gain = f" · 相比出厂 {p['factory']} {p['delta']:+d}%"
        elif kind == "can" and p.get("gain_equiv"):
            gain = (f" · 开核收益预估：当前 {p['equiv']}（{p['sm']}/{p['sm_full']} SM · {p['filled']}%）"
                    f" → 开核后约等于 {p['gain_equiv']}（{p['sm_full']}/{p['sm_full']} SM · 100%），约 +{p['gain_pct']}%")
        elif p.get("delta") is not None and p["delta"] > 0:
            gain = f" · 相比出厂 {p['factory']} 约 +{p['delta']}%"
        self.perf_data.setText(head + gain)
        self.perf_sub.setText(f"{p.get('arch_cn', '')} 架构 · 每 SM {p.get('cuda_per_sm', 64)} CUDA · {default_sub}")
        if kind == "done":
            self.perf_card.setStyleSheet("QFrame#perfcard { background:#0f2b1c; border:1px solid #22c55e; border-radius:12px; }")
            self.perf_pct.setStyleSheet("color:#4ade80;")
        elif kind == "can":
            self.perf_card.setStyleSheet("QFrame#perfcard { background:#111c30; border:1px solid #3b82f6; border-radius:12px; }")
            self.perf_pct.setStyleSheet("color:#93c5fd;")
        elif kind in ("no", "err"):
            self.perf_card.setStyleSheet("QFrame#perfcard { background:#1a1418; border:1px solid #7f1d1d; border-radius:12px; }")
            self.perf_pct.setStyleSheet("color:#fca5a5;")
        else:
            self.perf_card.setStyleSheet(base)
            self.perf_pct.setStyleSheet("color:#e2e8f0;")

    def _mk_card(self, cap, val, sub):
        f = QFrame(objectName="card")
        l = QVBoxLayout(f)
        l.setContentsMargins(16, 11, 16, 11)
        l.setSpacing(1)
        c = QLabel(cap, objectName="cardcap")
        v = QLabel(val, objectName="cardval")
        s = QLabel(sub, objectName="cardsub")
        l.addWidget(c)
        l.addWidget(v)
        l.addWidget(s)
        return (f, v, s, c)

    def _clear_grid(self):
        while self.grid.count():
            it = self.grid.takeAt(0)
            w = it.widget()
            if w:
                w.setParent(None)
                w.deleteLater()

    def _set_dense(self, dense, ultra=False):
        """矩阵行很多（如 AD102 12 行）时收紧外层间距，保证 1080p 一屏仍无滚动条。"""
        try:
            if dense and ultra:
                self._outer.setSpacing(4)
                self._outer.setContentsMargins(22, 4, 22, 4)
            elif dense:
                self._outer.setSpacing(5)
                self._outer.setContentsMargins(22, 6, 22, 6)
            else:
                self._outer.setSpacing(8)
                self._outer.setContentsMargins(22, 10, 22, 8)
        except Exception:
            pass

    def _render_matrix_placeholder(self):
        self._set_dense(False)
        self._clear_grid()
        for c in range(4):
            h = QLabel(f"TPC{c}")
            h.setAlignment(Qt.AlignCenter)
            h.setStyleSheet("color:#6b7f9b; font-size:11px; font-weight:600;")
            self.grid.addWidget(h, 0, c + 1)
        h = QLabel("激活")
        h.setStyleSheet("color:#6b7f9b; font-size:11px; font-weight:600;")
        h.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.grid.addWidget(h, 0, 5)
        for g in range(6):
            rl = QLabel(f"GPC{g}", objectName="rowtag")
            self.grid.addWidget(rl, g + 1, 0)
            for c in range(4):
                cell = QLabel("--", objectName="cell")
                cell.setAlignment(Qt.AlignCenter)
                cell.setMinimumSize(96, 30)
                cell.setStyleSheet(CELL_STYLES["UNK"] + "border-radius:7px;")
                self.grid.addWidget(cell, g + 1, c + 1)
            cnt = QLabel("--", objectName="rowtag")
            cnt.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            cnt.setMinimumWidth(86)
            self.grid.addWidget(cnt, g + 1, 5)
        self.grid.setColumnStretch(0, 0)
        for c in range(1, 5):
            self.grid.setColumnStretch(c, 1)

    def _render_matrix(self, d):
        if not d or not d.get("matrix"):
            self._render_matrix_placeholder()
            self.lbl_matrix_note.setText("未读到核心矩阵")
            return
        self._clear_grid()
        nrows = len(d["matrix"])
        nmax = max(len(r["cells"]) for r in d["matrix"])
        # GPC 行多（如 GA102 7 行、AD102 12 行）时压缩单元格高度，保证 1080p 一屏仍无滚动条；
        # 结论卡片带诊断提示（_diag_compact）时对 7 行以上矩阵再收紧一档。
        dc = bool(getattr(self, "_diag_compact", False))
        cell_h = 30 if nrows <= 6 else (25 if nrows <= 8 else (22 if nrows <= 9 else 18))
        if dc and nrows > 9:
            self.grid.setVerticalSpacing(1)
            self._set_dense(True, ultra=True)
        else:
            self.grid.setVerticalSpacing(2 if nrows > 9 else (4 if nrows > 6 else 5))
            self._set_dense(nrows > 9 or (dc and nrows >= 7))
        for c in range(nmax):
            h = QLabel(f"TPC{c}")
            h.setAlignment(Qt.AlignCenter)
            h.setStyleSheet("color:#6b7f9b; font-size:11px; font-weight:600;")
            self.grid.addWidget(h, 0, c + 1)
        h = QLabel("激活")
        h.setAlignment(Qt.AlignCenter)
        h.setStyleSheet("color:#6b7f9b; font-size:11px; font-weight:600;")
        self.grid.addWidget(h, 0, nmax + 2)
        fam_ui = FAMILIES.get(d.get("family") or "") or {}
        fixed_off = 0
        reclaim_off = 0
        for gi, r in enumerate(d["matrix"]):
            rl = QLabel(r["name"], objectName="rowtag")
            self.grid.addWidget(rl, gi + 1, 0)
            for ci in range(nmax):
                if ci >= len(r["cells"]):
                    # 混合宽度 die（如 AD103 的 GPC3 只有 4 个 TPC）：不存在的列留空占位
                    blank = QLabel("")
                    blank.setFixedHeight(cell_h)
                    self.grid.addWidget(blank, gi + 1, ci + 1)
                    continue
                tok = r["cells"][ci]
                shown, tip = matrix_cell_view(d, r, ci, tok)
                if shown == "OFF_FIX":
                    fixed_off += 1
                elif shown == "OFF":
                    reclaim_off += 1
                cell = QLabel(CELL_TEXT.get(shown, "??"), objectName="cell")
                cell.setAlignment(Qt.AlignCenter)
                cell.setFixedHeight(cell_h)
                cell.setMinimumWidth(96 if nmax <= 4 else 80)
                cell.setStyleSheet(CELL_STYLES.get(shown, CELL_STYLES["UNK"]) + "border-radius:7px;")
                cell.setToolTip(tip)
                self.grid.addWidget(cell, gi + 1, ci + 1)
            cnt = QLabel(f"{r['active']} / {len(r['cells'])} TPC", objectName="rowtag")
            cnt.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            cnt.setMinimumWidth(86)
            self.grid.addWidget(cnt, gi + 1, nmax + 2)
        self.grid.setColumnStretch(0, 0)
        for c in range(1, nmax + 1):
            self.grid.setColumnStretch(c, 1)
        lay = d.get("layout") or f"{d.get('gpc_n', '?')} GPC × {d.get('tpc_n', '?')} TPC × 2 SM"
        note = f"芯片 {d.get('die', '?')} · 满 die {lay} = {d.get('full_tpc', '?')} TPC / {d.get('full_sm', '?')} SM"
        if fixed_off:
            note += " · OFF·出厂＝出厂屏蔽，不回收 TPC"
        elif reclaim_off:
            note += " · OFF·可回收＝开核后点亮"
        self.lbl_matrix_note.setText(note)

    # ---------- helpers
    def logline(self, s, ts=True):
        s = str(s)
        if ts and s and not s.startswith("["):
            s = f"[{datetime.now().strftime('%H:%M:%S')}] {s}"
        self.log.appendPlainText(s)
        self.log.verticalScrollBar().setValue(self.log.verticalScrollBar().maximum())

    def _on_tick(self):
        if not self.busy:
            return
        n = int(time.time() - self._busy_t0)
        self.lbl_elapsed.setText(f"已用 {n} 秒")
        if self.busy_kind == "check":
            self.concl_title.setText(f"正在检查核心情况…（已用 {n} 秒）")

    def _has_deploy(self):
        return (self.deploy_info or {}).get("mode", "none") in ("tool", "manual", "partition")

    def _set_busy(self, busy, msg="", kind=""):
        self.busy = busy
        self.btn_check.setEnabled(not busy)
        self.btn_revert.setEnabled((not busy) and self._has_deploy())
        if busy:
            self.busy_kind = kind
            self._busy_t0 = time.time()
            self.lbl_elapsed.setText("已用 0 秒")
            self.pbar.show()
            self._tick.start()
            self.btn_unlock.setEnabled(False)
            if msg:
                self.logline(msg)
        else:
            self.busy_kind = ""
            self._tick.stop()
            self.pbar.hide()
            self.lbl_elapsed.setText("")
            self.btn_unlock.setEnabled(self.kind in ("can", "done"))

    def toggle_log(self):
        self.log_expanded = not self.log_expanded
        self.log.setFixedHeight(120 if self.log_expanded else 56)
        self.btn_log.setText("收起 ▴" if self.log_expanded else "展开 ▾")
        QTimer.singleShot(0, self._fit_window_height)

    def copy_report(self):
        txt = self.build_report(include_raw=False)
        try:
            QApplication.clipboard().setText(txt)
            self.logline(f"诊断报告已复制到剪贴板（{len(txt)} 字符）。")
        except Exception as e:
            QMessageBox.warning(self, "复制失败", str(e))

    def export_report(self):
        txt = self.build_report(include_raw=True)
        dflt = WORK_DIR / f"NvUnlockTool_report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
        desk = Path.home() / "Desktop"
        path = (desk / dflt.name) if desk.is_dir() else dflt
        try:
            fn, _f = QFileDialog.getSaveFileName(self, "导出诊断报告", str(path), "文本文件 (*.txt);;所有文件 (*.*)")
        except Exception:
            fn = str(path)
        if not fn:
            return
        try:
            Path(fn).write_text(txt, encoding="utf-8-sig")
            self.logline(f"诊断报告已导出：{fn}（{len(txt)} 字符）")
        except Exception as e:
            QMessageBox.warning(self, "导出失败", str(e))

    def build_report(self, include_raw=False):
        d = self.d or {}
        L = []
        ap = L.append
        ap("=" * 68)
        ap(f" {APP_NAME} (NvUnlockTool) v{APP_VER} — 诊断报告")
        ap(f" 生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        try:
            ap(f" 系统：{platform.platform()}")
        except Exception:
            pass
        ap(f" 组件：{pkg_info()}")
        ap(f" 部署状态：{self._state_text()}")
        ap("=" * 68)
        ap("")
        if d:
            _k, title, detail, _c = classify(d)
            ap(f"[结论] {title}")
            for ln in str(detail).splitlines():
                ap("  " + ln)
            ap("")
            p = d.get("perf") or {}
            if p.get("ok"):
                ap(f"[性能定位] 目前显卡性能约等于 {p['equiv']} · {p['pct']}% 状态"
                   f"（{p['sm']}/{p['sm_full']} SM · {p['cuda']} CUDA · 满血度 {p['filled']}%）")
                if p.get("delta"):
                    ap(f"  相比出厂 {p.get('factory')}：{p['delta']:+d}%")
                if p.get("gain_equiv"):
                    ap(f"  开核后预计约等于 {p['gain_equiv']}（约 +{p['gain_pct']}%）")
                ap("  说明：同架构按 CUDA 数线性估算，实际受核心频率与显存带宽影响")
                ap("")
            ap(f"[核心矩阵] 芯片 {d.get('die') or '?'} · 满 die {d.get('layout') or '?'} = {d.get('full_tpc', '?')} TPC / {d.get('full_sm', '?')} SM")
            if d.get("matrix"):
                nmax = max(len(r["cells"]) for r in d["matrix"])
                ap("          " + " ".join(f"TPC{i:<2}" for i in range(nmax)) + "  激活")
                for r in d["matrix"]:
                    parts = []
                    for i in range(nmax):
                        if i < len(r["cells"]):
                            parts.append(f"[{CELL_TEXT.get(r['cells'][i], '??'):^4}]")
                        else:
                            parts.append("     ")
                    cells = " ".join(parts)
                    ap(f"  {r['name']}  {cells}   {r['active']}/{len(r['cells'])} TPC")
            ap(f"  total: {d.get('active_tpc')}/{d.get('full_tpc')} TPC = {d.get('active_sm')}/{d.get('full_sm')} SM")
            ap("")
            ap("[检测明细]")
            for k, cap in self._kv_caps:
                ap(f"  {cap}：{self.kv[k].text()}")
            ap(f"  [流水线校验] {verify_plain(d)}")
            live = (self.lbl_live.text() or "").strip()
            if live and self.lbl_live.isVisible():
                ap(f"  [实时状态] {live}")
            try:
                bd_lines = boot_diag_report_lines(getattr(self, "boot_diag", None), unlocked=bool(d.get("unlocked")))
            except Exception:
                bd_lines = []
            if bd_lines:
                ap("")
                ap("[开机解锁诊断]")
                for ln in bd_lines:
                    ap("  " + ln)
            ap("")
        ap("[运行日志]")
        ap(self.log.toPlainText())
        ap("")
        if include_raw and d.get("raw"):
            ap("[原始 ssdiag 输出]")
            ap(d.get("raw"))
        return "\r\n".join(L)

    def _refresh_static(self):
        self.lbl_foot.setText(f"v{APP_VER} · 组件：{pkg_info()} · 目录：{UNLOCKER_DIR}")
        try:
            self.deploy_info = detect_deployment()
        except Exception:
            self.deploy_info = {"mode": "none"}
        self.lbl_state.setText(self._state_text())
        has = self._has_deploy()
        self.btn_revert.setEnabled(has and not self.busy)
        self.btn_revert.setToolTip("删除 NVUEFI 启动项、恢复注册表并清理解锁器文件" if has
                                   else "未检测到开核部署，无需还原")
        if not UNLOCKER_DIR.is_dir():
            self.lbl_foot2.setText("⚠ 未找到 nv-uefi-unlocker 文件夹：请把它放在本程序同一目录下")
        elif not find_ssdiag() or not find_make_script():
            self.lbl_foot2.setText("⚠ nv-uefi-unlocker 文件夹内容不完整（缺 ssdiag-*.exe 或 make-usbroot.ps1）")
        QTimer.singleShot(0, self._fit_window_height)

    def _state_text(self):
        di = self.deploy_info or {}
        m = di.get("mode", "none")
        if m == "tool":
            return (f"已部署（本工具）：{str(di.get('deployed_at', '')).replace('T', ' ')} · 启动项 {di.get('guid', '')}"
                    f" · 分区 {(di.get('letter') or '?')}")
        if m == "manual":
            lt = f" · 分区 {di.get('letter')}" if di.get("letter") else ""
            return f"已部署（手工或其它方式）：启动项 {di.get('guid', '')}{lt}"
        if m == "partition":
            return f"检测到 NVUEFI 分区 {di.get('letter')}，但未找到开机启动项"
        return "尚未部署开核（开机不会自动开核）"

    def _pill(self, kind, text=None):
        self.pill.setText(text or PILL_TEXT.get(kind, kind))
        self.pill.setStyleSheet(PILL_STYLES.get(kind, PILL_STYLES["idle"]))

    # ---------- check
    def do_check(self):
        if self.busy:
            return
        self.d = None
        self.kind = "idle"
        self._set_busy(True, "开始检查核心情况 ...", kind="check")
        self._pill("idle", "● 检查中…")
        self.concl_title.setText("正在检查核心情况…（已用 0 秒）")
        self.concl_body.setText("正在运行只读诊断（ssdiag，不会写入任何寄存器）。首次加载探针驱动约需 30~90 秒，请稍候。")
        self.concl_title.setStyleSheet("color:#93c5fd;")
        self.concl_body.setStyleSheet("color:#94a3b8;")
        self.ccard.setStyleSheet("QFrame#card { background:#111c30; border:1px solid #1e3a5f; border-radius:12px; }")
        self.perf_main.setText("正在评估性能定位…")
        self.perf_data.setText("")
        self.perf_sub.setText("同架构按 CUDA 数线性估算，实际受核心频率与显存带宽影响")
        self.perf_pct.setText("--%")
        self.perf_pct.setStyleSheet("color:#64748b;")
        self.perf_card.setStyleSheet("QFrame#perfcard { background:#111c30; border:1px solid #1e3a5f; border-radius:12px; }")
        self._render_matrix_placeholder()
        self.btn_unlock.setEnabled(False)
        for k, v in self.kv.items():
            v.setText("…")
            v.setToolTip("")
        self.lbl_verify.setText("流水线校验：诊断中…")
        self.lbl_live.hide()
        self.worker = CheckWorker()
        self.worker.sig_log.connect(self.logline)
        self.worker.sig_ok.connect(self.on_check_ok)
        self.worker.sig_err.connect(self.on_check_err)
        self.worker.start()

    def on_check_ok(self, d):
        self.d = d
        self._set_busy(False)
        self._apply_result(d)

    def on_check_err(self, msg):
        self._set_busy(False)
        self.kind = "err"
        self._pill("err")
        self.concl_title.setText("检查失败")
        self.concl_title.setStyleSheet("color:#fca5a5;")
        self.concl_body.setText(msg)
        self.concl_body.setStyleSheet("color:#fecaca;")
        self.ccard.setStyleSheet("QFrame#card { background:#2a1515; border:1px solid #ef4444; border-radius:12px; }")
        self._apply_perf(None, "err")
        self.lbl_verify.setText("流水线校验：未获取（诊断失败）")
        self.lbl_live.hide()
        self.logline("✖ " + msg)
        self.btn_unlock.setEnabled(False)
        QTimer.singleShot(0, self._fit_window_height)

    @staticmethod
    def _verify_html(d):
        segs, note = verify_summary(d)
        if not segs:
            return "流水线校验：--"
        sym = {"ok": ("✔", "#4ade80"), "bad": ("✘", "#fca5a5"), "warn": ("✘", "#94a3b8")}
        out = []
        for txt, k in segs:
            s, col = sym.get(k, ("·", "#94a3b8"))
            out.append(f'{txt} <span style="color:{col}; font-weight:700;">{s}</span>')
        h = "流水线校验：" + " · ".join(out)
        if note:
            h += f'　<span style="color:#7f92ad; font-weight:400;">{note}</span>'
        return h

    def _fill_details(self, d):
        kv = self.kv
        kv["gpu"].setText(f"{short_gpu(d.get('gpu_name'))}  [{d.get('gpu_id') or '--'}]")
        kv["gpu"].setToolTip(d.get("gpu_name") or "")
        fam_i = FAMILIES.get(d.get("family") or "") or {}
        spec_i = die_spec(d.get("die"))
        kv["chip"].setText(f"{d.get('die') or '--'} · {d.get('full_tpc', '?')} TPC / {d.get('full_sm', '?')} SM"
                           + (f" · {fam_i.get('series')}" if fam_i else ""))
        kv["chip"].setToolTip(f"完整 die：{d.get('layout') or '--'} = {d.get('full_tpc', '?')} TPC / {d.get('full_sm', '?')} SM"
                              + (f"（{spec_i.get('models')}）" if spec_i and spec_i.get("models") else ""))
        if d.get("driver_short") or d.get("driver_ver4") or d.get("driver_date"):
            drv = d.get("driver_short") or "驱动"
            extra = " · ".join(x for x in (d.get("driver_ver4"), d.get("driver_date")) if x)
            if extra:
                drv += f"（{extra}）"
        else:
            drv = (d.get("driver") or "--")[:48]
        kv["driver"].setText(drv)
        kv["driver"].setToolTip(d.get("driver_raw") or "")
        gsp = d.get("gsp_mode") or ""
        turing_i = bool((FAMILIES.get(d.get("family") or "") or {}).get("tpc_unlock"))
        if gsp == "GSP":
            kv["gsp"].setText("GSP 模式")
            kv["gsp"].setStyleSheet("color:#4ade80; font-size:12px; font-weight:600;")
        elif gsp == "UNSET":
            if turing_i:
                kv["gsp"].setText("未设置（Legacy 默认）")
                kv["gsp"].setStyleSheet("color:#fbbf24; font-size:12px; font-weight:600;")
            else:
                kv["gsp"].setText("驱动默认")
                kv["gsp"].setStyleSheet("color:#4ade80; font-size:12px; font-weight:600;")
        elif gsp:
            kv["gsp"].setText("Legacy 模式")
            kv["gsp"].setStyleSheet("color:#fbbf24; font-size:12px; font-weight:600;")
        else:
            kv["gsp"].setText("--")
            kv["gsp"].setStyleSheet("color:#e2e8f0; font-size:12px; font-weight:600;")
        kv["gsp"].setToolTip(d.get("gsp_raw") or "")
        kv["vbios"].setText(d.get("vbios") or "--")
        sb = (d.get("secure_boot") or "?").upper()
        if sb == "OFF":
            kv["secure"].setText("已关闭（开核前提）")
            kv["secure"].setStyleSheet("color:#cbd5e1; font-size:12px; font-weight:600;")
        elif sb == "ON":
            kv["secure"].setText("已开启（建议关闭）")
            kv["secure"].setStyleSheet("color:#fbbf24; font-size:12px; font-weight:600;")
        else:
            kv["secure"].setText("未知")
            kv["secure"].setStyleSheet("color:#e2e8f0; font-size:12px; font-weight:600;")
        kv["secure"].setToolTip(f"Secure Boot = {d.get('secure_boot') or '?'}（加载解锁器要求关闭）")
        kv["ss"].setText(f"SS0 {norm_hex(d.get('ss0'))} · SS1 {norm_hex(d.get('ss1'))}")
        kv["ss"].setToolTip(f"SS0 {d.get('ss0') or '--'} / SS1 {d.get('ss1') or '--'}")
        kv["plm"].setText(d.get("feat_plm") or "--")
        kv["ensw"].setText(d.get("en_sw") or "--")
        kv["ensw"].setStyleSheet("color:#4ade80; font-size:12px; font-weight:600;" if d.get("en_sw") and d.get("en_sw") != "0x00000000" else "color:#94a3b8; font-size:12px; font-weight:600;")
        can = d.get("canary") or "--"
        can_txt = {"intact": "intact（完好）", "cleared": "cleared（未生效）"}.get(can, can)
        kv["canary"].setText(can_txt)
        kv["canary"].setStyleSheet("color:#4ade80; font-size:12px; font-weight:600;" if can == "intact" else ("color:#fbbf24; font-size:12px; font-weight:600;" if can == "cleared" else "color:#e2e8f0; font-size:12px; font-weight:600;"))
        kv["canary"].setToolTip("EFI 解锁事务写入的标记：intact 表示本次开机解锁状态未被清除或改写")
        kv["rebar"].setText("已开启" if d.get("rebar_ok") else "未开启（不影响开核）")
        kv["rebar"].setToolTip(d.get("rebar_line") or "ReBAR 需主板芯片组与显卡同时支持，与开核无关")
        rtd3 = d.get("rtd3") or ""
        if "suppressed" in rtd3 or "= 0" in rtd3:
            kv["rtd3"].setText("已关闭（防掉锁）")
        else:
            kv["rtd3"].setText((rtd3 or "未知")[:24])
        kv["rtd3"].setToolTip(rtd3)
        self.lbl_verify.setText(self._verify_html(d))

    def _apply_result(self, d):
        self.d = d
        try:
            self.deploy_info = detect_deployment()
        except Exception:
            self.deploy_info = {"mode": "none"}
        try:
            self.boot_diag = deploy_diagnostics(self.deploy_info)
        except Exception:
            self.boot_diag = {}
        kind, title, detail, ckey = classify(d)
        hint = ""
        if kind == "done" and self.deploy_info.get("mode") == "none":
            detail += ("\n未检测到本机开机自动部署（当前解锁可能来自一次性启动或手工部署）；"
                       "可点“重新部署（修复启动项）”写入每次开机自动开核。")
        elif kind != "done":
            try:
                hint = boot_diag_hint(self.boot_diag, unlocked=bool(d.get("unlocked")))
            except Exception:
                hint = ""
            detail += hint
        self._diag_compact = bool(hint)  # 有诊断提示时收紧排版，保证 1080p 仍无滚动条
        self.kind = kind
        if "perf" not in d:
            d["perf"] = perf_position(d)
        self._apply_perf(d, kind)
        bg, bd, fg = CONCL_COLORS.get(ckey, CONCL_COLORS["idle"])
        self.ccard.setStyleSheet(f"QFrame#card {{ background:{bg}; border:1px solid {bd}; border-radius:12px; }}")
        self.concl_title.setText(title)
        self.concl_title.setStyleSheet(f"color:{fg};")
        self.concl_body.setText(detail)
        self.concl_body.setStyleSheet("color:#cbd5e1;")
        self._pill(kind)
        # cards
        _, v_tpc, s_tpc, _ = self.card_tpc
        _, v_sm, s_sm, _ = self.card_sm
        _, v_plm, s_plm, _ = self.card_plm
        _, v_ver, s_ver, _ = self.card_ver
        v_tpc.setText(f"{d.get('active_tpc', '--')} / {d.get('full_tpc', '--')}")
        s_tpc.setText(f"满 die {d.get('full_tpc', '--')} 个 TPC · 每 TPC = 2 SM")
        cps = int((FAMILIES.get(d.get("family") or "") or {}).get("cuda_per_sm", 0)) or 0
        arch_cn = (FAMILIES.get(d.get("family") or "") or {}).get("arch_cn", "")
        v_sm.setText(f"{d.get('active_sm', '--')} / {d.get('full_sm', '--')}")
        if d.get("full_sm") and cps:
            v_sm.setText(f"{d.get('active_sm', '--')} / {d.get('full_sm', '--')} SM · {int(d.get('active_sm', 0)) * cps} CUDA")
        s_sm.setText(f"{arch_cn} 每 SM = {cps} CUDA" if cps else "每 SM CUDA 数未知")
        tot = d.get("plm_total") or 0
        if tot:
            opened = d.get("plm_open") or 0
            unread = d.get("plm_unread") or 0
            closed = d.get("plm_closed") or 0
            if closed == 0:
                v_plm.setText(f"{opened + unread} / {tot} 正常")
                v_plm.setStyleSheet("color:#4ade80;")
                s_plm.setText(f"{opened} 个读回 OPEN" + (f" + {unread} 个不可解码（≠关闭）" if unread else ""))
            else:
                v_plm.setText(f"{opened} / {tot} OPEN")
                v_plm.setStyleSheet("color:#fbbf24;")
                s_plm.setText(f"{closed} 个关闭" + (f" · {unread} 个不可解码" if unread else ""))
        else:
            v_plm.setText("--")
            v_plm.setStyleSheet("color:#f1f5f9;")
            s_plm.setText("该系列 ssdiag 不输出 PLM 门明细"
                          if (FAMILIES.get(d.get("family") or "") or {}) and
                          not (FAMILIES.get(d.get("family") or "") or {}).get("tpc_unlock")
                          else "未读到 PLM 门数据")
        v_ver.setText(d.get("verdict_state") or "--")
        v_ver.setStyleSheet("color:#4ade80;" if d.get("unlocked") else "color:#fbbf24;")
        s_ver.setText("SS / Quadro 覆盖已生效" if d.get("unlocked") else "SS / Quadro 覆盖未生效（未解锁）")
        v_tpc.setStyleSheet("color:#4ade80;" if d.get("full_tpc") and d.get("active_tpc") == d.get("full_tpc") else "color:#fbbf24;")
        # matrix
        self._render_matrix(d)
        # details
        self._fill_details(d)
        live = (d.get("live") or "").strip()
        if live:
            self.lbl_live.setText(live)
            self.lbl_live.show()
        else:
            self.lbl_live.hide()
        # buttons & state
        self.btn_unlock.setEnabled(kind in ("can", "done") and not self.busy)
        self.btn_unlock.setText("重新部署（修复启动项）" if kind == "done" else "开始开核 →")
        self.btn_unlock.setToolTip("已满血：可重新生成载荷并修复启动项" if kind == "done" else "")
        self.lbl_state.setText(self._state_text())
        has = self._has_deploy()
        self.btn_revert.setEnabled(has and not self.busy)
        self.btn_revert.setToolTip("删除 NVUEFI 启动项、恢复注册表并清理解锁器文件" if has else "未检测到开核部署，无需还原")
        self.logline(f"检查完成：{d.get('active_tpc')}/{d.get('full_tpc')} TPC · {d.get('active_sm')}/{d.get('full_sm')} SM · VERDICT={d.get('verdict_state') or '?'} · 结论：{title}")
        p = d.get("perf") or {}
        if p.get("ok"):
            self.logline(f"性能定位：约等于 {p['equiv']} · {p['pct']}% 状态（{p['sm']}/{p['sm_full']} SM · {p['cuda']} CUDA · 满血度 {p['filled']}%）")
        try:
            for ln in boot_diag_log_lines(self.boot_diag, unlocked=bool(d.get("unlocked"))):
                self.logline(ln)
        except Exception:
            pass
        QTimer.singleShot(0, self._fit_window_height)

    # ---------- unlock
    def ask_unlock(self):
        if self.busy or self.kind not in ("can", "done"):
            return
        d = self.d or {}
        redeploy = (self.kind == "done")
        box = QMessageBox(self)
        box.setWindowTitle("重新部署" if redeploy else "确认开核")
        box.setIcon(QMessageBox.Question)
        box.setText("重新部署开核启动项？" if redeploy else "是否开始开核？")
        fam = FAMILIES.get(d.get("family") or "") or {}
        turing = bool(fam.get("tpc_unlock"))
        reclaim = ((d.get("off") or 0) + (d.get("gpc_off") or 0)) if turing else 0
        if redeploy:
            info = ("将重新生成全家族解锁载荷（GTX 16 / RTX 20 / 30 / 40 通用）、刷新 NVUEFI 分区文件，并修复/置顶 NVUEFI-Unlocker 固件启动项。\n"
                    "不改变当前已解锁的运行状态；需要重启后新部署才生效。\n\n确认重新部署吗？")
        else:
            extra = ""
            if turing and reclaim > 0:
                pos_all = list(d.get("off_pos") or []) + list(d.get("gpc_off_pos") or [])
                extra = f"\n将回收：{'、'.join(pos_all)}（{d.get('active_tpc')} → {d.get('full_tpc')} TPC / {d.get('active_sm')} → {d.get('full_sm')} SM）"
            if turing:
                regline = "② 修改显卡注册表（GSP 模式、关闭 RTD3、关闭快速启动）\n"
            else:
                regline = "② 修改显卡注册表（关闭 RTD3、关闭快速启动；不强制 GSP）\n"
                cuts = (d.get("off") or 0) + (d.get("gpc_off") or 0) + (d.get("rec") or 0)
                if cuts > 0:
                    extra += (f"\n说明：{fam.get('series')} 系默认固件路线只解锁 SS / Quadro 特性，"
                              f"不回收 TPC 核心（矩阵中 {cuts} 处关闭/重构位保持原样）")
            info = ("将执行以下更改：\n"
                    "① 压缩一个空闲磁盘分区 512 MB，新建 FAT32 分区 NVUEFI，写入全家族解锁器\n"
                    + regline +
                    "③ 添加固件启动项 NVUEFI-Unlocker 并置顶（以后每次开机 5 秒倒计时自动解锁）\n"
                    + extra +
                    "\n\n开核需要重启一次；属于非官方硬件寄存器修改，风险自负。\n确认开始吗？")
        box.setInformativeText(info)
        btn_yes = box.addButton("是，重新部署" if redeploy else "是，开始开核", QMessageBox.AcceptRole)
        btn_no = box.addButton("否，取消", QMessageBox.RejectRole)
        box.setDefaultButton(btn_no)
        box.exec()
        if box.clickedButton() is not btn_yes:
            self.logline("已取消重新部署。" if redeploy else "已取消开核。")
            return
        if not is_admin():
            QMessageBox.critical(self, "权限不足", "请右键本程序 → 以管理员身份运行。")
            return
        sb_on = (d.get("secure_boot") or "").strip().upper() in ("ON", "TRUE", "1", "ENABLED")
        if sb_on:
            wbox = QMessageBox(self)
            wbox.setWindowTitle("安全启动已开启")
            wbox.setIcon(QMessageBox.Warning)
            wbox.setText("检测到安全启动（Secure Boot）已开启")
            wbox.setInformativeText(
                "解锁器是未签名 EFI 程序：安全启动开启时，固件会拒绝加载它，重启后不会自动解锁。\n\n"
                "建议先重启进入 BIOS/UEFI 设置关闭 Secure Boot（常见路径：Security → Secure Boot → Disabled，"
                "部分机型在 Boot 页），保存后再运行本工具。\n\n"
                "如果现在继续部署，文件与启动项仍会写入，但必须关闭 Secure Boot 后重启才会生效。")
            btn_go = wbox.addButton("仍要部署（稍后自行关闭 Secure Boot）", QMessageBox.DestructiveRole)
            btn_cancel = wbox.addButton("取消，先去关闭安全启动", QMessageBox.RejectRole)
            wbox.setDefaultButton(btn_cancel)
            wbox.exec()
            if wbox.clickedButton() is not btn_go:
                self.logline("已取消：安全启动处于开启状态，请先在 BIOS 关闭 Secure Boot 再开核。")
                return
            self.logline("⚠ 安全启动仍开启：继续部署，但必须关闭 Secure Boot 后重启才会生效。")
        self._set_busy(True, "========== 重新部署 ==========" if redeploy else "========== 开始开核 ==========", kind="deploy")
        self._pill("idle", "● 正在重新部署…" if redeploy else "● 正在开核…")
        self.concl_title.setText("正在重新部署，请勿关闭程序或断电…" if redeploy else "正在开核，请勿关闭程序或断电…")
        self.concl_title.setStyleSheet("color:#93c5fd;")
        self.concl_body.setText("步骤：准备分区 → 生成载荷 → 写入分区 → 驱动注册表 → 固件启动项。整个过程约 2~5 分钟。")
        self.concl_body.setStyleSheet("color:#94a3b8;")
        self.ccard.setStyleSheet("QFrame#card { background:#13213a; border:1px solid #3b82f6; border-radius:12px; }")
        # Turing：始终写入 tpc_unlock = all-off（满血重部署也保留；无 OFF 核心时是空操作）；
        # 存在整组关闭的 GPC 行时同时写 gpc_unlock = all-off 两段式配对。
        # RTX 30 / 40：默认固件路线只解锁 SS / Quadro，不写 tpc_unlock / gpc_unlock。
        fam_tok = d.get("family") or ""
        tpc = bool(fam.get("tpc_unlock"))
        gpc = bool(tpc and fam.get("gpc_unlock") and (d.get("gpc_off") or 0) > 0)
        self.worker = DeployWorker(d.get("dev") or "", tpc_unlock=tpc, gpc_unlock=gpc,
                                   family=fam_tok, families=d.get("families") or None, auto_run=5)
        self.worker.sig_log.connect(self.logline)
        self.worker.sig_done.connect(self.on_deploy_done)
        self.worker.sig_err.connect(self.on_deploy_err)
        self.worker.start()

    def on_deploy_done(self, st):
        self._set_busy(False)
        self.kind = "deployed"
        self.boot_diag = {}
        self.btn_unlock.setEnabled(False)
        self._pill("can", "● 部署完成，等待重启")
        self.concl_title.setText("✔ 开核已部署完成 —— 请重启电脑")
        self.concl_title.setStyleSheet("color:#86efac;")
        fam = FAMILIES.get((self.d or {}).get("family") or "") or {}
        if fam:
            expect = (f"解锁后的核心状态应以重新检查结果为准（{fam.get('series')} 系默认固件路线只解锁 SS / Quadro 特性，核心数保持不变）。"
                      if not fam.get("tpc_unlock") else
                      "进入 Windows 后再次打开本程序，即可看到每个核心的启用状态。")
        else:
            expect = "进入 Windows 后再次打开本程序，即可看到每个核心的启用状态。"
        if ((self.d or {}).get("secure_boot") or "").strip().upper() in ("ON", "TRUE", "1", "ENABLED"):
            expect = ("⚠ 检测到安全启动（Secure Boot）仍处于开启状态：请先重启进入 BIOS 关闭 Secure Boot 后再重启，"
                      "否则固件会拒绝加载解锁器，无法自动解锁。\n" + expect)
        self.concl_body.setText(
            "所有文件与启动项已写入。现在需要【重启】（不要用关机再开机，也别按睡眠）。\n"
            "重启时屏幕会短暂显示解锁器的版本画面并倒计时 5 秒（按任意键可中止），随后自动进入 Windows。\n"
            + expect +
            "\n重启后如仍显示未开核，请再点一次“重新检查”：程序会读取 NVUEFI 分区里的 loader.log 与固件启动顺序，"
            "判断是启动项没生效、解锁器没处理本卡，还是进系统后被清除。")
        self.concl_body.setStyleSheet("color:#cbd5e1;")
        self.ccard.setStyleSheet("QFrame#card { background:#0f2b1c; border:1px solid #22c55e; border-radius:12px; }")
        self._refresh_static()
        box = QMessageBox(self)
        box.setWindowTitle("部署完成")
        box.setIcon(QMessageBox.Information)
        box.setText("开核部署完成，需要重启电脑才能生效。")
        sb_note = ("\n\n⚠ 注意：检测到安全启动仍开启——请先重启进入 BIOS 关闭 Secure Boot，再让解锁器运行，"
                   "否则固件会拒绝加载未签名的解锁器。"
                   if ((self.d or {}).get("secure_boot") or "").strip().upper() in ("ON", "TRUE", "1", "ENABLED") else "")
        box.setInformativeText("现在立即重启吗？\n\n重启时请勿按键（让 5 秒倒计时自动开始）；如果卡在版本画面，长按电源键关机，再开机按 F8 选择 Windows Boot Manager 即可正常进入，并可用本软件的“还原”功能回退。" + sb_note)
        btn_now = box.addButton("立即重启", QMessageBox.AcceptRole)
        btn_later = box.addButton("稍后手动重启", QMessageBox.RejectRole)
        box.setDefaultButton(btn_later)
        box.exec()
        if box.clickedButton() is btn_now:
            self._reboot()

    def on_deploy_err(self, msg):
        self._set_busy(False)
        self.kind = "err"
        self._pill("err", "● 开核失败")
        self.concl_title.setText("开核失败")
        self.concl_title.setStyleSheet("color:#fca5a5;")
        self.concl_body.setText(msg.split("\n")[0] if msg else "未知错误")
        self.concl_body.setStyleSheet("color:#fecaca;")
        self.ccard.setStyleSheet("QFrame#card { background:#2a1515; border:1px solid #ef4444; border-radius:12px; }")
        self.logline("✖ 开核失败：" + msg)
        QMessageBox.critical(self, "开核失败", msg[:2000])
        self._refresh_static()
        QTimer.singleShot(0, self._fit_window_height)

    def _reboot(self):
        try:
            subprocess.Popen(["shutdown.exe", "/r", "/t", "5", "/c", "NV开核工具：5 秒后重启以完成开核部署"])
            self.logline("已发出重启指令，系统将在 5 秒后重启（可用 shutdown /a 取消）。")
            QMessageBox.information(self, "即将重启", "系统将在 5 秒后重启。\n重启时看到解锁器倒计时画面属正常现象，请不要按键，让它自动运行。")
        except Exception as e:
            QMessageBox.warning(self, "重启失败", f"请手动重启电脑。\n{ e }")

    # ---------- revert
    # ---------- revert
    def ask_revert(self):
        if self.busy:
            return
        try:
            self.deploy_info = detect_deployment()
        except Exception:
            self.deploy_info = {"mode": "none"}
        di = self.deploy_info or {}
        mode = di.get("mode", "none")
        if mode == "none":
            QMessageBox.information(self, "无需还原", "未检测到开核部署（没有 NVUEFI 启动项、分区或部署记录），当前无需还原。")
            return
        st = di.get("state") or load_state() or {}
        box = QMessageBox(self)
        box.setWindowTitle("还原 / 回退")
        box.setIcon(QMessageBox.Warning)
        box.setText("确定要还原到出厂状态吗？")
        stk = st.get("stick") or {}
        can_rm_part = (stk.get("disk") is not None and stk.get("partition") is not None)
        if mode == "tool":
            info = "将删除 NVUEFI-Unlocker 固件启动项、恢复显卡驱动注册表、清空解锁器文件。\n还原后需重启才生效。"
            if can_rm_part:
                info += f"\n\n是否同时删除 NVUEFI 分区（磁盘{stk.get('disk')} 分区{stk.get('partition')}）并把空间还给原分区？"
        elif mode == "manual":
            info = ("检测到手工或其它方式部署的 NVUEFI-Unlocker 启动项：将删除该启动项并把 Windows Boot Manager 置顶、"
                    "清空 NVUEFI 分区里的解锁器文件，并尝试恢复显卡注册表（原值未知时按常见签名值清理）。\n"
                    "将保留 NVUEFI 分区（如需删除可之后用磁盘管理处理）。\n还原后需重启才生效。")
        else:
            info = (f"仅在 {di.get('letter')} 找到 NVUEFI 分区，未找到固件启动项：将清空该分区内的解锁器文件，"
                    "并尝试清理显卡注册表里的开核值。\n还原后重启生效。")
        box.setInformativeText(info)
        btn_rm = None
        if mode == "tool" and can_rm_part:
            btn_rm = box.addButton("还原并删除分区", QMessageBox.DestructiveRole)
        btn_keep = box.addButton("还原（保留分区）" if mode == "tool" else "确定还原", QMessageBox.AcceptRole)
        btn_cancel = box.addButton("取消", QMessageBox.RejectRole)
        box.setDefaultButton(btn_cancel)
        box.exec()
        clicked = box.clickedButton()
        if clicked is btn_cancel or clicked is None:
            return
        if not is_admin():
            QMessageBox.critical(self, "权限不足", "请右键本程序 → 以管理员身份运行。")
            return
        remove_part = (btn_rm is not None and clicked is btn_rm)
        self._set_busy(True, "========== 开始还原 ==========", kind="revert")
        self._pill("idle", "● 正在还原…")
        self.concl_title.setText("正在还原，请稍候…")
        self.concl_title.setStyleSheet("color:#93c5fd;")
        self.concl_body.setText("移除固件启动项 → 恢复注册表 → 清理解锁器文件" + (" → 删除 NVUEFI 分区" if remove_part else ""))
        self.concl_body.setStyleSheet("color:#94a3b8;")
        self.ccard.setStyleSheet("QFrame#card { background:#13213a; border:1px solid #3b82f6; border-radius:12px; }")
        self.worker = RevertWorker(remove_partition=remove_part)
        self.worker.sig_log.connect(self.logline)
        self.worker.sig_done.connect(self.on_revert_done)
        self.worker.sig_err.connect(self.on_revert_err)
        self.worker.start()

    def on_revert_done(self, res):
        self._set_busy(False)
        self.kind = "reverted"
        self.btn_unlock.setEnabled(False)
        self._refresh_static()
        self._pill("no", "● 已还原，等待重启")
        self.concl_title.setText("✔ 还原完成 —— 请重启电脑")
        self.concl_title.setStyleSheet("color:#fca5a5;")
        self.concl_body.setText("启动项、注册表" + (("、" + "、".join(res.get("summary") or [])) if res.get("summary") else "") +
                                " 已恢复原状。请重启电脑，驱动将回到出厂模式（未解锁）。\n重启后可点“重新检查”确认 VERDICT = NOT_UNLOCKED。")
        self.concl_body.setStyleSheet("color:#cbd5e1;")
        self.ccard.setStyleSheet("QFrame#card { background:#2a1515; border:1px solid #ef4444; border-radius:12px; }")
        box = QMessageBox(self)
        box.setWindowTitle("还原完成")
        box.setIcon(QMessageBox.Information)
        box.setText("还原已完成，请重启电脑使驱动设置生效。")
        btn_now = box.addButton("立即重启", QMessageBox.AcceptRole)
        btn_later = box.addButton("稍后手动重启", QMessageBox.RejectRole)
        box.setDefaultButton(btn_later)
        box.exec()
        if box.clickedButton() is btn_now:
            self._reboot()

    def on_revert_err(self, msg):
        self._set_busy(False)
        self._pill("err", "● 还原失败")
        self.concl_title.setText("还原失败")
        self.concl_title.setStyleSheet("color:#fca5a5;")
        self.concl_body.setText(msg)
        self.concl_body.setStyleSheet("color:#fecaca;")
        self.concl_title.setText("还原失败")
        self.ccard.setStyleSheet("QFrame#card { background:#2a1515; border:1px solid #ef4444; border-radius:12px; }")
        self.logline("✖ 还原失败：" + msg)
        QMessageBox.critical(self, "还原失败", msg[:1500])
        QTimer.singleShot(0, self._fit_window_height)


def main():
    # Per-monitor DPI awareness for crisp text on scaled displays
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    app = QApplication(sys.argv)
    try:
        _ic = load_icon()
        if not _ic.isNull():
            app.setWindowIcon(_ic)
    except Exception:
        pass
    app.setStyleSheet(STYLE)
    w = MainWindow()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
