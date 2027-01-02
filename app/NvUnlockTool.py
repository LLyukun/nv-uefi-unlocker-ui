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
import zipfile
import hashlib
import tempfile
import webbrowser
import urllib.request
import urllib.error
import urllib.parse
from pathlib import Path
from datetime import datetime

from PySide6.QtCore import Qt, QThread, Signal, QTimer, QSize, QObject
from PySide6.QtGui import QFont, QIcon, QTextCursor, QPixmap
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QLabel, QPushButton, QPlainTextEdit, QMessageBox, QFrame, QSizePolicy,
    QScrollArea, QDialog, QDialogButtonBox, QProgressBar, QFileDialog,
)

APP_NAME = "NV 开核工具"
APP_VER = "1.4.1"
APP_AUTHOR = "LLyukun"
AUTHOR_GITHUB_URL = f"https://github.com/{APP_AUTHOR}"
AUTHOR_GITEE_URL = f"https://gitee.com/{APP_AUTHOR}"
AUTHOR_DOUYIN_ID = "LLyukun"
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


def _sys_tool(name: str) -> str:
    """定位 Windows 自带系统工具：优先 %SystemRoot% 下的绝对路径，不依赖 PATH。"""
    root = os.environ.get("SystemRoot") or os.environ.get("windir") or r"C:\Windows"
    for sub in ("System32", "Sysnative"):
        try:
            p = Path(root) / sub / name
            if p.is_file():
                return str(p)
        except OSError:
            pass
    return name


_PS_EXE_CACHE = ""


def find_powershell() -> str:
    """定位 Windows PowerShell：优先系统目录的绝对路径（不依赖 PATH），最后才回退 PATH 查找。

    个别精简/被安全软件改过的系统 PATH 里没有 powershell.exe，裸名启动子进程会直接
    FileNotFoundError [WinError 2]；这里按绝对路径找可避免，并供调用方给出可读提示。"""
    global _PS_EXE_CACHE
    if _PS_EXE_CACHE:
        if os.path.isabs(_PS_EXE_CACHE) and Path(_PS_EXE_CACHE).is_file():
            return _PS_EXE_CACHE
    root = os.environ.get("SystemRoot") or os.environ.get("windir") or r"C:\Windows"
    cands = [
        Path(root) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe",
        Path(root) / "Sysnative" / "WindowsPowerShell" / "v1.0" / "powershell.exe",
        Path(root) / "System32" / "powershell.exe",
    ]
    for c in cands:
        try:
            if c.is_file():
                _PS_EXE_CACHE = str(c)
                return _PS_EXE_CACHE
        except OSError:
            pass
    for nm in ("powershell.exe", "powershell", "pwsh.exe", "pwsh"):
        w = shutil.which(nm)
        if w:
            _PS_EXE_CACHE = w
            return w
    return "powershell.exe"


def _ps_missing_message(exe: str, err) -> str:
    return ("无法启动 PowerShell（" + str(exe) + "）：系统找不到该程序。\n"
            "本工具需要 Windows 自带的 Windows PowerShell（5.1）来创建分区、生成载荷与写入启动项。\n"
            "常见原因：安全软件把 powershell.exe 拦截/隔离了，或系统被精简/改动过。\n"
            "处理：检查 %SystemRoot%\\System32\\WindowsPowerShell\\v1.0\\powershell.exe 是否存在；"
            "若被安全软件隔离请恢复并加入白名单后重试；也可重启电脑后再试。\n"
            "（原始错误：" + str(err) + "）")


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
    ps_exe = find_powershell()
    args = [ps_exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(p)]
    if extra_args:
        args += [str(a) for a in extra_args]
    try:
        return run_hidden(args, cwd=cwd, timeout=timeout, enc="utf-8")
    except FileNotFoundError as e:
        if cwd and not Path(cwd).is_dir():
            raise RuntimeError(f"工作目录不存在：{cwd}（{e}）")
        raise RuntimeError(_ps_missing_message(ps_exe, e))


def run_ps_file(path, extra_args=None, cwd=None, timeout=300):
    ps_exe = find_powershell()
    args = [ps_exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(path)]
    if extra_args:
        args += [str(a) for a in extra_args]
    try:
        return run_hidden(args, cwd=cwd, timeout=timeout, enc="utf-8")
    except FileNotFoundError as e:
        raise RuntimeError(_ps_missing_message(ps_exe, e))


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
    ps_exe = find_powershell()
    args = [ps_exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(path)]
    if extra_args:
        args += [str(a) for a in extra_args]
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 0
    try:
        p = subprocess.Popen(args, cwd=str(cwd) if cwd else None, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, creationflags=CREATE_NO_WINDOW, startupinfo=si)
    except FileNotFoundError as e:
        if cwd and not Path(cwd).is_dir():
            raise RuntimeError(f"工作目录不存在：{cwd}（{e}）")
        raise RuntimeError(_ps_missing_message(ps_exe, e))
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


def _to_int(v, default=0):
    try:
        return int(float(str(v).strip()))
    except Exception:
        return default


def parse_kv(text):
    kv = {}
    for line in text.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            k = k.strip().upper()
            if re.fullmatch(r"[A-Z_]+", k):
                kv[k] = v.strip()
    return kv



_PARTITION_HINTS = [
    (("bitlocker", "fullyencrypted", "manage-bde", "设备加密"),
     "检测到该磁盘启用了 BitLocker / 设备加密：先暂停保护或解密后再试——\n"
     "  · 管理员命令行执行  manage-bde -protectors -disable C:  （暂停保护，下次重启会自动恢复保护）；\n"
     "  · 或在“设置 → 隐私和安全性 → 设备加密”里暂时关闭。"),
    (("mbr-primary=4",),
     "该磁盘是 MBR 分区表且已有 4 个主分区，无法再新建第 5 个主分区：\n"
     "  · 在“磁盘管理”删除/合并一个主分区，或把这块数据盘转为 GPT 后再试\n"
     "    （diskpart → select disk N → convert gpt；会清空该盘数据，请先备份）；\n"
     "  · 临时盘也可以建在另一块有空闲空间的磁盘上（程序会自动尝试所有 NTFS 固定分区）。"),
    (("no free drive letter",),
     "所有可用盘符都被占用了，没有空盘符分给新分区：\n"
     "  在“磁盘管理”里右键一个用不到的卷（光驱 / 虚拟盘 / 映射盘）→“更改驱动器号和路径”→ 删除盘符，再重试。"),
    (("disk=readonly", "write-protected", "写保护", "read-only", "media is write protected"),
     "磁盘处于只读 / 写保护状态：\n"
     "  在“磁盘管理”确认磁盘图标没有“只读”；管理员命令行执行 diskpart → select disk N → attributes disk clear readonly；\n"
     "  若磁盘是 BitLocker 锁定卷，请先解锁；并检查 BIOS 是否有磁盘写保护设置。"),
    (("virtual disk service", "defragsvc", "virtual disk"),
     "Windows 的虚拟磁盘服务（VDS）异常：\n"
     "  管理员命令行执行 net start vds 与 net start defragsvc；仍报错请重启一次 Windows 后重试。"),
    (("access is denied", "access denied", "拒绝访问", "0x80070005", "requires elevation", "需要提升"),
     "权限不足或被安全软件拦截了分区操作：\n"
     "  · 请右键 NvUnlockTool.exe →“以管理员身份运行”；\n"
     "  · 临时退出腾讯电脑管家 / 360 / 火绒 / ACE 等安全软件（含右下角托盘）后重试。"),
    (("dynamic", "动态卷", "动态磁盘", "storage spaces", "存储池", "raid", "rst", "不是基本卷", "not basic"),
     "该卷是动态磁盘 / 存储池 / Intel RST（RAID）卷，不支持直接压缩新建分区：\n"
     "  · 请换一块普通“基本磁盘”上的 NTFS 分区（程序会自动尝试其它盘）；\n"
     "  · 或按下面的“手动兜底”在磁盘管理里手动压缩并新建 FAT32 分区（卷标 NVUEFI），程序会自动复用。"),
    (("0x80070057", "参数错误", "parameter is incorrect", "incorrect function", "offset", "alignment", "对齐", "backup header"),
     "分区调整被系统拒绝（常见于分区尾部有恢复分区 / 页面文件 / 对齐问题）：\n"
     "  · 先重启一次 Windows 再试（释放被占用的卷句柄）；\n"
     "  · 仍不行请按下面的“手动兜底”在“磁盘管理”里手动压缩并新建分区。"),
    (("shrinkable", "shrink", "not enough", "insufficient", "space", "空间", "0x80070070", "0x8007000e",
      "minimum", "无法将卷压缩", "压缩", "size is too small"),
     "没有足够的可压缩空间（磁盘太满，或尾部有不可移动的系统文件）：\n"
     "  · 清空回收站、删除 %TEMP% 与 Windows 更新缓存（设置 → 系统 → 存储 → 临时文件）；\n"
     "  · 管理员命令行执行 powercfg /h off 关闭休眠以释放 hiberfil.sys（需要重启后空间才释放，会同时关闭休眠）；\n"
     "  · 关闭系统保护 / 卷影副本，或限制其空间：vssadmin resize shadowstorage /for=C: /on=C: /maxsize=2GB；\n"
     "  · 虚拟内存页面文件很大的话，在“系统属性 → 高级 → 性能 → 高级 → 虚拟内存”里把它移到别的盘（需重启）；\n"
     "  · 在“此电脑”右键 C: → 属性 → 工具 → 优化（碎片整理），或先做一次 Windows 磁盘优化；\n"
     "  · 也在“磁盘管理”对 C: 右键“压缩卷”看“可用压缩空间大小”：若明显小于 512 MB，说明尾部被不可移动文件占用，"
     "可先关闭休眠/系统保护并重启后再压缩；\n"
     "  · 如其它盘有空闲空间，程序会自动改用其它盘；请确保至少一个 NTFS 分区有 ≥ 512 MB 空闲。"),
]


def partition_failure_advice(detail="", res=""):
    """按创建 NVUEFI 分区失败时的 DETAIL（命令行/diskpart 输出）给出针对性中文处理建议。"""
    t = (str(detail or "") + " " + str(res or "")).lower()
    hits = []
    for keys, advice in _PARTITION_HINTS:
        if any(k.lower() in t for k in keys):
            hits.append(advice)
            break
    if not hits:
        hits.append(
            "未能从输出中识别出明确原因（多为没找到可压缩的 NTFS 固定分区，或磁盘/分区表较特殊）：\n"
            "  · 确认系统盘（通常是 C:）所在磁盘为“基本磁盘”、文件系统 NTFS、剩余空间 ≥ 1 GB；\n"
            "  · 清理空间 / 关闭休眠（powercfg /h off）后重启再试；\n"
            "  · 或按下面的“手动兜底”手动建一个 FAT32 分区（卷标 NVUEFI）。")
    return "\n".join(hits)


def partition_failure_message(res="", detail=""):
    """创建 NVUEFI 分区失败时的完整错误文案（用于部署日志与弹窗）。"""
    d = str(detail or "").strip()
    if len(d) > 1200:
        d = d[:1200] + " …"
    r = str(res or "").strip() or "未知错误"
    parts = [
        f"创建 NVUEFI 临时启动分区失败（{r}）。",
        "NVUEFI 是程序在硬盘尾部压缩出的 512 MB FAT32 小分区（最小可降到 192 MB），只存约 70 MB 解锁载荷，"
        "不会格式化、也不会动你的数据。",
        "原因与处理：\n" + partition_failure_advice(d, r),
        "检查详情（DETAIL）：" + (d or "（未返回详细信息）"),
        "手动兜底：Win+X → 磁盘管理 → 对任意剩余空间 ≥ 1 GB 的 NTFS 分区右键“压缩卷”，输入 512 → "
        "对出现的“未分配”空间右键“新建简单卷”→ 文件系统选 FAT32、卷标填 NVUEFI、分配任意盘符 → "
        "完成后回到本程序点“重新部署（修复启动项）”，程序会自动复用该分区，无需重装。",
        "处理后请点“重新检查”再试；若仍失败，请把本段错误（含 DETAIL）复制给作者。",
    ]
    return "\n".join(parts)


def usbroot_failure_advice(tail=""):
    """生成解锁载荷（usbroot）失败时的补充排查建议。"""
    t = str(tail or "").lower()
    tips = []
    if any(k in t for k in ("download", "fetch", "webexception", "ssl", "proxy", "timed out", "timeout",
                            "无法连接", "远程", "404", "403", "502")):
        tips.append("· 网络下载失败：请确认能访问 NVIDIA 下载站；离线输入 inputs\\ 应随包附带，缺失时可手动放入 nv-uefi-unlocker\\inputs\\ 后重试。")
    if any(k in t for k in ("access is denied", "拒绝访问", "denied", "unauthorized", "blocked")):
        tips.append("· 权限/拦截：请以管理员身份运行，并临时退出腾讯电脑管家、360、火绒等安全软件后重试。")
    if any(k in t for k in ("driverstore", "nv_dispi", "gsp", "firmware", "no nvidia", "驱动")):
        tips.append("· 驱动/固件：请确认已安装与本卡匹配的 NVIDIA 官方驱动（可在官网更新到较新版本），重启后再试。")
    if any(k in t for k in ("no space", "空间不足", "disk full", "enospc")):
        tips.append("· 磁盘空间不足：请清理系统盘 %TEMP% 后重试。")
    if any(k in t for k in ("executionpolicy", "无法加载文件", "not digitally signed", "未对文件")):
        tips.append("· 脚本被策略拦截：请检查杀毒/组策略是否禁止运行脚本。")
    if not tips:
        tips.append("· 可重启电脑后再试；若仍失败，请把上方最后几行输出复制给作者。")
    return "\n".join(tips)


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
            "  ③ 添加固件启动项 NVUEFI-Unlocker（一次性触发）并注册开机自检任务：每次开机先运行解锁器（5 秒倒计时，按任意键可跳过）再自动进入 Windows；某次失败只影响一次启动，不会反复重启。\n"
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
        bm = st.get("boot_mode") or ""
        reason = st.get("boot_mode_reason") or ""
        return {"mode": "tool", "deployed_at": st.get("deployed_at", ""), "guid": st.get("fw_entry_guid", ""),
                "letter": (st.get("stick") or {}).get("letter", ""), "state": st,
                "legacy_boot": bm != "oneshot",
                "boot_mode": bm, "boot_mode_reason": reason,
                # 兼容模式：本机固件不执行一次性 BootNext，改用置顶触发（boot_mode=legacy-head）
                "compat_boot": bm == "legacy-head"}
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


def fw_boot_order(want_guid=""):
    """读取 UEFI 固件启动顺序（{fwbootmgr} displayorder）与一次性 BootNext（bootsequence）。

    want_guid：部署记录里的固件启动项 GUID。固件 / Windows 可能改写描述，也可能把启动项
    移出 BootOrder（部分固件在链载失败后甚至删除该项、或被 BIOS 重置）；按 GUID 定位才可靠。
    返回里除 our_pos（在启动顺序中的位置，-1=不在）外，还给出：
      our_exists   固件里是否还登记着这个启动项（即使已不在启动顺序中）
      our_desc / desc_changed   实际描述、是否已被改写（靠 GUID 认出来的）
    """
    out = {"ok": False, "order": [], "our_pos": -1, "first": "", "our_guid": "", "error": "",
           "bootsequence": "", "our_exists": False, "our_desc": "", "desc_changed": False,
           "expected_guid": "", "entries": [], "raw": ""}
    try:
        rc, txt = bcd(["/enum", "{fwbootmgr}"])
    except Exception as e:
        out["error"] = str(e)
        return out
    raw_txt = (txt or "").strip()
    out["raw"] = raw_txt[:4000]
    compact = re.sub(r"\s+", " ", raw_txt)
    if rc != 0:
        out["error"] = compact[:200] or f"exit {rc}"
        return out
    parsed = parse_fwbootmgr(raw_txt)
    order = parsed["order"]
    out["bootsequence"] = parsed["bootsequence"]
    if not order:
        out["error"] = ("未解析到 displayorder" +
                        (f"（bcdedit 原始输出：{compact[:300]}）" if compact else "（bcdedit 无输出）"))
        return out
    descs = {}
    try:
        for g, desc, _blk in fw_entries():
            key = str(g or "").lower()
            if not key:
                continue
            clean = re.sub(r"[\x00-\x1f^]+", "", desc or "").strip()
            if key not in descs or (not descs[key] and clean):
                descs[key] = clean
    except Exception:
        pass
    wg = str(want_guid or "").strip().lower()
    out["ok"] = True
    out["expected_guid"] = wg
    out["order"] = [{"guid": g, "desc": descs.get(g, "")} for g in order]
    out["first"] = out["order"][0]["desc"] if out["order"] else ""
    out["entries"] = [{"guid": g, "desc": d} for g, d in descs.items()]

    def _is_ours(d):
        low = (d or "").lower()
        return ("nvuefi" in low) or ("unlocker" in low)

    # 1) 先按部署记录里的 GUID 在启动顺序里找（描述被固件改写也能认出）
    if wg and wg in order:
        idx = order.index(wg)
        out["our_pos"] = idx
        out["our_guid"] = wg
        out["our_exists"] = True
        out["our_desc"] = descs.get(wg, "")
        out["desc_changed"] = bool(out["our_desc"]) and not _is_ours(out["our_desc"])
    else:
        # 2) 再按描述匹配（兼容手工部署 / 旧记录无 GUID）
        for idx, it in enumerate(out["order"]):
            if _is_ours(it["desc"]):
                out["our_pos"] = idx
                out["our_guid"] = it["guid"]
                out["our_exists"] = True
                out["our_desc"] = it["desc"]
                break
    if not out["our_exists"]:
        # 3) 不在启动顺序里：看固件里是否还登记着它（被移出顺序 / 描述被改写 / 已彻底删除）
        if wg and wg in descs:
            out["our_exists"] = True
            out["our_guid"] = wg
            out["our_desc"] = descs[wg]
            out["desc_changed"] = bool(out["our_desc"]) and not _is_ours(out["our_desc"])
        else:
            for g, d in descs.items():
                if _is_ours(d):
                    out["our_exists"] = True
                    out["our_guid"] = g
                    out["our_desc"] = d
                    break
    return out


_BOOT_TS_CACHE = {"ts": 0.0}


def system_boot_ts() -> float:
    """本次 Windows 开机的 Unix 时间戳（进程内缓存）。优先 WMI LastBootUpTime（不受睡眠影响），失败退回开机时长推算。"""
    ts = float(_BOOT_TS_CACHE.get("ts") or 0.0)
    if ts > 0:
        return ts
    ps = ("$b = (Get-CimInstance -ClassName Win32_OperatingSystem -Property LastBootUpTime).LastBootUpTime;"
          "Write-Output ([DateTimeOffset]$b).ToUnixTimeSeconds()")
    try:
        rc, out, _err = run_ps_text(ps, timeout=25)
        if rc == 0:
            for tok in reversed((out or "").split()):
                try:
                    v = float(tok)
                except Exception:
                    continue
                if v > 1_000_000_000:
                    ts = v
                    break
    except Exception:
        ts = 0.0
    if ts <= 0 or ts > time.time() + 120:
        try:
            fn = ctypes.windll.kernel32.GetTickCount64
            fn.restype = ctypes.c_ulonglong
            ts = time.time() - fn() / 1000.0
        except Exception:
            ts = 0.0
    if ts > 0:
        _BOOT_TS_CACHE["ts"] = ts
    return ts


def deploy_diagnostics(di=None):
    """汇总开机解锁诊断：loader.log 是否写入、EFI 侧判定、固件启动项位置/触发方式、与部署时间/本次开机的先后。"""
    di = di if di is not None else detect_deployment()
    mode = di.get("mode", "none")
    st = di.get("state") or {}
    dep = st.get("deployed_at") or ""
    letter = di.get("letter") or ""
    log = read_loader_log(letter)
    want_guid = ""
    if mode == "tool":
        want_guid = str(st.get("fw_entry_guid") or di.get("guid") or "").strip().lower()
    fw = fw_boot_order(want_guid)
    boot_ts = 0.0
    try:
        boot_ts = system_boot_ts()
    except Exception:
        boot_ts = 0.0
    dep_ts = 0.0
    if dep:
        try:
            dep_ts = datetime.fromisoformat(dep).timestamp()
        except Exception:
            dep_ts = 0.0
    if log.get("exists"):
        if dep_ts:
            log["after_deploy"] = log["mtime"] >= dep_ts - 180
        if boot_ts:
            # 本次 Windows 启动之后写入的 loader.log 才说明“这次开机跑过解锁器”
            log["this_boot"] = bool(log.get("mtime", 0.0) >= boot_ts - 5)
    # 部署发生在本次开机之后 → 还没重启过，重启时 BootNext 才会生效
    pending = bool(dep_ts and boot_ts and dep_ts > boot_ts + 5)
    oneshot = st.get("boot_mode") == "oneshot"
    # 兼容模式（v1.3.7 起）：固件不执行一次性 BootNext 时改用“置顶启动”（boot_mode=legacy-head）
    compat = st.get("boot_mode") == "legacy-head"
    task = ""
    if mode in ("tool", "manual"):
        try:
            task = rearm_task_state()
        except Exception:
            task = ""
    return {"mode": mode, "deployed_at": dep, "letter": letter, "log": log, "fw": fw,
            "boot_mode": st.get("boot_mode") or ("legacy-head" if dep else ""),
            "boot_mode_reason": st.get("boot_mode_reason") or "",
            "oneshot": oneshot, "compat": compat, "rearm_task": task,
            "pending_reboot": pending, "boot_ts": boot_ts, "deployed_ts": dep_ts}


def _fw_entry_state(fw):
    """返回 (pos, exists)：兼容旧诊断字典（缺 our_exists 时以 pos>=0 推断）。"""
    fw = fw or {}
    pos = fw.get("our_pos", -1)
    exists = fw.get("our_exists")
    if exists is None:
        exists = pos >= 0
    return pos, bool(exists)


def verify_legacy_head(guid):
    """兼容模式（置顶启动）写入 /addfirst 后的回读校验。

    仅检查 bcdedit 返回码不够：固件可能拒绝、改写或删除自建启动项，或被其它启动项顶到后面；
    必须回读 {fwbootmgr} 确认 NVUEFI-Unlocker 真的排在第 1 位，否则不能报告“部署完成”。
    返回 (ok, detail)：ok=True 时 detail 是校验成功说明；False 时是带处理建议的中文报错。"""
    fv = fw_boot_order(guid)
    if not fv.get("ok"):
        return False, ("兼容模式置顶写入后回读校验失败：仍无法读取固件启动顺序（" + _fw_err_brief(fv) + "）。\n"
                       "置顶是否生效无法确认，已中止部署（避免显示“部署完成”但重启后仍可开核）。\n"
                       "处理：进 BIOS 确认 Windows Boot Manager 在启动顺序中，关闭 CSM / Fast Boot / 启动顺序锁定，"
                       "并排除第三方引导（rEFInd / OpenCore / Clover / GRUB）接管后重试；"
                       "同时点“导出诊断包”把 zip 发给作者。")
    cp, ce = _fw_entry_state(fv)
    if not ce or cp != 0:
        d = ("固件里已找不到刚写入的 NVUEFI-Unlocker 启动项" if not ce
             else f"NVUEFI-Unlocker 在启动顺序第 {cp + 1} 位（应为第 1 位）")
        return False, ("兼容模式置顶写入后回读校验失败：" + d + "。\n"
                       "置顶没有生效（可能被固件改写/删除，或被其它启动项顶到后面），已中止部署。\n"
                       "处理：进 BIOS 关闭 CSM / Fast Boot / 启动顺序锁定并确认 Windows Boot Manager 正常，"
                       "排除第三方引导接管后重试；点“导出诊断包”把 zip 发给作者。")
    return True, (f"NVUEFI-Unlocker 已在固件启动顺序第 1 位"
                  f"（固件描述：{fv.get('our_desc') or 'NVUEFI-Unlocker'}）")


def loader_ran_this_boot(bd):
    """本次开机（本次 Windows 启动）解锁器是否运行过。旧诊断字典无 this_boot 字段时按“运行过”处理。"""
    log = (bd or {}).get("log") or {}
    if not log.get("exists"):
        return False
    return log.get("this_boot") is not False


def loader_never_ran_since_deploy(bd):
    """部署之后解锁器是否一次都没运行过（loader.log 不存在，或最后写入早于部署时间）。"""
    log = (bd or {}).get("log") or {}
    if not log.get("exists"):
        return True
    return log.get("after_deploy") is False


def oneshot_fallback_reason(bd, unlocked=False):
    """一次性 BootNext 部署后，启动项与自检任务都正常、但解锁器从未运行：
    说明本机固件没有执行 BootNext。返回 "bootnext" 时，重新部署应自动改用兼容模式（置顶启动）。"""
    bd = bd or {}
    if unlocked or not bd.get("oneshot") or bd.get("mode") != "tool":
        return ""
    if not loader_never_ran_since_deploy(bd):
        return ""
    if not rearm_task_ready(bd):
        return ""
    fw = bd.get("fw") or {}
    if not fw.get("ok"):
        return ""
    pos, exists = _fw_entry_state(fw)
    if not exists or pos < 0:
        return ""
    return "bootnext"


def partial_unlock_hint(bd, d):
    """VERDICT=UNLOCKED（SS / Quadro 已生效）但 Turing 的健康 TPC 没点亮时的补充说明；其它情形返回空串。"""
    d = d or {}
    if not d.get("unlocked"):
        return ""
    fam = FAMILIES.get(d.get("family") or "") or {}
    if not fam.get("tpc_unlock"):
        return ""
    reclaim = (d.get("off") or 0) + (d.get("gpc_off") or 0)
    if reclaim <= 0:
        return ""
    n_sm = reclaim * 2
    bd = bd or {}
    log = bd.get("log") or {}
    head = f"\n⚠ 部分生效：SS / Quadro 特性已解锁（VERDICT=UNLOCKED），但 {reclaim} 个健康 TPC（+{n_sm} SM）没有点亮。"
    if bd.get("mode") in ("tool", "manual") and log.get("exists"):
        if log.get("outcome") == "unlocked" and loader_ran_this_boot(bd):
            return head + ("loader.log 显示本次开机解锁事务已完成（unlock=true），说明 TPC 回收阶段（tpc_unlock）没在这张卡上生效。"
                           "请把 NVUEFI 分区上的 loader.log 发给作者；也可点“重新部署（修复启动项）”重写载荷后再试。")
        if not loader_ran_this_boot(bd):
            return head + ("且本次开机解锁器没有运行（loader.log 不是本次开机写入的）：当前的 SS 解锁可能来自上一次开机的残留状态。"
                           "请先重启（让解锁器重新运行一次）后再检查；如仍显示部分生效，请把 loader.log 发给作者。")
    return head + "可点“重新部署（修复启动项）”重写载荷（含 tpc_unlock）后再试；若仍如此，请把 NVUEFI 分区上的 loader.log 发给作者。"


def _fw_err_brief(fw, limit=120):
    """把固件启动顺序读取错误压缩成一句（去掉附带的原始输出片段，原始输出留给日志/诊断包）。"""
    err = re.sub(r"\s+", " ", str((fw or {}).get("error") or "")).strip()
    err = err.split("（bcdedit")[0].strip()
    if not err:
        return "未知原因"
    return err if len(err) <= limit else err[:limit - 1] + "…"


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
    oneshot = bool(bd.get("oneshot"))
    compat = bool(bd.get("compat"))
    pos, exists = _fw_entry_state(fw)
    gshow = fw.get("expected_guid") or fw.get("our_guid") or ""

    # ============ 情况 1：本次开机没有运行解锁器（解锁状态当然还是未开核） ============
    if not loader_ran_this_boot(bd):
        if bd.get("pending_reboot"):
            return ("\n⚠ 已部署，尚未重启：请先重启电脑（不要用睡眠 / 关机代替），解锁器会在重启时自动运行；"
                    "重启后若仍显示未开核，再点“重新检查”，详情见下方运行日志。")
        if log.get("exists"):
            if log.get("after_deploy") is False:
                base = (f"⚠ 开机解锁记录：loader.log 仍是部署前的旧记录（最后写入 {log.get('mtime_str')}）"
                        "—— 部署后的重启没运行解锁器。")
            else:
                base = (f"⚠ 开机解锁记录：本次开机没有运行解锁器 —— loader.log 还是之前那次开机的记录"
                        f"（最后写入 {log.get('mtime_str')}）。")
        else:
            base = "⚠ 开机解锁记录：NVUEFI 分区上没有 loader.log —— 重启时解锁器没被执行。"
        if oneshot:
            if not rearm_task_ready(bd):
                return ("\n⚠ 开机解锁记录：NVUEFI 分区上没有 loader.log，且开机自检任务缺失/被禁用 —— 下次开机不会触发解锁器；"
                        "请点“重新部署（修复启动项）”重装触发任务，详情见下方运行日志。")
            if not fw.get("ok"):
                return ("\n" + base + "固件启动顺序读取失败（" + _fw_err_brief(fw) + "）："
                        "无法确认 NVUEFI-Unlocker 启动项是否生效，也无法确认一次性 BootNext 是否写入成功。"
                        "常见原因：第三方引导接管启动（rEFInd / OpenCore / Clover / GRUB）、主板锁定启动顺序（Boot Order Lock）、"
                        "Fast Boot 或固件变量异常。请点“导出诊断包”发给作者；并进 BIOS 把 Windows Boot Manager 设为第一启动项、"
                        "关闭 CSM / Fast Boot / 启动顺序锁定后再试，详情见下方运行日志。")
            if fw.get("ok") and not exists:
                return ("\n⚠ 开机解锁记录：NVUEFI 分区上没有 loader.log，且固件里已找不到 NVUEFI-Unlocker 启动项"
                        + (f"（记录 {gshow}）" if gshow else "")
                        + " —— 启动项被固件清理 / 被 BIOS 重置了启动顺序，无法触发解锁器；"
                          "请点“重新部署（修复启动项）”重建，详情见下方运行日志。")
            if fw.get("ok") and pos < 0:
                return ("\n⚠ 开机解锁记录：NVUEFI 分区上没有 loader.log，NVUEFI-Unlocker 启动项已不在启动顺序里"
                        "（一次性 BootNext 仍可直接调用它，但本次没经过解锁器）；"
                        "请点“重新部署（修复启动项）”重建启动顺序与一次性触发，详情见下方运行日志。")
            if fw.get("ok") and loader_never_ran_since_deploy(bd):
                return ("\n" + base + "本机固件没有执行一次性触发（BootNext）：启动项与开机自检任务都在，"
                        "但重启时固件没有先进入解锁器（部分主板不支持 BootNext）。"
                        "请点“开始开核 →”/“重新部署（修复启动项）”，程序会自动改用兼容模式（把 NVUEFI-Unlocker 置顶），"
                        "重启即可生效；详情见下方运行日志。")
            return ("\n" + base + "解锁器本次开机没有运行：多为重启太快 —— 开机自检任务在开机约 15 秒后才把下一次 BootNext 写好，"
                    "或被安全软件/优化软件拦截了该任务。进入桌面等 15 秒以上再重启一次；仍不行请点“重新部署（修复启动项）”，"
                    "详情见下方运行日志。")
        # 旧版置顶 / 兼容模式（每次开机先运行解锁器）
        if not fw.get("ok"):
            return ("\n" + base + "固件启动顺序读取失败（" + _fw_err_brief(fw) + "）："
                    "无法确认 NVUEFI-Unlocker 启动项是否写入固件，也无法确认它是否在启动顺序第 1 位。"
                    "常见原因：第三方引导接管启动（rEFInd / OpenCore / Clover / GRUB）、OEM 主板锁定启动顺序、"
                    "BIOS 重置或固件变量异常。请点“导出诊断包”发给作者；并进 BIOS 确认 Windows Boot Manager 在启动顺序中、"
                    "关闭 CSM / Fast Boot / 启动顺序锁定后重新部署，详情见下方运行日志。")
        if fw.get("ok") and pos > 0:
            if compat:
                return ("\n" + base + f"兼容模式下 NVUEFI-Unlocker 排在第 {pos + 1} 位（应固定在启动顺序第 1 位）"
                        "—— 被其它启动项（Windows Boot Manager / 固件新增项）顶到后面了，请点“重新部署（修复启动项）”。")
            return (f"\n⚠ 开机解锁记录：NVUEFI 分区上没有 loader.log，且启动项 NVUEFI-Unlocker 排在第 {pos + 1} 位"
                    " —— 重启时没被执行，请重新部署修复。")
        if fw.get("ok") and pos < 0:
            if exists:
                tail = ("NVUEFI 分区上没有 loader.log —— 固件里还有 NVUEFI-Unlocker 启动项，但已不在启动顺序里"
                        "（被 Windows / BIOS 调回默认顺序，开机不会运行解锁器）；"
                        "请点“重新部署（修复启动项）”重建并升级为一次性触发（防启动循环），详情见下方运行日志。")
            else:
                tail = ("没有 loader.log，固件里也没有 NVUEFI-Unlocker 启动项" + (f"（记录 {gshow}）" if gshow else "")
                        + " —— 启动项已被删除/丢失（旧版反复重启后常被固件清理，或 BIOS 重置了启动顺序）；"
                          "请点“重新部署（修复启动项）”重建并升级为一次性触发，详情见下方运行日志。")
            return "\n⚠ 开机解锁记录：" + tail
        if fw.get("ok") and pos == 0:
            if compat:
                return ("\n" + base + "兼容模式下 NVUEFI-Unlocker 已在启动顺序第 1 位（每次开机先运行解锁器），但解锁器仍未运行："
                        "多为 Secure Boot（安全启动）仍开启，固件拒绝加载未签名的 EFI 程序；请先重启进 BIOS 关闭 Secure Boot，"
                        "再重新部署；详情见下方运行日志。")
            return ("\n" + base + "NVUEFI-Unlocker 已在启动顺序第 1 位，但解锁器仍未运行：多为 Secure Boot（安全启动）仍开启，"
                    "固件拒绝加载未签名的 EFI 程序；请先重启进 BIOS 关闭 Secure Boot，再重新部署；详情见下方运行日志。")
        return "\n" + base + "请重新部署（修复启动项），详情见下方运行日志。"

    # ============ 情况 2：本次开机解锁器运行过，但结果仍是未解锁 ============
    if log.get("after_deploy") is False:
        return (f"\n⚠ 开机解锁记录：loader.log 仍是部署前的旧记录（最后写入 {log.get('mtime_str')}）—— 部署后的重启没运行解锁器，详情见下方运行日志。")
    oc = log.get("outcome")
    if oc == "unlocked":
        return ("\n⚠ 开机解锁记录：解锁器本次已成功解锁（loader.log: unlock=true），进 Windows 后被平台复位/掉电清除；请用关机再开机冷启动、不要睡眠，详情见运行日志。")
    if oc == "not_unlocked":
        return ("\n⚠ 开机解锁记录：解锁器已运行但本卡未生效（loader.log: unlock=false）；请把 X://loader.log 发我，详情见运行日志。")
    if oc == "aborted":
        return "\n⚠ 开机解锁记录：解锁器在 5 秒倒计时内被按键中止，本次开机没有执行解锁；重启时请不要按键。"
    if oc == "skipped":
        return ("\n⚠ 开机解锁记录：解锁器已运行但跳过了本显卡（未找到对应家族载荷）；请重新部署并把 X://loader.log 发我。")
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
        pos, exists = _fw_entry_state(fw)
        gshow = fw.get("expected_guid") or fw.get("our_guid") or ""
        if bd.get("oneshot"):
            if pos >= 0:
                out.append(f"    ✔ NVUEFI-Unlocker 位于启动顺序第 {pos + 1} 位（一次性触发：平时不影响默认启动，由 BootNext 按需进入）")
            elif exists:
                out.append("    ⚠ NVUEFI-Unlocker 启动项仍在固件中，但已不在启动顺序里（一次性 BootNext 仍可直接调用它）→ 反复未触发请重新部署。")
            else:
                out.append("    ⚠ 固件里没有 NVUEFI-Unlocker 启动项" + (f"（记录 {gshow}）" if gshow else "")
                           + "（已被删除/丢失）→ 点“重新部署（修复启动项）”重建。")
            if fw.get("desc_changed"):
                out.append(f"    （固件里的描述已被改写为“{fw.get('our_desc') or '?'}”，已按 GUID 识别）")
            if not rearm_task_ready(bd):
                out.append("    ⚠ 开机自检任务缺失或被禁用 → 下次开机不会触发解锁器，请点“重新部署（修复启动项）”。")
            else:
                out.append(f"    ✔ 开机自检任务：{bd.get('rearm_task')}（每次进入 Windows 后重新标记下一次一次性触发）")
            if fw.get("bootsequence"):
                out.append("    当前一次性 BootNext → " + str(fw.get("bootsequence")))
        elif pos < 0:
            if exists:
                out.append("    ⚠ NVUEFI-Unlocker 启动项仍在固件中，但已不在启动顺序里（开机不会运行解锁器）→ 点“重新部署（修复启动项）”重建。")
            else:
                out.append("    ⚠ 固件里没有 NVUEFI-Unlocker 启动项" + (f"（记录 {gshow}）" if gshow else "")
                           + "（已被删除/丢失）→ 点“重新部署（修复启动项）”重建并升级为一次性触发（防启动循环）。")
        elif pos > 0:
            if bd.get("compat"):
                out.append(f"    ⚠ 兼容模式下 NVUEFI-Unlocker 在第 {pos + 1} 位（应固定第 1 位）→ 被其它启动项顶到后面了，请重新部署。")
            else:
                out.append(f"    ⚠ NVUEFI-Unlocker 在启动顺序第 {pos + 1} 位（旧版置顶方式）→ 重新部署可升级为一次性触发。")
        else:
            if bd.get("compat"):
                out.append("    ✔ NVUEFI-Unlocker 位于固件启动顺序第 1 位（兼容模式：置顶触发，每次开机先运行解锁器）")
            else:
                out.append("    ✔ NVUEFI-Unlocker 位于固件启动顺序第 1 位（旧版置顶方式：每次开机都先运行解锁器）")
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
        if not fw.get("ok"):
            out.append(f"⚠ 未找到开机解锁日志 {bd.get('letter') or 'NVUEFI:'}\\loader.log —— 部署后重启时解锁器没有运行；"
                       f"且固件启动顺序读取失败（{_fw_err_brief(fw)}），无法确认启动项是否写入/生效，请导出诊断包发给作者。")
        else:
            out.append(f"⚠ 未找到开机解锁日志 {bd.get('letter') or 'NVUEFI:'}\\loader.log —— 部署后重启时解锁器没有运行"
                       "（启动项未生效 / 固件未执行；若启动项正常，多为 Secure Boot 仍开启）")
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
        pos, exists = _fw_entry_state(fw)
        gshow = fw.get("expected_guid") or fw.get("our_guid") or ""
        for idx, it in enumerate((fw.get("order") or [])[:8]):
            nm = it.get("desc") or "(无描述)"
            mark = "  ← NVUEFI-Unlocker" if idx == pos else ""
            L.append(f"  启动顺序[{idx}] {nm}{mark}")
        if pos < 0:
            if exists:
                L.append("  ⚠ 启动顺序里没有 NVUEFI-Unlocker 启动项（启动项仍在固件中，但已掉出启动顺序）")
                L.append("    → 开机不会自动运行解锁器；请点“重新部署（修复启动项）”重建")
            else:
                L.append("  ⚠ 启动顺序里没有 NVUEFI-Unlocker 启动项")
                L.append("    固件里已找不到该启动项" + (f"（部署记录的 GUID：{gshow}）" if gshow else "")
                         + "：可能被固件清理（反复重启后）或 BIOS 重置了启动顺序")
                L.append("    → 请点“重新部署（修复启动项）”重建（并升级为一次性触发，防启动循环）")
        elif bd.get("oneshot"):
            L.append(f"  NVUEFI-Unlocker 第 {pos + 1} 位（一次性触发，位置正常）")
        elif pos > 0:
            if bd.get("compat"):
                L.append(f"  ⚠ 兼容模式下 NVUEFI-Unlocker 不在第一位（第 {pos + 1} 位，应固定第 1 位）")
            else:
                L.append(f"  ⚠ NVUEFI-Unlocker 不在第一位（第 {pos + 1} 位，旧版置顶方式）")
        else:
            if bd.get("compat"):
                L.append("  NVUEFI-Unlocker 第 1 位（兼容模式：置顶触发，每次开机先运行解锁器）")
            else:
                L.append("  NVUEFI-Unlocker 第 1 位（旧版置顶方式：每次开机都先运行解锁器）")
        if pos >= 0 and fw.get("desc_changed"):
            L.append(f"  （固件里的描述已被改写为“{fw.get('our_desc') or '?'}”，已按 GUID 识别）")
    else:
        L.append("  启动顺序：读取失败（" + (fw.get("error") or "未知") + "）")
    if bd.get("oneshot"):
        L.append(f"开机触发方式：一次性 BootNext + 开机自检任务（{bd.get('rearm_task') or '未安装'}）")
        if fw.get("bootsequence"):
            L.append("  当前 BootNext：" + str(fw.get("bootsequence")))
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


# ------------------------------------------------------ diag bundle (v1.3.9) --
def _bundle_cmd_text(args, timeout=25):
    """执行只读诊断命令，把命令行 / 返回码 / 输出整理成纯文本（失败不抛异常）。"""
    try:
        rc, out, err = run_hidden(list(args), timeout=timeout, enc="mbcs")
    except Exception as e:
        return "$ " + " ".join(str(a) for a in args) + "\n[执行失败] " + str(e) + "\n"
    s = "$ " + " ".join(str(a) for a in args) + f"\n[exit {rc}]\n" + (out or "")
    if (err or "").strip():
        s += "\n[stderr]\n" + err
    return s.replace("\r\n", "\n").replace("\r", "\n")


def _bundle_ps_text(script, timeout=45):
    """执行只读 PowerShell 诊断脚本（失败不抛异常，把错误写进结果）。"""
    try:
        rc, out, err = run_ps_text(script, timeout=timeout)
    except Exception as e:
        return "[PowerShell 执行失败] " + str(e) + "\n"
    s = f"[exit {rc}]\n" + (out or "")
    if (err or "").strip():
        s += "\n[stderr]\n" + err
    return s.replace("\r\n", "\n").replace("\r", "\n")


def _bundle_read_text(path, tail_bytes=300000):
    """读取文本文件（超长取末尾）；不存在或失败返回 None。"""
    try:
        p = Path(path)
        if not p.is_file():
            return None
        b = p.read_bytes()
        if len(b) > tail_bytes:
            b = b[-tail_bytes:]
        return b.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
    except Exception:
        return None


def _bundle_drive(letter):
    """把 X / X: / X:\\ 归一成 'X:'；无效返回空串。"""
    s = str(letter or "").strip().replace("\\", "").replace("/", "").replace(":", "").upper()
    return (s + ":") if (len(s) == 1 and s.isalpha()) else ""


def collect_diag_bundle(report_text="", boot_diag=None, deploy_info=None):
    """收集“导出诊断包”的全部内容：返回 {zip 内文件名: 文本}。只读操作，单项失败不影响其它项。"""
    files = {}
    boot_diag = boot_diag or {}
    deploy_info = deploy_info or {}
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # state.json（先读，后面定位 NVUEFI 分区盘符要用）
    st = None
    st_text = _bundle_read_text(STATE_FILE)
    if st_text:
        try:
            st = json.loads(st_text)
        except Exception:
            st = None
    files["05_state.json"] = st_text or "(未找到 state.json：本机没有通过本工具部署过)\n"

    # NVUEFI 分区盘符
    letter = _bundle_drive(deploy_info.get("letter"))
    if not letter and isinstance(st, dict):
        letter = _bundle_drive((st.get("stick") or {}).get("letter"))
    if not letter:
        letter = _bundle_drive(boot_diag.get("letter"))
    if not letter:
        try:
            letter = _bundle_drive(find_nvuefi_letter())
        except Exception:
            letter = ""

    files["00_README.txt"] = (
        f"NvUnlockTool 诊断包（v{APP_VER}）\n"
        f"生成时间：{now}\n"
        "============================================================\n"
        "这是“导出诊断包”生成的一键诊断资料，请把整个 zip 原样发给作者。\n\n"
        "文件说明：\n"
        "  01_report.txt              程序内“导出报告”的完整内容（结论 / 矩阵 / 开机解锁诊断 / 运行日志 / 原始 ssdiag 输出）\n"
        "  02_bcdedit_fwbootmgr.txt   bcdedit /enum {fwbootmgr} 原始输出（固件启动顺序 + 一次性 BootNext）\n"
        "  03_bcdedit_firmware.txt    bcdedit /enum firmware 原始输出（固件启动项列表）\n"
        "  04_bcdedit_bootmgr.txt     bcdedit /enum {bootmgr} 原始输出（Windows 启动管理器）\n"
        "  05_state.json              本工具的部署记录（C:\\ProgramData\\NvUnlockTool\\state.json）\n"
        "  06_rearm_bootnext.cmd      开机自检任务执行的触发脚本（一次性 BootNext）\n"
        "  07_schtasks.txt            开机自检任务 NvUnlockTool-RearmBootNext 的注册信息\n"
        "  08_hardware.txt            主板 / BIOS / 系统版本 / PEFirmwareType\n"
        "  09_disks.txt               磁盘、分区与卷列表（Get-Disk / Get-Partition / Get-Volume）\n"
        "  10_nvuefi_listing.txt      NVUEFI 分区上的文件清单（含 loader.log 大小与时间）\n"
        "  11_loader.log              NVUEFI 分区上的 loader.log（存在时附带，末尾 300 KB）\n\n"
        f"当前部署状态：{deploy_info.get('mode', 'unknown')} · NVUEFI 分区：{letter or '未识别'}\n"
        "隐私提示：包内含显卡型号、Windows 版本、主板/BIOS 型号、磁盘卷信息与本机路径，不含密码；\n"
        "只发给作者用于排查即可。\n")

    files["01_report.txt"] = report_text or "(未生成报告)\n"

    # ---- 固件启动项 / BCD 原始输出
    bcd_exe = _sys_tool("bcdedit.exe")
    files["02_bcdedit_fwbootmgr.txt"] = _bundle_cmd_text([bcd_exe, "/enum", "{fwbootmgr}"])
    files["03_bcdedit_firmware.txt"] = _bundle_cmd_text([bcd_exe, "/enum", "firmware"], timeout=35)
    files["04_bcdedit_bootmgr.txt"] = _bundle_cmd_text([bcd_exe, "/enum", "{bootmgr}"])
    files["06_rearm_bootnext.cmd"] = _bundle_read_text(rearm_cmd_path(), tail_bytes=64 * 1024) or "(未找到 rearm_bootnext.cmd)\n"
    files["07_schtasks.txt"] = _bundle_cmd_text([_sys_tool("schtasks.exe"), "/query", "/tn", REARM_TASK, "/v", "/fo", "list"])

    # ---- 硬件 / 启动模式
    pe_val = "(读取失败)"
    try:
        v = reg_get(r"SYSTEM\CurrentControlSet\Control", "PEFirmwareType")
        pe_val = "未知（注册表无此值）" if v is None else str(v)
    except Exception as e:
        pe_val = f"(读取失败：{e})"
    hw_ps = (
        "$WarningPreference='SilentlyContinue';$ProgressPreference='SilentlyContinue';"
        "Write-Output '=== Win32_ComputerSystem ===';"
        "Get-CimInstance Win32_ComputerSystem -ErrorAction SilentlyContinue | Format-List Manufacturer,Model,SystemType,TotalPhysicalMemory | Out-String -Width 240;"
        "Write-Output '=== Win32_BaseBoard ===';"
        "Get-CimInstance Win32_BaseBoard -ErrorAction SilentlyContinue | Format-List Manufacturer,Product,Version | Out-String -Width 240;"
        "Write-Output '=== Win32_BIOS ===';"
        "Get-CimInstance Win32_BIOS -ErrorAction SilentlyContinue | Format-List Manufacturer,SMBIOSBIOSVersion,ReleaseDate | Out-String -Width 240;"
        "Write-Output '=== Win32_OperatingSystem ===';"
        "Get-CimInstance Win32_OperatingSystem -ErrorAction SilentlyContinue | Format-List Caption,Version,BuildNumber,LastBootUpTime | Out-String -Width 240"
    )
    files["08_hardware.txt"] = (
        f"PEFirmwareType = {pe_val}（1=Legacy/BIOS，2=UEFI）\n"
        f"程序版本 = {APP_VER} · 管理员 = {is_admin()} · 平台 = {platform.platform()}\n"
        "固件探测 = " + firmware_probe_text(firmware_probe()) + "\n\n" + _bundle_ps_text(hw_ps, timeout=55))

    # ---- 磁盘 / 分区 / 卷
    disks_ps = (
        "$WarningPreference='SilentlyContinue';$ProgressPreference='SilentlyContinue';"
        "Write-Output '=== Get-Disk ===';"
        "Get-Disk -ErrorAction SilentlyContinue | Format-Table Number,FriendlyName,PartitionStyle,OperationalStatus,Size -AutoSize | Out-String -Width 240;"
        "Write-Output '=== Get-Partition ===';"
        "Get-Partition -ErrorAction SilentlyContinue | Format-Table DiskNumber,PartitionNumber,DriveLetter,Type,Size -AutoSize | Out-String -Width 240;"
        "Write-Output '=== Get-Volume ===';"
        "Get-Volume -ErrorAction SilentlyContinue | Format-Table DriveLetter,FileSystemLabel,FileSystem,DriveType,Size,SizeRemaining -AutoSize | Out-String -Width 240"
    )
    files["09_disks.txt"] = _bundle_ps_text(disks_ps, timeout=55)

    # ---- NVUEFI 分区文件清单 + loader.log
    if letter:
        dl = letter + "\\"
        lst_ps = (
            "$WarningPreference='SilentlyContinue';$ProgressPreference='SilentlyContinue';"
            f"$r = {_ps_sq(dl)};"
            "if (Test-Path -LiteralPath $r) {"
            "Get-ChildItem -LiteralPath $r -Recurse -Force -ErrorAction SilentlyContinue | "
            "Select-Object FullName,Length,LastWriteTime | Format-Table -AutoSize | Out-String -Width 260"
            "} else { Write-Output ('路径不可访问: ' + $r) }"
        )
        files["10_nvuefi_listing.txt"] = (
            f"NVUEFI 分区盘符：{letter}\n" + _bundle_ps_text(lst_ps, timeout=45))
        lg = _bundle_read_text(Path(dl + "loader.log"), tail_bytes=300 * 1024)
        if lg is None:
            # 部署记录里可能存了其它盘符或临时路径，退回诊断里的路径
            lp = ((boot_diag.get("log") or {}).get("path") or "")
            if lp:
                lg = _bundle_read_text(lp, tail_bytes=300 * 1024)
        files["11_loader.log"] = lg if lg is not None else f"(未找到 {dl}loader.log —— 上次重启解锁器可能没有运行)\n"
    else:
        files["10_nvuefi_listing.txt"] = "(未识别到 NVUEFI 分区盘符；请查看 09_disks.txt 里的卷列表)\n"
        files["11_loader.log"] = "(未识别到 NVUEFI 分区，未读取 loader.log)\n"

    return files


def write_diag_bundle(zip_path, report_text="", boot_diag=None, deploy_info=None):
    """把诊断包写成 zip；返回 (Path, 文件数)。"""
    files = collect_diag_bundle(report_text, boot_diag, deploy_info)
    p = Path(zip_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(str(p), "w", zipfile.ZIP_DEFLATED) as z:
        for name in sorted(files):
            content = files[name]
            if isinstance(content, (bytes, bytearray)):
                data = bytes(content)
            else:
                data = str(content).encode("utf-8-sig")
            z.writestr(name, data)
    return p, len(files)


# ------------------------------------------------- in-app update (v1.4.0) ----
# 软件内更新：查询 GitHub / Gitee 最新 Release（Gitee 优先，中国大陆直连快；失败自动回退
# GitHub），比较版本号，下载 win64 zip，校验 Release 说明中的 SHA-256，解压到临时目录，
# 再由一个独立 PowerShell 脚本等本进程退出后 robocopy 覆盖程序目录并重新启动新版本。
# 发布约定（发布脚本必须遵守）：
#   1) 附件名 NvUnlockTool-v{版本}-win64.zip，zip 顶层目录为 NvUnlockTool/；
#   2) Release 说明正文包含“SHA-256：<64 位十六进制>”（自动更新靠它校验完整性）。
# 可选：在最新 Release 说明里写下面任一行即可“强制停用”旧版本（改说明即生效，无需发新版）：
#   - “最低支持版本：1.5.0”（或 MIN_VERSION: 1.5.0）——低于它的版本必须更新后才能继续使用；
#   - “弃用版本：1.4.0, 1.4.1”（或 DEPRECATED: ...）——点名停用某些具体版本。
# 规则只对“存在更新版本”的客户端生效，且最低支持版本不会超过最新版本号（避免把最新版自己锁死）。
UPDATE_REPO_OWNER = "LLyukun"
UPDATE_REPO = "nv-uefi-unlocker-ui"
UPDATE_GITEE_API = f"https://gitee.com/api/v5/repos/{UPDATE_REPO_OWNER}/{UPDATE_REPO}/releases/latest"
UPDATE_GITHUB_API = f"https://api.github.com/repos/{UPDATE_REPO_OWNER}/{UPDATE_REPO}/releases/latest"
UPDATE_DL_BASE = {
    "gitee": f"https://gitee.com/{UPDATE_REPO_OWNER}/{UPDATE_REPO}/releases/download",
    "github": f"https://github.com/{UPDATE_REPO_OWNER}/{UPDATE_REPO}/releases/download",
}
UPDATE_SRC_LABEL = {"gitee": "Gitee（码云）", "github": "GitHub"}


class UpdateCancelled(Exception):
    """用户取消了更新下载。"""


def version_tuple(v):
    """'v1.4.0' / '1.4.0' → (1, 4, 0)；无法解析返回空元组。"""
    m = re.match(r"^\s*v?(\d+(?:\.\d+)*)", str(v or ""), re.I)
    if not m:
        return ()
    return tuple(int(x) for x in m.group(1).split("."))


def is_newer_version(new, cur) -> bool:
    """按数字比较版本号（1.4.0 > 1.3.10；不会按字符串误判）。"""
    a, b = version_tuple(new), version_tuple(cur)
    if not a or not b:
        return False
    n = max(len(a), len(b))
    a = a + (0,) * (n - len(a))
    b = b + (0,) * (n - len(b))
    return a > b


def _net_err_text(e) -> str:
    if isinstance(e, urllib.error.HTTPError):
        return f"HTTP {e.code}"
    if isinstance(e, urllib.error.URLError):
        r = e.reason
        if isinstance(r, TimeoutError):
            return "连接超时"
        return str(r) or "网络不可达"
    if isinstance(e, TimeoutError):
        return "连接超时"
    return f"{type(e).__name__}: {e}"


def _http_get_json(url, timeout=8.0, headers=None):
    hdr = {"User-Agent": f"NvUnlockTool/{APP_VER}", "Accept": "application/json"}
    if headers:
        hdr.update(headers)
    req = urllib.request.Request(url, headers=hdr)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
    return json.loads(raw.decode("utf-8-sig", "replace"))


def extract_update_sha256(text) -> str:
    """从 Release 说明正文里取 SHA-256（支持“SHA-256：`xxx`”“SHA256: xxx”等写法）。"""
    t = str(text or "")
    m = re.search(r"SHA-?256\s*[：:]\s*`?([0-9a-fA-F]{64})`?", t, re.I)
    if m:
        return m.group(1).lower()
    m = re.search(r"SHA-?256[^\n]{0,24}?([0-9a-fA-F]{64})", t, re.I)
    return m.group(1).lower() if m else ""


def extract_min_supported(text) -> str:
    """从 Release 说明里取“最低支持版本”（低于它的旧版会被强制停用）；没有返回空串。"""
    t = str(text or "")
    m = re.search(
        r"(?:最低支持版本|最低版本|min[_-]?(?:supported?|imum|version)(?:[_-]?version)?)\s*[：:]\s*`?v?(\d+(?:\.\d+)*)",
        t, re.I)
    if not m:
        return ""
    ver = version_tuple(m.group(1))
    return ".".join(str(x) for x in ver) if ver else ""


def extract_banned_versions(text) -> list:
    """从 Release 说明里取被点名停用的版本列表（如“弃用版本：1.4.0, 1.4.1”）。"""
    t = str(text or "")
    m = re.search(
        r"(?:停用版本|弃用版本|(?:banned|deprecated)(?:[_-]?versions?)?)\s*[：:]\s*([^\n]+)",
        t, re.I)
    if not m:
        return []
    out = []
    for tok in re.findall(r"v?\d+(?:\.\d+)+", m.group(1)):
        ver = version_tuple(tok)
        s = ".".join(str(x) for x in ver)
        if s and s not in out:
            out.append(s)
    return out


def parse_update_release(data, source):
    """把 Gitee / GitHub 的 Release JSON 规范化为更新信息；不合法返回 None。"""
    if not isinstance(data, dict):
        return None
    tag = str(data.get("tag_name") or "").strip()
    ver = version_tuple(tag)
    if not ver:
        return None
    ver_s = ".".join(str(x) for x in ver)
    notes = str(data.get("body") or "")
    sha = ""
    zip_name = ""
    zip_url = ""
    zip_size = 0
    for a in (data.get("assets") or []):
        if not isinstance(a, dict):
            continue
        nm = str(a.get("name") or "")
        if nm.lower().startswith("nvunlocktool") and nm.lower().endswith("-win64.zip"):
            zip_name = nm
            zip_url = str(a.get("browser_download_url") or a.get("url") or "")
            try:
                zip_size = int(a.get("size") or a.get("file_size") or 0)
            except Exception:
                zip_size = 0
            dg = str(a.get("digest") or "").strip().lower()
            if dg.startswith("sha256:") and len(dg) == 71:
                sha = dg.split(":", 1)[1]
            break
    if not sha:
        sha = extract_update_sha256(notes)
    if not zip_name:
        zip_name = f"NvUnlockTool-v{ver_s}-win64.zip"
    if not zip_url:
        zip_url = f"{UPDATE_DL_BASE[source]}/{tag}/{zip_name}"
    return {
        "version": ver_s, "tag": tag, "source": source, "notes": notes,
        "zip_name": zip_name, "zip_url": zip_url, "zip_size": zip_size, "sha256": sha,
        "min_supported": extract_min_supported(notes),
        "banned": extract_banned_versions(notes),
    }


def _same_version(a, b) -> bool:
    """语义相等的版本号（1.4 == 1.4.0）。"""
    ta, tb = version_tuple(a), version_tuple(b)
    if not ta or not tb:
        return False
    n = max(len(ta), len(tb))
    return ta + (0,) * (n - len(ta)) == tb + (0,) * (n - len(tb))


def is_deprecated_version(cur, info) -> bool:
    """当前版本是否已被作者强制停用（依据最新 Release 说明里的最低支持版本 / 弃用版本）。

    只对“有更新版本可装”的客户端判停用（最新版不会把自己锁死）；最低支持版本若写得比
    最新版本还高，按最新版本封顶，避免出现“更新到最新仍被停用”的死循环。
    """
    if not info or not is_newer_version(info.get("version") or "", cur):
        return False
    cur_s = ".".join(str(x) for x in version_tuple(cur)) or str(cur or "")
    ms = info.get("min_supported") or ""
    if ms:
        latest = info.get("version") or ""
        ms_eff = latest if is_newer_version(ms, latest) else ms
        if is_newer_version(ms_eff, cur_s):
            return True
    banned = [str(b) for b in (info.get("banned") or [])]
    return any(_same_version(cur, b) for b in banned)


def check_latest_release(current=None, timeout=8.0, sources=("gitee", "github")):
    """查询最新正式版并与当前版本比较；Gitee 优先，失败自动回退 GitHub。"""
    cur = str(current or APP_VER)
    errs = []
    for src in sources:
        url = UPDATE_GITEE_API if src == "gitee" else (UPDATE_GITHUB_API if src == "github" else "")
        if not url:
            continue
        label = UPDATE_SRC_LABEL.get(src, src)
        try:
            data = _http_get_json(url, timeout=timeout)
            info = parse_update_release(data, src)
            if not info:
                errs.append(f"{label}：返回内容无法解析")
                continue
            info["has_update"] = is_newer_version(info["version"], cur)
            info["current"] = cur
            info["deprecated"] = is_deprecated_version(cur, info)
            return {"ok": True, "has_update": info["has_update"], "current": cur,
                    "latest": info, "deprecated": info["deprecated"], "error": ""}
        except Exception as e:
            errs.append(f"{label}：{_net_err_text(e)}")
    return {"ok": False, "has_update": False, "current": cur, "latest": None,
            "deprecated": False, "error": "无法连接更新服务器（" + "；".join(errs) + "）"}


def update_download_urls(info):
    """下载源列表：发布来源平台优先，另一平台同名附件作备用（同一份 SHA-256）。"""
    src0 = str(info.get("source") or "")
    if src0 == "gitee":
        order = ["gitee", "github"]
    elif src0 == "github":
        order = ["github", "gitee"]
    else:
        order = ([src0] if src0 else []) + ["gitee", "github"]
    tag = str(info.get("tag") or "")
    name = str(info.get("zip_name") or "")
    urls = []
    for src in order:
        url = str(info.get("zip_url") or "") if src == info.get("source") else ""
        if not url and tag and name and src in UPDATE_DL_BASE:
            url = f"{UPDATE_DL_BASE[src]}/{tag}/{name}"
        label = UPDATE_SRC_LABEL.get(src, src or "更新源")
        if url and all(url != u for _l, u in urls):
            urls.append((label, url))
    return urls


def sha256_file(path) -> str:
    h = hashlib.sha256()
    with open(str(path), "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def update_work_dir(version, root=None) -> Path:
    base = Path(root) if root else Path(tempfile.gettempdir())
    safe = re.sub(r"[^0-9A-Za-z._-]", "_", str(version or "new"))
    return base / f"NvUnlockTool_update_{safe}"


def cleanup_old_updates(root=None) -> int:
    """清理上次更新残留的临时目录（启动时尽力而为，不影响主流程）。"""
    base = Path(root) if root else Path(tempfile.gettempdir())
    n = 0
    try:
        for p in base.glob("NvUnlockTool_update_*"):
            try:
                if p.is_dir():
                    shutil.rmtree(p, ignore_errors=True)
                    if not p.exists():
                        n += 1
            except Exception:
                pass
    except Exception:
        pass
    return n


def download_update_file(url, dest, progress=None, cancel=None, label="", expect_size=0, timeout=30.0) -> int:
    """流式下载到 dest；progress(done_bytes, total_bytes, label)；cancel（threading.Event）置位则中止。"""
    hdr = {"User-Agent": f"NvUnlockTool/{APP_VER}", "Accept": "*/*"}
    req = urllib.request.Request(str(url), headers=hdr)
    got = 0
    with urllib.request.urlopen(req, timeout=timeout) as r:
        try:
            total = int((r.headers.get("Content-Length") or "0").strip())
        except Exception:
            total = 0
        if total <= 0:
            try:
                total = int(expect_size or 0)
            except Exception:
                total = 0
        if progress:
            progress(0, total, label)
        last_t = 0.0
        with open(str(dest), "wb") as f:
            while True:
                if cancel is not None and cancel.is_set():
                    raise UpdateCancelled()
                chunk = r.read(262144)
                if not chunk:
                    break
                f.write(chunk)
                got += len(chunk)
                if progress and (time.time() - last_t >= 0.08):
                    last_t = time.time()
                    progress(got, total, label)
        if progress:
            progress(got, max(total, got), label)
    if expect_size and int(expect_size) > 0 and got != int(expect_size):
        raise IOError(f"下载大小不符（期望 {int(expect_size)} 字节，实际 {got} 字节）")
    return got


def extract_update_zip(zip_path, dest_dir, top="NvUnlockTool") -> Path:
    """安全解压更新包（只允许 NvUnlockTool/ 顶层、禁止 .. 与绝对路径），返回 NvUnlockTool 目录。"""
    dest = Path(dest_dir)
    with zipfile.ZipFile(str(zip_path)) as z:
        names = z.namelist()
        if not names:
            raise ValueError("更新包为空")
        for n in names:
            nn = str(n).replace("\\", "/")
            if nn.startswith("/") or re.match(r"^[A-Za-z]:", nn) or ".." in nn.split("/"):
                raise ValueError("更新包含有非法路径：" + str(n))
            if not (nn == top or nn.startswith(top + "/")):
                raise ValueError("更新包结构异常（缺少 " + top + "/ 顶层目录）：" + str(n))
        z.extractall(str(dest))
    app = dest / top
    if not (app / "NvUnlockTool.exe").is_file():
        raise ValueError("更新包不完整：缺少 NvUnlockTool.exe")
    return app


def prepare_update(info, root=None, progress=None, cancel=None):
    """下载 → 校验 SHA-256（失败换备用源）→ 解压到临时目录。返回 stage/work/version。"""
    if not isinstance(info, dict):
        raise ValueError("更新信息无效")
    ver = str(info.get("version") or "")
    sha = str(info.get("sha256") or "").strip().lower()
    if not re.fullmatch(r"[0-9a-f]{64}", sha):
        raise ValueError("发布信息里缺少 SHA-256 校验值，无法在软件内自动更新；"
                         "请到 GitHub / Gitee 的 Release 页面手动下载最新版本。")
    work = update_work_dir(ver, root)
    if work.exists():
        shutil.rmtree(work, ignore_errors=True)
    if work.exists():
        work = work.parent / f"{work.name}_{int(time.time())}"
    work.mkdir(parents=True, exist_ok=True)
    zip_name = str(info.get("zip_name") or f"NvUnlockTool-v{ver}-win64.zip")
    zip_path = work / zip_name
    urls = update_download_urls(info)
    if not urls:
        raise ValueError("发布信息里没有可用的下载地址")
    errs = []
    ok_dl = False
    for label, url in urls:
        if cancel is not None and cancel.is_set():
            raise UpdateCancelled()
        try:
            try:
                if zip_path.exists():
                    zip_path.unlink()
            except Exception:
                pass
            download_update_file(url, zip_path, progress=progress, cancel=cancel, label=label,
                                 expect_size=info.get("zip_size") or 0)
            got = sha256_file(zip_path)
            if got != sha:
                raise ValueError(f"SHA-256 校验失败（期望 {sha[:12]}…，实际 {got[:12]}…）")
            ok_dl = True
            break
        except UpdateCancelled:
            raise
        except Exception as e:
            if isinstance(e, ValueError):
                errs.append(f"{label}：{e}")
            else:
                errs.append(f"{label}：{_net_err_text(e)}")
            try:
                if zip_path.exists():
                    zip_path.unlink()
            except Exception:
                pass
    if not ok_dl:
        raise RuntimeError("下载更新包失败（" + "；".join(errs) + "）")
    if cancel is not None and cancel.is_set():
        raise UpdateCancelled()
    stage = extract_update_zip(zip_path, work)
    try:
        zip_path.unlink()
    except Exception:
        pass
    return {"ok": True, "version": ver, "work": str(work), "stage": str(stage)}


UPDATE_APPLY_PS1 = r"""param(
  [int]$WaitPid = 0,
  [string]$Src = '',
  [string]$Dst = '',
  [string]$Exe = '',
  [string]$Log = '',
  [string]$Result = '',
  [string]$Ver = ''
)
$ErrorActionPreference = 'Stop'
function Write-Log([string]$m) {
  try {
    $line = ("[{0}] {1}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $m)
    Add-Content -LiteralPath $Log -Value $line -Encoding UTF8
  } catch {}
}
Write-Log ("apply update v{0} start; wait pid {1}" -f $Ver, $WaitPid)
$ok = $false
$last = ''
try {
  if ($WaitPid -gt 0) {
    $p = Get-Process -Id $WaitPid -ErrorAction SilentlyContinue
    if ($p) { try { $p.WaitForExit(120000) | Out-Null } catch {} }
    for ($i = 0; $i -lt 60; $i++) {
      if (-not (Get-Process -Id $WaitPid -ErrorAction SilentlyContinue)) { break }
      Start-Sleep -Milliseconds 250
    }
  }
  Write-Log "old process exited"
  $rc = Join-Path $env:SystemRoot 'System32\robocopy.exe'
  for ($i = 1; $i -le 8; $i++) {
    $out = & $rc $Src $Dst /E /R:1 /W:1 /NFL /NDL /NJH /NJS /NP 2>&1
    $code = $LASTEXITCODE
    if ($code -lt 8) { $ok = $true; break }
    $last = ("robocopy exit {0}" -f $code)
    Write-Log ("copy attempt {0} failed: {1}" -f $i, $last)
    Start-Sleep -Milliseconds 700
  }
  if (-not $ok) { throw ("copy failed: " + $last) }
  Write-Log "copy ok"
  try {
    if (Test-Path -LiteralPath $Result) { Remove-Item -LiteralPath $Result -Force -ErrorAction SilentlyContinue }
    Set-Content -LiteralPath $Result -Value ("OK " + $Ver) -Encoding UTF8
  } catch {}
  Start-Process -FilePath $Exe
  Write-Log "new version started"
} catch {
  $msg = $_.Exception.Message
  Write-Log ("FAIL " + $msg)
  try { Set-Content -LiteralPath $Result -Value ("FAIL " + $msg) -Encoding UTF8 } catch {}
  try { if (Test-Path -LiteralPath $Exe) { Start-Process -FilePath $Exe } } catch {}
} finally {
  try { if ($Src -and (Test-Path -LiteralPath $Src)) { Remove-Item -LiteralPath $Src -Recurse -Force -ErrorAction SilentlyContinue } } catch {}
}
"""


def write_update_apply_script(work_dir) -> Path:
    """把应用更新的 PowerShell 脚本写到工作目录（UTF-8 BOM，兼容 PowerShell 5.1 中文）。"""
    p = Path(work_dir) / "apply_update.ps1"
    p.write_text(UPDATE_APPLY_PS1, encoding="utf-8-sig")
    return p


def update_result_path() -> Path:
    return data_dir() / "update_result.txt"


def update_log_path() -> Path:
    return data_dir() / "update.log"


def build_update_apply_command(script, stage_app, ver, app_dir_path=None, exe_path=None,
                               log_path=None, result_path=None, wait_pid=None, ps_exe=None):
    dst = str(app_dir_path or app_dir())
    exe = str(exe_path or (Path(dst) / "NvUnlockTool.exe"))
    logs = str(log_path or update_log_path())
    res = str(result_path or update_result_path())
    pid = int(wait_pid if wait_pid is not None else os.getpid())
    return [
        ps_exe or find_powershell(),
        "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
        "-File", str(script),
        "-WaitPid", str(pid), "-Src", str(stage_app), "-Dst", dst, "-Exe", exe,
        "-Log", logs, "-Result", res, "-Ver", str(ver),
    ]


def launch_update_apply(stage_app, ver, work, **kw):
    """写脚本并后台启动：等本进程退出 → robocopy 覆盖程序目录 → 写结果并启动新版本。"""
    script = write_update_apply_script(work)
    cmd = build_update_apply_command(script, stage_app, ver, **kw)
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 0
    flags = CREATE_NO_WINDOW | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, close_fds=True,
                         creationflags=flags, startupinfo=si)
    return p, cmd


def consume_update_result(result_file=None) -> str:
    """读取并删除上次更新脚本留下的结果（"OK 1.4.0" / "FAIL 原因"）。"""
    p = Path(result_file) if result_file else update_result_path()
    try:
        if p.is_file():
            txt = p.read_text(encoding="utf-8-sig", errors="replace").strip()
            try:
                p.unlink()
            except Exception:
                pass
            return txt
    except Exception:
        pass
    return ""


def update_supported() -> bool:
    """应用内覆盖更新只在打包后的 exe 下可用（源码运行请 git pull）。"""
    return bool(getattr(sys, "frozen", False))


def md_to_plain(text) -> str:
    """把 Release 说明里的常见 Markdown 转成纯文本（更新弹窗里更易读）。"""
    out = []
    for line in str(text or "").replace("\r\n", "\n").split("\n"):
        s = re.sub(r"^\s{0,3}#{1,6}\s*", "", line)
        s = re.sub(r"^\s{0,3}>\s?", "", s)
        s = s.replace("**", "").replace("__", "").replace("`", "")
        s = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"\1（\2）", s)
        out.append(s)
    return "\n".join(out).strip()


class _UpdateSignal(QObject):
    """后台线程 → 主线程的信号桥（自动检查更新用）。"""
    checked = Signal(dict)


class UpdateCheckWorker(QThread):
    done = Signal(dict)

    def __init__(self, parent=None, current=None, timeout=8.0):
        super().__init__(parent)
        self.current = current or APP_VER
        self.timeout = timeout

    def run(self):
        try:
            res = check_latest_release(self.current, timeout=self.timeout)
        except Exception as e:
            res = {"ok": False, "has_update": False, "current": self.current,
                   "latest": None, "error": f"检查更新失败：{e}"}
        self.done.emit(res)


class UpdateDownloadWorker(QThread):
    progress = Signal(int, int, str)
    done = Signal(dict)

    def __init__(self, info, root=None, parent=None):
        super().__init__(parent)
        self.info = info or {}
        self.root = root
        self._cancel = threading.Event()

    def cancel_update(self):
        self._cancel.set()

    def run(self):
        try:
            res = prepare_update(self.info, root=self.root,
                                 progress=self._emit_progress, cancel=self._cancel)
        except UpdateCancelled:
            res = {"ok": False, "cancelled": True}
        except Exception as e:
            res = {"ok": False, "error": str(e)}
        self.done.emit(res)

    def _emit_progress(self, done, total, label):
        try:
            self.progress.emit(int(done), int(total), str(label))
        except Exception:
            pass


# ------------------------------------------------------------ powershell ----

PS_PARTITION = r"""
param([int]$SizeMB = 512)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
function Emit([string]$k, [string]$v) { Write-Output ($k + '=' + $v) }
function Run-Dp([string]$txt) {
  $f = Join-Path $env:TEMP ('nvu_dp_' + [guid]::NewGuid().ToString('N') + '.txt')
  try { Set-Content -Path $f -Value $txt -Encoding ASCII -Force -ErrorAction Stop }
  catch {
    $f = Join-Path $env:SystemRoot ('Temp\nvu_dp_' + [guid]::NewGuid().ToString('N') + '.txt')
    try { Set-Content -Path $f -Value $txt -Encoding ASCII -Force -ErrorAction Stop } catch { return ('diskpart script write failed: ' + $_.Exception.Message) }
  }
  $old = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
  $o = ''
  try {
    $dpx = Join-Path $env:SystemRoot 'System32\diskpart.exe'
    if (-not (Test-Path -LiteralPath $dpx)) { $dpx = 'diskpart.exe' }
    $o = (& $dpx /s $f 2>&1 | Out-String)
  } catch { $o = [string]$_.Exception.Message }
  $ErrorActionPreference = $old
  Remove-Item $f -ErrorAction SilentlyContinue
  return $o
}
function Dp-Tail([string]$o) {
  if (-not $o) { return '' }
  return (($o -split "`r?`n" | ForEach-Object { $_.Trim() } | Where-Object { $_ -and $_ -notmatch '^(Microsoft DiskPart|Copyright|On computer|DISKPART>)' } | Select-Object -Last 3) -join ' / ')
}
function Dp-FailedReason([string]$o) {
  if (-not $o) { return 'no output' }
  $lines = @($o -split "`r?`n" | ForEach-Object { $_.Trim() } | Where-Object { $_ -and $_ -notmatch '^(Microsoft DiskPart|Copyright|On computer|DISKPART>)' })
  $keys = @('Virtual Disk Service','not enough','insufficient','denied','protected','not supported','dynamic','BitLocker','encrypted','shrink','extend','format','assign','error','failed','invalid','cannot')
  $hit = @($lines | Where-Object { $s = $_; @($keys | Where-Object { $s -match $_ }).Count -gt 0 })
  if ($hit.Count -gt 0) { return (($hit | Select-Object -Last 3) -join ' / ') }
  return (($lines | Select-Object -Last 3) -join ' / ')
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
  # 1) .NET DriveInfo: does not depend on WMI / Storage module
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
  # 3) Win32_LogicalDisk (CIM and legacy WMI)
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
  foreach ($L in @('X','Y','W','V','U','T','S','R','Q','P','O','N','M','L','K','J','I','H','G','F','E','D')) {
    if (-not $used.ContainsKey($L)) {
      $exists = $false
      try { $exists = Test-Path ($L + ':\') } catch {}
      if (-not $exists) { return $L }
    }
  }
  return $null
}
function Wait-Letter([string]$letter, [int]$sec = 8) {
  for ($i = 0; $i -lt ($sec * 2); $i++) {
    try { if (Test-Path ($letter + ':\')) { return $true } } catch {}
    Start-Sleep -Milliseconds 500
  }
  return $false
}
function Try-MountNewVolume([string]$letter) {
  # A freshly created FAT32 volume may exist without a drive letter (diskpart assign lag).
  try {
    $vs = @(Get-CimInstance Win32_Volume -ErrorAction Stop | Where-Object { $_.Label -eq 'NVUEFI' -and (-not $_.DriveLetter) })
    foreach ($v in $vs) {
      try {
        $r = Invoke-CimMethod -InputObject $v -MethodName AddMountPoint -Arguments @{ path = ($letter + ':\') } -ErrorAction Stop
        if ($r -and [int]$r.ReturnValue -eq 0 -and (Wait-Letter $letter 4)) { return $true }
      } catch {}
      try { $null = Run-Dp ("select volume=$($v.DeviceID)`r`nassign letter=$letter`r`nexit`r`n") } catch {}
      if (Wait-Letter $letter 4) { return $true }
    }
  } catch {}
  return (Wait-Letter $letter 2)
}
function Test-BitLockerOn([string]$dl) {
  try {
    $b = Get-BitLockerVolume -MountPoint ($dl + ':') -ErrorAction Stop
    if ($b) {
      if ($b.ProtectionStatus -eq 'On' -or $b.VolumeStatus -eq 'FullyEncrypted' -or ([int]$b.EncryptionPercentage -gt 0 -and [int]$b.EncryptionPercentage -lt 100)) { return $true }
    }
  } catch {}
  return $false
}
function Get-VolNote([string]$dl) {
  $n = @()
  if (Test-BitLockerOn $dl) { $n += 'bitlocker=on' }
  try {
    $p = Get-Partition -DriveLetter $dl -ErrorAction Stop | Select-Object -First 1
    if ($p) {
      try {
        $d = Get-Disk -Number $p.DiskNumber -ErrorAction Stop
        if ($d.PartitionStyle -eq 'MBR') {
          $prim = @(Get-Partition -DiskNumber $p.DiskNumber -ErrorAction Stop | Where-Object { $_.Type -eq 'Primary' -or $_.IsActive })
          if ($prim.Count -ge 4) { $n += 'mbr-primary=4' }
        }
        if ($d.IsReadOnly) { $n += 'disk=readonly' }
      } catch {}
    }
  } catch {}
  if ($n.Count -gt 0) { return ('[' + ($n -join ',') + ']') }
  return ''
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
function Test-IsEsp([string]$dl) {
  # EFI 系统分区（ESP）：带盘符时也绝不能当 NVUEFI 卷复用——它只有 100~300MB，
  # 写入 70MB 解锁器会把它撑爆（No space left on device），还可能破坏 Windows 启动。
  if (-not $dl) { return $false }
  try {
    $p = Get-Partition -DriveLetter $dl -ErrorAction Stop | Select-Object -First 1
    if ($p) {
      if ([string]$p.Type -eq 'System') { return $true }
      try { if (([string]$p.GptType) -match 'c12a7328-f81f-11d2-ba4b-00a0c93ec93b') { return $true } } catch {}
    }
  } catch {}
  try {
    $ld = Get-CimInstance Win32_LogicalDisk -Filter ("DeviceID='" + $dl + ":'") -ErrorAction Stop
    if ($ld) {
      $part = Get-CimAssociatedInstance -InputObject $ld -ResultClassName Win32_DiskPartition -ErrorAction Stop | Select-Object -First 1
      if ($part -and ([string]$part.Type -match 'System')) { return $true }
    }
  } catch {}
  return $false
}
function Get-VolSize([string]$dl) {
  try {
    $di = New-Object System.IO.DriveInfo($dl + ':\')
    if ($di.IsReady) { return @{ Size = [int64][math]::Floor($di.TotalSize / 1MB); Free = [int64][math]::Floor($di.AvailableFreeSpace / 1MB) } }
  } catch {}
  return @{ Size = [int64]0; Free = [int64]0 }
}
function Test-PartReady([string]$letter) {
  # 新建/复用卷确认：盘符可访问 + 卷标是 NVUEFI（盘符分配失败落到别的卷时不能误写）+ 实际可写
  try {
    if (-not (Test-Path ($letter + ':\'))) { return $false }
    $lab = ''
    try { $lab = (New-Object System.IO.DriveInfo($letter + ':\')).VolumeLabel } catch {}
    if ($lab -ne 'NVUEFI') { return $false }
    $pf = Join-Path ($letter + ':\') 'nvu_probe.tmp'
    Set-Content -Path $pf -Value 'ok' -Encoding ASCII -Force -ErrorAction Stop
    Remove-Item $pf -Force -ErrorAction SilentlyContinue
    return $true
  } catch { return $false }
}
function Clear-OwnStick([string]$dl) {
  # 预留：旧版曾在复用前就地清理，现改为 Python 在第 4 步（复制新载荷前一刻）清理，
  # 避免第 2/3 步生成载荷失败时把仍可用的旧部署提前清空。此函数保留仅作手动排查参考。
  return 0
}
$sw = [System.Diagnostics.Stopwatch]::StartNew()
$budgetSec = 240
$minMB = 192
try {
  $vols = @(Get-FixedVols)
  # 1) reuse an existing NVUEFI partition (by label prefix, or a small FAT32 volume that already holds our EFI loader)
  $nv = $null
  foreach ($v in $vols) {
    if ($v.FileSystem -eq 'FAT32' -and $v.Label -match '^NVUEFI' -and -not (Test-IsEsp $v.Letter)) { $nv = $v; break }
  }
  if (-not $nv) {
    foreach ($v in $vols) {
      if ($v.FileSystem -eq 'FAT32' -and $v.Size -gt 0 -and $v.Size -lt 2GB -and -not (Test-IsEsp $v.Letter)) {
        # 必须带本工具自己的标记（tx.ini / nvuu-stick.json）：单凭 EFI\BOOT\BOOTX64.EFI
        # 会把带盘符的 ESP 或别的 UEFI 启动盘误认成 NVUEFI 卷（写满即 Errno 28）。
        $isOurs = $false
        try {
          if ((Test-Path ($v.Letter + ':\tx.ini')) -or (Test-Path ($v.Letter + ':\nvuu-stick.json'))) { $isOurs = $true }
        } catch {}
        if ($isOurs) { $nv = $v; break }
      }
    }
  }
  if ($nv) {
    $ids = Resolve-PartIds $nv.Letter
    $sz2 = Get-VolSize $nv.Letter
    Emit 'RESULT' 'REUSE'
    Emit 'LETTER' $nv.Letter
    if ($ids) { if ($ids.Disk) { Emit 'DISKN' $ids.Disk }; if ($ids.Part) { Emit 'PARTN' $ids.Part } }
    if ($nv.Label) { Emit 'LABEL' $nv.Label }
    Emit 'VOL_MB' ([string]$sz2.Size)
    Emit 'FREE_MB' ([string]$sz2.Free)
    Emit 'CLEANED' '0'
    exit 0
  }
  # 1b) an NVUEFI-labelled volume that is not FAT32 (e.g. an interrupted earlier format): format it in place and reuse
  $broken = $null
  foreach ($v in $vols) {
    if ($v.Label -match '^NVUEFI' -and $v.FileSystem -ne 'FAT32') { $broken = $v; break }
  }
  if ($broken) {
    $bl = $broken.Letter
    [void](Run-Dp ("select volume=$bl`r`nformat fs=fat32 quick label=NVUEFI`r`nexit`r`n"))
    Start-Sleep -Milliseconds 800
    $fmtOk = $false
    try {
      if (Test-Path ($bl + ':\')) {
        $pf2 = Join-Path ($bl + ':\') 'nvu_probe.tmp'
        Set-Content -Path $pf2 -Value 'ok' -Encoding ASCII -Force -ErrorAction Stop
        Remove-Item $pf2 -Force -ErrorAction SilentlyContinue
        $fmtOk = $true
      }
    } catch { $fmtOk = $false }
    if ($fmtOk) {
      $ids = Resolve-PartIds $bl
      $sz3 = Get-VolSize $bl
      Emit 'RESULT' 'REUSE'
      Emit 'LETTER' $bl
      if ($ids) { if ($ids.Disk) { Emit 'DISKN' $ids.Disk }; if ($ids.Part) { Emit 'PARTN' $ids.Part } }
      Emit 'REFORMATTED' '1'
      Emit 'LABEL' 'NVUEFI'
      Emit 'VOL_MB' ([string]$sz3.Size)
      Emit 'FREE_MB' ([string]$sz3.Free)
      Emit 'CLEANED' '0'
      exit 0
    }
  }
  $minNeed = [int64]$minMB * 1MB
  $pad = [int64]16 * 1MB
  $errs = @()
  # 2) NTFS fixed volumes with at least $minMB free (512 MB not required: size ladders below shrink further)
  $cands = @()
  $seen = @{}
  $good = @($vols | Where-Object { $_.FileSystem -eq 'NTFS' -and $_.Free -gt ($minNeed + $pad) } | Sort-Object Free -Descending)
  $rest = @($vols | Where-Object { $_.FileSystem -eq 'NTFS' } | Sort-Object Letter)
  foreach ($v in @($good + $rest)) {
    if (-not $seen.ContainsKey($v.Letter)) { $seen[$v.Letter] = $true; $cands += $v.Letter }
  }
  foreach ($L in @('C','D','E','F','G','H','I','J','K','L')) {
    if (-not $seen.ContainsKey($L)) {
      $okp = $false
      try { $okp = Test-Path ($L + ':\') } catch {}
      if ($okp) {
        # skip removable / optical drives and non-NTFS volumes (diskpart shrink needs NTFS)
        try {
          $di2 = New-Object System.IO.DriveInfo($L + ':\')
          if ($di2.IsReady -and $di2.DriveType -ne [System.IO.DriveType]::Fixed) { $okp = $false }
          if ($di2.IsReady -and $di2.DriveFormat -and $di2.DriveFormat -ne 'NTFS') { $okp = $false }
        } catch {}
      }
      if ($okp) { $seen[$L] = $true; $cands += $L }
    }
  }
  foreach ($v in $vols) {
    $errs += ("{0}: {1} free={2:N2}GB size={3:N1}GB [{4}]" -f $v.Letter, $v.FileSystem, ($v.Free / 1GB), ($v.Size / 1GB), $v.Source.Trim(','))
  }
  foreach ($dl in $cands) {
    if ($sw.Elapsed.TotalSeconds -gt $budgetSec) { $errs += ('time budget exceeded (' + $budgetSec + 's): ' + $dl + ' not tried'); break }
    $letter = Get-FreeLetter
    if (-not $letter) { $errs += 'no free drive letter available'; break }
    $freeMB = -1
    try {
      $di = New-Object System.IO.DriveInfo($dl + ':\')
      if ($di.IsReady) { $freeMB = [int64][math]::Floor($di.AvailableFreeSpace / 1MB) }
    } catch {}
    $slotFree = $freeMB
    # ---- Method A: Storage cmdlets (Get-Partition / Resize-Partition / New-Partition / Format-Volume)
    $didShrink = $false
    $np = $null
    $errA = ''
    try {
      $p = Get-Partition -DriveLetter $dl -ErrorAction Stop | Where-Object { $_.Type -eq 'Basic' } | Select-Object -First 1
      if (-not $p) { throw 'no basic partition' }
      $sup = Get-PartitionSupportedSize -DriveLetter $dl -ErrorAction Stop
      $shrinkableMB = [int64][math]::Floor((([int64]$p.Size - [int64]$sup.SizeMin) / 1MB))
      $tryMB = [int][math]::Min($SizeMB, [int]($shrinkableMB - 16))
      if ($tryMB -lt $minMB) { throw ('not enough shrinkable space (shrinkable=' + $shrinkableMB + 'MB, need>=' + ($minMB + 16) + 'MB)') }
      $newSize = [int64]([math]::Floor((([int64]$p.Size - ([int64]$tryMB * 1MB)) / 1MB)) * 1MB)
      if ($newSize -lt [int64]$sup.SizeMin) { $newSize = [int64]$sup.SizeMin }
      $partBytes = [int64]$p.Size - $newSize
      if ($partBytes -lt $minNeed) { throw ('space after shrink too small (' + [math]::Floor($partBytes / 1MB) + 'MB)') }
      Resize-Partition -DriveLetter $dl -Size $newSize -ErrorAction Stop
      $didShrink = $true
      $slotFree = [int64][math]::Floor($partBytes / 1MB)
      $np = New-Partition -DiskNumber $p.DiskNumber -Offset ([int64]$p.Offset + $newSize) -Size $partBytes -DriveLetter $letter -ErrorAction Stop
      Format-Volume -Partition $np -FileSystem FAT32 -NewFileSystemLabel 'NVUEFI' -Confirm:$false -Force -ErrorAction Stop | Out-Null
      if (-not (Wait-Letter $letter 8)) { throw ('new volume ' + $letter + ': not accessible after format') }
      if (-not (Test-PartReady $letter)) { throw ('new volume ' + $letter + ': label/write check failed (drive letter may belong to another volume)') }
      Emit 'RESULT' 'CREATED'
      Emit 'LETTER' ([string]$letter)
      Emit 'DISKN' ([string]$np.DiskNumber)
      Emit 'PARTN' ([string]$np.PartitionNumber)
      Emit 'SRC_LETTER' $dl
      Emit 'SIZE_MB' ([string]$tryMB)
      Emit 'METHOD' 'storage'
      exit 0
    } catch {
      $errA = $_.Exception.Message
      if ($np) { try { Remove-Partition -DiskNumber $np.DiskNumber -PartitionNumber $np.PartitionNumber -Confirm:$false -ErrorAction SilentlyContinue } catch {} }
      if ($didShrink) { try { $mx = (Get-PartitionSupportedSize -DriveLetter $dl).SizeMax; Resize-Partition -DriveLetter $dl -Size $mx -ErrorAction SilentlyContinue } catch {} }
      $slotFree = $freeMB
      Start-Sleep -Milliseconds 300
    }
    # ---- Method B: diskpart with a size ladder (512 -> 448 -> ... -> 192 MB)
    $planB = @()
    foreach ($x in @($SizeMB, 448, 384, 320, 256, 192)) {
      if ($x -lt $minMB -or $x -gt $SizeMB) { continue }
      if ($slotFree -gt 0 -and $x -gt ($slotFree - 8)) { continue }
      if ($planB -notcontains $x) { $planB += $x }
    }
    if ($planB.Count -eq 0) { $planB = @($minMB) }
    $tried = @()
    $createdOk = $false
    foreach ($m in $planB) {
      if ($sw.Elapsed.TotalSeconds -gt $budgetSec) { $tried += ('time budget exceeded (' + $budgetSec + 's)'); break }
      $dpTxt = "select volume=$dl`r`nshrink desired=$m minimum=$m`r`ncreate partition primary size=$m`r`nformat fs=fat32 quick label=NVUEFI`r`nassign letter=$letter`r`nexit`r`n"
      $dpOut = Run-Dp $dpTxt
      if (-not (Wait-Letter $letter 8)) {
        if (Try-MountNewVolume $letter) { Start-Sleep -Milliseconds 500 }
      }
      $okNew = $false
      $okNew = Test-PartReady $letter
      if ($okNew) {
        $ids = Resolve-PartIds $letter
        Emit 'RESULT' 'CREATED'
        Emit 'LETTER' ([string]$letter)
        if ($ids) { if ($ids.Disk) { Emit 'DISKN' $ids.Disk }; if ($ids.Part) { Emit 'PARTN' $ids.Part } }
        Emit 'SRC_LETTER' $dl
        Emit 'SIZE_MB' ([string]$m)
        Emit 'METHOD' 'diskpart'
        $createdOk = $true
        exit 0
      }
      $tried += ("size=${m}MB=" + (Dp-FailedReason $dpOut))
      # rollback any half-created volume on $letter, then give the space back to $dl
      [void](Run-Dp ("select volume=$letter`r`ndelete partition override`r`nexit`r`n"))
      [void](Run-Dp ("select volume=$dl`r`nextend`r`nexit`r`n"))
      Start-Sleep -Milliseconds 400
    }
    if (-not $createdOk) {
      $note = Get-VolNote $dl
      $errs += ("{0}: freeMB={1} storage=[{2}] diskpart=[{3}]{4}" -f $dl, $freeMB, $errA, ($tried -join ' ; '), $note)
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
  $dpx = Join-Path $env:SystemRoot 'System32\diskpart.exe'
  if (-not (Test-Path -LiteralPath $dpx)) { $dpx = 'diskpart.exe' }
  $o = (& $dpx /s $f 2>&1 | Out-String)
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
    exe = _sys_tool("bcdedit.exe")
    try:
        rc, out, err = run_hidden([exe] + list(args), timeout=timeout, enc="mbcs")
    except FileNotFoundError as e:
        raise RuntimeError("无法运行 bcdedit.exe（系统自带的启动配置工具）：" + str(e) +
                           "\n请检查 %SystemRoot%\\System32\\bcdedit.exe 是否被安全软件删除/拦截后重试。")
    return rc, (out or "") + (err or "")


def firmware_probe():
    """探测固件启动环境：UEFI / Legacy(CSM) 以及 {fwbootmgr} 是否可读。

    不能只凭 bcdedit /enum {fwbootmgr} 失败就断言“不是 UEFI”：个别机器上系统是 UEFI
    启动，但 bcdedit 读固件启动变量会失败（安全软件拦截、BCD 存储异常、固件不开放变量等）。
    这里结合注册表 PEFirmwareType（1=Legacy/BIOS，2=UEFI）+ bcdedit 结果分类：
      kind = uefi              {fwbootmgr} 可读且 displayorder 非空，正常 UEFI 启动
             uefi-no-order     {fwbootmgr} 可读，但读不到 displayorder（启动顺序为空/被接管/未同步）
             legacy            PEFirmwareType=1（Legacy/BIOS 启动）且 {fwbootmgr} 不可读
             uefi-bcd-error    PEFirmwareType=2（UEFI 启动）但 {fwbootmgr} 读不出来
             unknown           注册表没有 PEFirmwareType 且 bcdedit 失败，无法判断
    注意：仅看到 {fwbootmgr} 字样还不够，必须真正解析出非空的 displayorder 才放行部署；
    否则会出现“部署时静默降级到兼容模式、重启后仍显示可开核”的假成功。
    """
    pe = None
    try:
        v = reg_get(r"SYSTEM\CurrentControlSet\Control", "PEFirmwareType")
        if v is not None:
            pe = int(v)
    except Exception:
        pe = None
    try:
        rc, out = bcd(["/enum", "{fwbootmgr}"])
    except Exception as e:
        rc, out = -1, str(e)
    raw = (out or "").strip()
    compact = re.sub(r"\s+", " ", raw)
    parsed = parse_fwbootmgr(raw)
    order = parsed.get("order") or []
    if rc == 0 and order:
        kind, ok = "uefi", True
        err = ""
    elif rc == 0:
        kind, ok = "uefi-no-order", False
        err = ("bcdedit 返回成功，但未解析到 displayorder"
               + (f"（原始输出：{compact[:240]}）" if compact else "（bcdedit 无输出）"))
    else:
        ok = False
        err = compact.rstrip("。. ")[:200]
        if pe == 1:
            kind = "legacy"
        elif pe == 2:
            kind = "uefi-bcd-error"
        else:
            kind = "unknown"
    return {"ok": ok, "kind": kind, "pe_type": pe, "bcd_rc": rc, "bcd_error": err,
            "order_count": len(order), "bcd_raw": raw[:4000]}


def fw_has_bootmgr():
    return firmware_probe()["ok"]


def firmware_probe_text(probe):
    """把 firmware_probe() 的结果整理成一行诊断文字（报告 / 日志用）。"""
    probe = probe or {}
    k = probe.get("kind", "unknown")
    pe = probe.get("pe_type")
    pe_s = {1: "1（Legacy/BIOS）", 2: "2（UEFI）"}.get(pe, "未知")
    err = probe.get("bcd_error") or "无输出"
    if k == "uefi":
        return f"UEFI（{{fwbootmgr}} 可读，PEFirmwareType={pe_s}）"
    if k == "uefi-no-order":
        return (f"UEFI，但 {{fwbootmgr}} 读不到启动顺序（displayorder 为空，PEFirmwareType={pe_s}：{err}）")
    if k == "legacy":
        return f"Legacy/BIOS 启动（PEFirmwareType={pe_s}，{{fwbootmgr}} 不可用）"
    if k == "uefi-bcd-error":
        return f"UEFI 启动，但 {{fwbootmgr}} 读取失败（PEFirmwareType={pe_s}：{err}）"
    return f"未知（PEFirmwareType={pe_s}，{{fwbootmgr}} 读取失败：{err}）"


def uefi_requirement_message(probe):
    """启动方式不满足（非 UEFI / 固件启动管理器读不出来）时给用户的可操作说明。"""
    probe = probe or {}
    k = probe.get("kind")
    err = probe.get("bcd_error") or ""
    if k == "legacy":
        return ("当前系统是以 Legacy/BIOS（CSM）方式启动的，未检测到 UEFI 固件启动管理器。\n"
                "解锁器是 UEFI 程序（.efi），只能由 UEFI 固件加载；Legacy/MBR 启动的 Windows 无法直接开核。\n\n"
                "可行的修复是把系统改为 UEFI 启动（操作有风险，请先备份重要数据 / 建还原点）：\n"
                "  ① 开机进 BIOS/UEFI：关闭 CSM（兼容模式），启动模式设为 UEFI Only；\n"
                "  ② 管理员命令行执行：mbr2gpt /validate /disk:N /allowFullOS\n"
                "     校验通过后执行：mbr2gpt /convert /disk:N /allowFullOS\n"
                "     （N 为系统盘编号，可在“磁盘管理”看；无损把 MBR 转 GPT，需系统盘符合转换条件）；\n"
                "  ③ 重启进系统后按 Win+R 运行 msinfo32，确认“BIOS 模式 = UEFI”，再打开本工具开核。\n"
                "若主板不支持 UEFI 或不想转换，本工具无法在此机器上开核。")
    if k == "uefi-no-order":
        return ("系统是以 UEFI 模式启动的，bcdedit 也能读到 {fwbootmgr}，但里面没有启动顺序（displayorder 为空）。"
                + (f"\n（bcdedit 返回：{err}）" if err else "") + "\n"
                "开核依赖在固件启动顺序里注册 NVUEFI-Unlocker（一次性触发或兼容模式置顶）；"
                "启动顺序读不出来时，写入既无法校验也不会可靠生效，继续部署只会得到“显示成功、重启后仍可开核”的假结果，因此已中止。\n"
                "常见原因与处理（按可能性排序）：\n"
                "  ① 第三方引导接管了启动（rEFInd / OpenCore / Clover / GRUB，常见于多系统或黑苹果）：\n"
                "     开机进 BIOS/启动菜单，把 Windows Boot Manager 设为第一启动项后进入系统再重试；不需要的引导项先移除；\n"
                "  ② OEM/品牌机主板锁定或保护启动顺序（Boot Order Lock / 启动项保护 / Fast Boot）：\n"
                "     进 BIOS 关闭 CSM、Fast Boot、启动顺序锁定/保护，保存重启后再试；\n"
                "  ③ BIOS 重置/升级后固件启动变量丢失：\n"
                "     进 BIOS 确认能看到 Windows Boot Manager 启动项，保存一次再进入系统；\n"
                "  ④ 安全软件拦截 bcdedit 访问固件变量：\n"
                "     以管理员身份运行命令提示符执行 bcdedit /enum {fwbootmgr}，确认能看到 displayorder 再重试。\n"
                "仍无法解决时，点程序日志区上方的“导出诊断包”按钮，把生成的 zip 发给作者（内含原始 bcdedit 输出）。")
    if k == "uefi-bcd-error":
        return ("系统是以 UEFI 模式启动的，但读取 UEFI 固件启动管理器（{fwbootmgr}）失败"
                + (f"：{err}" if err else "") + "。\n"
                "常见原因：安全软件/系统策略拦截 bcdedit、BCD 存储异常、或主板固件不开放启动变量。\n"
                "请以管理员身份打开命令提示符执行：bcdedit /enum {fwbootmgr}\n"
                "· 若能看到启动顺序：重试本工具；仍失败请把本提示完整内容发给作者；\n"
                "· 若同样报错：先备份 BCD（bcdedit /export C:" + chr(92) + "bcdbackup），再尝试 sfc /scannow、\n"
                "  检查安全软件拦截；BIOS 里关闭 CSM / 更新主板固件后重试。")
    return ("未检测到 UEFI 固件启动管理器（可能是 Legacy/BIOS 启动、MBR 磁盘，或固件启动变量不可读）。\n"
            "本工具仅支持 UEFI 启动的 Windows 10/11 x64。\n"
            "请按 Win+R 运行 msinfo32 查看“BIOS 模式”：\n"
            "· 若是 Legacy：请进 BIOS 关闭 CSM、改为 UEFI 启动（可先用 mbr2gpt 把系统盘转为 GPT）；\n"
            "· 若是 UEFI：请在管理员命令行运行 bcdedit /enum {fwbootmgr}，把输出反馈给作者。"
            + (f"\n（bcdedit 返回：{err}）" if err else ""))


BOOT_BADGE = {
    "uefi": ("启动模式：UEFI",
             "background:#0f2238; color:#7dd3fc; border:1px solid #1e4a6e;"),
    "uefi-no-order": ("启动模式：UEFI（启动顺序不可读）",
                      "background:#2a1d12; color:#fbbf24; border:1px solid #92400e;"),
    "legacy": ("启动模式：Legacy（传统）",
               "background:#2a1d12; color:#fbbf24; border:1px solid #92400e;"),
    "uefi-bcd-error": ("启动模式：UEFI（固件读取失败）",
                       "background:#2a1d12; color:#fbbf24; border:1px solid #92400e;"),
    "unknown": ("启动模式：未知",
                "background:#1a2233; color:#94a3b8; border:1px solid #334155;"),
}


def boot_mode_badge(probe):
    """头部小徽章：返回 (显示文本, 样式)，直接看出本机是 UEFI 还是传统 Legacy 启动。"""
    k = (probe or {}).get("kind") or "unknown"
    if k not in BOOT_BADGE:
        k = "unknown"
    text, qss = BOOT_BADGE[k]
    return text, qss + " border-radius:10px; padding:3px 10px; font-size:11px; font-weight:600;"


def boot_mode_tip(probe):
    """启动模式徽章的悬停说明：探测详情 + 对开核的影响 / 处理建议。"""
    probe = probe or {}
    k = probe.get("kind") or "unknown"
    if k == "uefi":
        extra = "系统以 UEFI 模式启动，满足解锁器（.efi）的运行前提。"
    elif k == "uefi-no-order":
        extra = ("系统以 UEFI 模式启动，但读不到固件启动顺序（displayorder 为空）：多为第三方引导接管、"
                 "主板锁定启动顺序或固件变量异常。请进 BIOS 确认 Windows Boot Manager 在启动顺序中，"
                 "关闭 CSM / Fast Boot / 启动顺序锁定后重试；仍不行请点“导出诊断包”把 zip 发给作者。")
    elif k == "legacy":
        extra = ("系统以传统 Legacy/BIOS（CSM）方式启动，无法加载 UEFI 解锁器：请进 BIOS 关闭 CSM、"
                 "设为 UEFI Only，并用 mbr2gpt 把系统盘从 MBR 转为 GPT 后再开核。")
    elif k == "uefi-bcd-error":
        extra = ("系统是 UEFI 启动，但读取 {fwbootmgr} 失败（安全软件拦截 / BCD 异常 / 主板固件不开放变量）："
                 "请以管理员运行 bcdedit /enum {fwbootmgr} 排查。")
    else:
        extra = "无法判断启动模式：请按 Win+R 运行 msinfo32 查看“BIOS 模式”。"
    return firmware_probe_text(probe) + "\n" + extra


def load_donate_qr() -> QPixmap:
    """读取随程序分发的收款码图片（assets/donate_qr.png）。"""
    for rel in ("assets/donate_qr.png", "donate_qr.png"):
        p = resource_path(rel)
        try:
            if p.is_file():
                pm = QPixmap(str(p))
                if not pm.isNull():
                    return pm
        except Exception:
            pass
    return QPixmap()


def load_douyin_qr() -> QPixmap:
    """读取随程序分发的抖音号二维码图片（assets/douyin_qr.png，已裁成正方形圆角）。"""
    for rel in ("assets/douyin_qr.png", "douyin_qr.png"):
        p = resource_path(rel)
        try:
            if p.is_file():
                pm = QPixmap(str(p))
                if not pm.isNull():
                    return pm
        except Exception:
            pass
    return QPixmap()


def load_wechat_qr() -> QPixmap:
    """读取随程序分发的作者微信二维码图片（assets/wechat_qr.png，已裁成圆角白底）。"""
    for rel in ("assets/wechat_qr.png", "wechat_qr.png"):
        p = resource_path(rel)
        try:
            if p.is_file():
                pm = QPixmap(str(p))
                if not pm.isNull():
                    return pm
        except Exception:
            pass
    return QPixmap()


def fw_entries():
    rc, out = bcd(["/enum", "firmware"])
    if rc != 0:
        return []
    res = []
    for block in re.split(r"\r?\n\s*\r?\n", out):
        # /enum firmware 里 Windows Boot Manager 的标识符常显示为别名 {bootmgr}（而非 GUID），
        # 不认它的话 fw_boot_order 拿不到它的描述（启动顺序首项会变成空描述）。
        m = re.search(r"(?:identifier|标识符)\s+(\{[0-9a-fA-F-]{36}\}|\{bootmgr\})(?![0-9a-fA-F-])", block, re.I)
        if not m:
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


# ------------------------------------------- one-shot boot trigger (v1.3.7) --
# 旧版把 NVUEFI-Unlocker 放在固件启动顺序第 1 位：每次开机都先运行解锁器，再由它链式
# 加载 Windows Boot Manager（bootmgfw.efi）。这在少数机器上会变成无限重启：
#   · 多 ESP / 残留旧 ESP → 链到错误的 bootmgfw（\BCD 0xc0000003/0xc0000225 等）→ 恢复/重启；
#   · MSI/AMI 等固件在链载 bootmgfw 时 \BCD 0xc0000034（上游 #208）；
#   · 解锁事务后 GOP 重建阶段固件复位（上游 #52/#35/#61）；
#   · winload 阶段 0xc000009a（上游 #146，描述符条数超池）。
# 解锁状态本身是易失的，必须每次开机重放；但"常驻置顶"会把任何一次链载失败放大成循环。
# 新方案：固件项只作"惰性项"留在 BootOrder 末尾，每次开机由 Windows 侧开机自检任务用
# UEFI 的一次性 BootNext（{fwbootmgr} bootsequence）标记"下一次启动先进解锁器"。
# BootNext 被固件消费后自动清除：即使该次解锁器/链载失败导致复位，下一次启动也会
# 直接按 BootOrder 进入 Windows Boot Manager —— 最坏只丢一次解锁，不会无限重启。

REARM_TASK = "NvUnlockTool-RearmBootNext"


def rearm_cmd_path() -> Path:
    """开机自检任务执行的批处理（固定路径，计划任务不依赖盘符）。"""
    return data_dir() / "rearm_bootnext.cmd"


def rearm_cmd_text(guid: str) -> str:
    """生成批处理：把下一次启动标记为一次性进入 NVUEFI-Unlocker（BootNext）。"""
    g = str(guid or "").strip()
    if not re.fullmatch(r"\{[0-9a-fA-F-]{36}\}", g):
        raise ValueError("固件启动项 GUID 格式无效：" + repr(guid))
    lines = [
        "@echo off",
        "rem NvUnlockTool: arm one-shot BootNext so the next start runs the unlocker once.",
        "rem The firmware consumes BootNext automatically: a failed unlocker boot cannot loop.",
        "setlocal",
        f"bcdedit /set {{fwbootmgr}} bootsequence {g} >nul 2>&1",
        "if not errorlevel 1 exit /b 0",
        "rem BootNext failed: the entry may have been dropped from BootOrder -> re-append it (lazy, last) and retry",
        f"bcdedit /set {{fwbootmgr}} displayorder {g} /addlast >nul 2>&1",
        "for /L %%i in (1,1,20) do (",
        f"  bcdedit /set {{fwbootmgr}} bootsequence {g} >nul 2>&1",
        "  if not errorlevel 1 exit /b 0",
        "  ping -n 2 127.0.0.1 >nul",
        ")",
        "exit /b 1",
    ]
    return "\r\n".join(lines) + "\r\n"


def parse_fwbootmgr(text: str) -> dict:
    """解析 bcdedit /enum {fwbootmgr}：displayorder 列表 + 一次性 bootsequence(BootNext)。

    注意：displayorder 里的 Windows Boot Manager 常常直接显示为别名 ``{bootmgr}``（不是 36 位
    GUID），例如 ``displayorder {bootmgr}`` 后面再跟若干 GUID 续行；续行里也可能夹杂 ``{bootmgr}``。
    必须把 ``{bootmgr}`` 等别名也当作启动顺序项（并继续读完后续续行），否则只装了 Windows 的
    机器会被误判成“displayorder 为空”。
    """
    lines = (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    order = []
    bootseq = ""
    i = 0
    while i < len(lines):
        m = re.match(r"^\s*displayorder\s+(\{[^{}\s]+\})\s*$", lines[i], re.I)
        if m:
            order.append(m.group(1).lower())
            i += 1
            while i < len(lines):
                m2 = re.match(r"^\s+(\{[^{}\s]+\})\s*$", lines[i])
                if not m2:
                    break
                order.append(m2.group(1).lower())
                i += 1
            continue
        mb = re.match(r"^\s*bootsequence\s+(\{[^{}\s]+\})\s*$", lines[i], re.I)
        if mb:
            bootseq = mb.group(1).lower()
        i += 1
    return {"order": order, "bootsequence": bootseq}


def _ps_sq(s) -> str:
    return "'" + str(s).replace("'", "''") + "'"


def rearm_task_state() -> str:
    """查询开机自检计划任务状态（Ready/Running/Disabled…）；不存在或查询失败返回空串。"""
    ps = (
        f"$t = Get-ScheduledTask -TaskName {_ps_sq(REARM_TASK)} -ErrorAction Stop;"
        "Write-Output ('{0}|{1}' -f $t.State, $t.TaskPath)"
    )
    try:
        rc, out, err = run_ps_text(ps, timeout=40)
    except Exception:
        return ""
    txt = (out or "").strip()
    return txt.splitlines()[-1].strip() if (rc == 0 and txt) else ""


def rearm_task_ready(bd) -> bool:
    """诊断用：开机自检任务状态为 Ready/Running 视为就绪（空/Disabled/查询失败视为缺失）。"""
    st = str(((bd or {}).get("rearm_task") or "")).split("|")[0].strip().lower()
    return st in ("ready", "running")


def register_rearm_task(guid: str):
    """注册开机自检任务（SYSTEM / AtStartup）：每次进入 Windows 后重新标记下一次启动的
    一次性 BootNext。返回 (ok, detail)。优先 PowerShell ScheduledTasks，失败回退 schtasks.exe。"""
    cmd = rearm_cmd_path()
    try:
        cmd.write_text(rearm_cmd_text(guid), encoding="ascii", newline="")
    except Exception as e:
        return False, f"写入触发脚本失败：{e}"
    ps = (
        "$ErrorActionPreference='Stop';"
        "$act = New-ScheduledTaskAction -Execute " + _ps_sq(_sys_tool("cmd.exe")) + " "
        "-Argument " + _ps_sq(f'/c "{cmd}"') + ";"
        "$trg = New-ScheduledTaskTrigger -AtStartup;"
        "try { $trg.Delay = 'PT15S' } catch {};"
        "$prn = New-ScheduledTaskPrincipal -UserId 'NT AUTHORITY\\SYSTEM' -LogonType ServiceAccount -RunLevel Highest;"
        "$set = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries "
        "-StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 2);"
        f"Register-ScheduledTask -TaskName {_ps_sq(REARM_TASK)} -Action $act -Trigger $trg "
        "-Principal $prn -Settings $set -Force | Out-Null;"
        f"$t = Get-ScheduledTask -TaskName {_ps_sq(REARM_TASK)} -ErrorAction Stop;"
        f"if ($t.State -eq 'Disabled') {{ Enable-ScheduledTask -TaskName {_ps_sq(REARM_TASK)} | Out-Null }}"
    )
    try:
        rc, out, err = run_ps_text(ps, timeout=90)
    except Exception as e:
        rc, out, err = -1, "", str(e)
    if rc == 0 and rearm_task_state():
        return True, "开机自检任务已注册（每次进入 Windows 后自动重新标记下一次启动）"
    # 回退：schtasks.exe（旧版 Windows 或 ScheduledTasks 模块不可用）
    try:
        rc2, out2, err2 = run_hidden(
            [_sys_tool("schtasks.exe"), "/Create", "/TN", REARM_TASK, "/TR", f'cmd.exe /c "{cmd}"',
             "/SC", "ONSTART", "/RU", "SYSTEM", "/RL", "HIGHEST", "/DELAY", "0000:15", "/F"],
            timeout=90, enc="mbcs")
    except Exception as e:
        rc2, out2, err2 = -1, "", str(e)
    if rc2 == 0 and rearm_task_state():
        return True, "开机自检任务已注册（schtasks）"
    detail = re.sub(r"\s+", " ", ((out or "") + " " + (err or "") + " | " + (out2 or "") + " " + (err2 or ""))).strip()
    return False, detail[:400] or "ScheduledTasks/schtasks 均失败"


def unregister_rearm_task():
    """删除开机自检任务与触发脚本。返回 (ok, detail)。"""
    existed = bool(rearm_task_state())
    ok = False
    ps = (
        f"$t = Get-ScheduledTask -TaskName {_ps_sq(REARM_TASK)} -ErrorAction SilentlyContinue;"
        f"if ($t) {{ Unregister-ScheduledTask -TaskName {_ps_sq(REARM_TASK)} -Confirm:$false }};"
        "Write-Output 'OK'"
    )
    try:
        rc, out, err = run_ps_text(ps, timeout=60)
        ok = rc == 0
    except Exception:
        ok = False
    if not ok or rearm_task_state():
        try:
            rc2, _o, _e = run_hidden([_sys_tool("schtasks.exe"), "/Delete", "/TN", REARM_TASK, "/F"], timeout=60, enc="mbcs")
            if rc2 == 0:
                ok = True
        except Exception:
            pass
    try:
        cp = rearm_cmd_path()
        if cp.is_file():
            cp.unlink()
    except Exception:
        pass
    gone = not rearm_task_state()
    if gone and not existed:
        return True, "未发现开机自检任务（可能已删除）"
    return gone, ("已删除开机自检任务" if gone else "开机自检任务删除失败（可能被安全软件保护）")


def set_bootnext(guid: str):
    """写入一次性 BootNext（{fwbootmgr} bootsequence）并读回校验。返回 (ok, detail)。"""
    try:
        rc, out = bcd(["/set", "{fwbootmgr}", "bootsequence", guid])
    except Exception as e:
        return False, str(e)[:200]
    if rc != 0:
        return False, (out or "").strip()[:200] or f"exit {rc}"
    try:
        fw = fw_boot_order()
    except Exception:
        fw = {}
    if fw.get("ok") and (fw.get("bootsequence") or "") == str(guid).lower():
        return True, "bootsequence=" + guid
    return False, "写入后未在 {fwbootmgr} 读到 bootsequence"


def clear_bootnext():
    """清除一次性 BootNext（容错：不存在时忽略）。"""
    try:
        bcd(["/deletevalue", "{fwbootmgr}", "bootsequence"])
    except Exception:
        pass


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

class ProbeWorker(QThread):
    """后台探测启动模式（UEFI / Legacy），避免 bcdedit 卡住界面首帧。"""
    sig_done = Signal(object)

    def run(self):
        try:
            self.sig_done.emit(firmware_probe())
        except Exception:
            self.sig_done.emit({"ok": False, "kind": "unknown", "pe_type": None,
                                "bcd_rc": -1, "bcd_error": ""})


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


def _long_path(p) -> str:
    """Windows 长路径（>260）绕过 MAX_PATH：给绝对路径加 \\\\?\\ 前缀（UNC 用 \\\\?\\UNC\\）。"""
    s = str(p)
    if os.name != "nt":
        return s
    try:
        s = os.path.abspath(s)
    except Exception:
        return s
    if s.startswith("\\\\?\\") or s.startswith("\\\\.\\"):
        return s
    if s.startswith("\\\\"):
        return "\\\\?\\UNC\\" + s.lstrip("\\")
    return "\\\\?\\" + s


def _strip_long(p) -> str:
    """去掉 _long_path 前缀并规范化，便于比较路径。"""
    s = str(p)
    if s.startswith("\\\\?\\UNC\\"):
        s = "\\\\" + s[8:]
    elif s.startswith("\\\\?\\"):
        s = s[4:]
    return os.path.normcase(os.path.abspath(s))


def _rmtree_safe(p):
    """删除目录（失败不抛）：带长路径前缀递归删除，能清掉旧版本残留的深层目录（如预解压的源码树）。"""
    def _del(path):
        try:
            with os.scandir(path) as it:
                entries = list(it)
        except OSError:
            entries = []
        for e in entries:
            sub = os.path.join(path, e.name)
            try:
                is_dir = e.is_dir(follow_symlinks=False)
            except OSError:
                is_dir = False
            if is_dir:
                _del(sub)
            else:
                try:
                    os.unlink(sub)
                except OSError:
                    pass
        try:
            os.rmdir(path)
        except OSError:
            pass

    try:
        _del(_long_path(p))
    except Exception:
        pass


def _copy_unlocker_tree(src, dst):
    """复制 nv-uefi-unlocker 到工作目录（供 make-usbroot.ps1 运行）。

    两类现场坑必须绕开：
      1. nv-uefi-unlocker\\inputs 下若出现子目录（用户/工具预解压出的
         NVIDIA-kernel-module-source-… 源码树，数百 MB、目录层级极深），整个 copytree 会在
         MAX_PATH(260) 处报 [WinError 3]；而 make-usbroot.ps1 只从 inputs 里的压缩包文件
         自行解包，根本不需要预解压树 → inputs 下只复制文件，跳过子目录；
      2. 程序自身所在路径或清理旧工作目录时也可能超长 → 源/目标与删除都带 \\\\?\\ 前缀。
    同时跳过旧的 usbroot 输出目录（避免把上次载荷一起拷进工作目录）。"""
    src_l, dst_l = _long_path(src), _long_path(dst)
    inputs_key = _strip_long(Path(src) / "inputs")

    def _ignore(d, names):
        ign = []
        d_key = _strip_long(d)
        for n in names:
            if n.lower() == "usbroot":
                ign.append(n)
                continue
            if d_key == inputs_key:
                try:
                    if os.path.isdir(os.path.join(d, n)):
                        ign.append(n)
                except OSError:
                    pass
        return ign

    shutil.copytree(src_l, dst_l, ignore=_ignore)


def clean_stick_dir(dst: Path) -> int:
    """清理 NVUEFI 卷根下本工具自己的旧载荷/残留：EFI 目录 + 已知载荷与配置文件名。

    只动本工具会写入的名字（*.bin / tx.ini / gsp-gate.txt / nvuu-stick.json / *.log /
    *.sha256 / SHA256SUMS.txt），其它文件一律不碰，避免误删用户文件。返回删除项数。"""
    n = 0
    try:
        efi = dst / "EFI"
        if efi.is_dir():
            shutil.rmtree(efi)
            n += 1
    except OSError:
        pass
    for pat in ("*.bin", "tx.ini", "gsp-gate.txt", "nvuu-stick.json", "*.log", "*.sha256", "SHA256SUMS.txt"):
        try:
            for fp in dst.glob(pat):
                try:
                    if fp.is_file():
                        fp.unlink()
                        n += 1
                except OSError:
                    pass
        except OSError:
            pass
    return n


def _friendly_deploy_error(e):
    """把部署阶段漏出的系统级异常（典型：FileNotFoundError [WinError 2] 找不到程序）转成可读中文。"""
    if isinstance(e, FileNotFoundError):
        return ("系统找不到指定的程序（[WinError 2] " + str(e).strip() + "）\n"
                "常见原因：系统自带的 PowerShell / bcdedit 等工具被安全软件拦截或系统被精简。\n"
                "处理：检查安全软件是否拦截本程序启动子进程（放行后重试）；"
                "确认 %SystemRoot%\\System32\\WindowsPowerShell\\v1.0\\powershell.exe 存在；仍不行请重启电脑后再试。")
    return str(e)


class DeployWorker(QThread):
    sig_log = Signal(str)
    sig_done = Signal(object)
    sig_err = Signal(str)

    def __init__(self, dev, tpc_unlock=True, auto_run=5, gpc_unlock=False, family="tu10x", families=None,
                 prefer_legacy=False):
        super().__init__()
        self.dev = dev
        self.family = family or ""
        self.families = list(families or [])
        self.tpc_unlock = bool(tpc_unlock)
        self.gpc_unlock = bool(gpc_unlock)
        # Turing（RTX 20 / GTX 16）需要 Windows GSP 前置；RTX 30 / 40 无需强制
        self.gsp = self.family in ("tu10x", "tu11x")
        self.auto_run = auto_run
        # 兼容模式：本机固件不执行一次性 BootNext（不支持，或部署后重启没触发）→ 直接把
        # NVUEFI-Unlocker 置顶（旧版方式：每次开机先运行解锁器再进入 Windows）。
        self.prefer_legacy = bool(prefer_legacy)

    def log(self, s):
        self.sig_log.emit(s)

    def run(self):
        try:
            self.sig_done.emit(self._deploy())
        except Exception as e:
            tb = traceback.format_exc(limit=3)
            msg = _friendly_deploy_error(e)
            self.sig_err.emit(msg + "\n" + tb.splitlines()[-1] if msg else tb)

    def _deploy(self):
        exe = find_ssdiag()
        script = find_make_script()
        if not exe or not script:
            raise RuntimeError("nv-uefi-unlocker 文件夹不完整：需要 ssdiag-*.exe 与 make-usbroot.ps1（请替换为完整的新版本目录）。")
        if not is_admin():
            raise RuntimeError("需要管理员权限，请右键程序 → 以管理员身份运行。")
        probe = firmware_probe()
        self.log("固件启动环境：" + firmware_probe_text(probe))
        if not probe.get("ok"):
            raise RuntimeError(uefi_requirement_message(probe))
        if not self.dev:
            raise RuntimeError("缺少显卡设备 ID，请先完成“检查核心”。")

        # ---- 1. partition
        self.log("▶ [1/5] 准备 NVUEFI 临时启动分区（512 MB FAT32；空间紧张时自动降到 192 MB）...")
        try:
            rc, out, err = run_ps_text(PS_PARTITION, ["-SizeMB", "512"], timeout=600)
        except subprocess.TimeoutExpired:
            raise RuntimeError(
                "创建 NVUEFI 临时启动分区超时（10 分钟未结束）：可能磁盘响应慢或被安全软件拦截。\n"
                "请重启 Windows 后重试；也可手动兜底：Win+X → 磁盘管理 → 对任意有 ≥ 1 GB 空闲的 NTFS 分区右键“压缩卷”输入 512 → "
                "对“未分配”空间右键“新建简单卷”→ 文件系统选 FAT32、卷标填 NVUEFI → 回到本程序点“重新部署（修复启动项）”，程序会自动复用。")
        kv = parse_kv(out)
        res = kv.get("RESULT", "")
        # 复用旧 NVUEFI 分区时若它太小（旧版遗留的小卷，装不下 ~70MB 载荷）→ 自动删除该卷并新建 512 MB 分区替换
        for _rep in range(2):
            if res != "REUSE":
                break
            vol_mb = _to_int(kv.get("VOL_MB"))
            lab_u = (kv.get("LABEL") or "").strip().upper()
            if 0 < vol_mb < 192 and lab_u.startswith("NVUEFI") and kv.get("DISKN") and kv.get("PARTN"):
                old_letter = (kv.get("LETTER") or "").strip()
                old_dl = old_letter if old_letter.endswith(":") else (old_letter + ":")
                self.log(f"    旧 NVUEFI 分区 {old_dl} 仅 {vol_mb} MB（装不了解锁器载荷），正在删除并用新的 512 MB 分区替换...")
                try:
                    _rc_r, out_r, _err_r = run_ps_text(
                        PS_REMOVE_PARTITION,
                        ["-DiskNumber", kv.get("DISKN"), "-PartitionNumber", kv.get("PARTN"), "-Letter", old_dl],
                        timeout=180)
                except Exception as e_r:
                    raise RuntimeError(
                        f"旧 NVUEFI 分区 {old_dl} 只有 {vol_mb} MB，装不了解锁器载荷，而自动删除旧分区失败：{e_r}\n"
                        "请手动处理：Win+X → 磁盘管理 → 右键该分区（卷标 NVUEFI）→“删除卷”，"
                        "然后回到本程序点“重新部署（修复启动项）”，程序会自动新建 512 MB 的 NVUEFI 分区。")
                kvr = parse_kv(out_r)
                if (kvr.get("RESULT") or "").upper() != "REMOVED":
                    raise RuntimeError(
                        f"旧 NVUEFI 分区 {old_dl} 只有 {vol_mb} MB，装不了解锁器载荷；自动删除旧分区未成功"
                        f"（{kvr.get('DETAIL') or kvr.get('RESULT') or '未知原因'}）。\n"
                        "请手动处理：Win+X → 磁盘管理 → 右键该分区（卷标 NVUEFI）→“删除卷”，"
                        "然后回到本程序点“重新部署（修复启动项）”，程序会自动新建 512 MB 的 NVUEFI 分区。")
                try:
                    rc, out, err = run_ps_text(PS_PARTITION, ["-SizeMB", "512"], timeout=600)
                except subprocess.TimeoutExpired:
                    raise RuntimeError(
                        "删除旧小分区后重新创建 NVUEFI 分区超时（10 分钟未结束）。\n"
                        "请重启 Windows 后重试；或在“磁盘管理”确认剩余的未分配空间后重试。")
                kv = parse_kv(out)
                res = kv.get("RESULT", "")
                continue
            break
        if res == "REUSE":
            vol_mb = _to_int(kv.get("VOL_MB"))
            cleaned = _to_int(kv.get("CLEANED"))
            if (kv.get("REFORMATTED") or "").strip() == "1":
                self.log(f"    发现已有 NVUEFI 分区（{kv.get('LETTER')}:）但文件系统不是 FAT32（可能是上次中断遗留），已重新格式化为 FAT32 并复用。")
            else:
                self.log(f"    已存在 NVUEFI 分区（{kv.get('LETTER')}:，磁盘{kv.get('DISKN')} 分区{kv.get('PARTN')}"
                         + (f"，{vol_mb} MB" if vol_mb else "") + "），直接复用。")
            if cleaned:
                self.log(f"    已清理旧 NVUEFI 分区上的残留解锁器文件（{cleaned} 项），腾出空间给新载荷。")
            stick_created = False
        elif res == "CREATED":
            size_txt = (kv.get("SIZE_MB") or "").strip() or "512"
            via = (kv.get("METHOD") or "").strip()
            self.log(f"    已新建分区 {kv.get('LETTER')}:（磁盘{kv.get('DISKN')} 分区{kv.get('PARTN')}），"
                     f"从 {kv.get('SRC_LETTER')}: 尾部压缩 {size_txt} MB" + ("（diskpart 方式）" if via == "diskpart" else "") + "。")
            stick_created = True
        else:
            detail = kv.get("DETAIL") or (out + err).strip()[-1200:]
            raise RuntimeError(partition_failure_message(res, detail))
        raw_letter = (kv.get("LETTER") or "").strip().replace(":", "").upper()
        if len(raw_letter) != 1 or not raw_letter.isalpha():
            raise RuntimeError("创建 NVUEFI 分区后未返回有效盘符（LETTER=" + repr(kv.get("LETTER") or "") + "）。\n"
                               + partition_failure_message("NOLETTER", "RESULT=" + (res or "?") + " LETTER=" + str(kv.get("LETTER") or "") + "; " + str(kv.get("DETAIL") or "")))
        letter = raw_letter + ":"
        dst = Path(letter + "\\")
        if not dst.is_dir():
            # 刚格式化完的卷盘符可能晚几秒才挂载上
            for _i in range(12):
                if dst.is_dir():
                    break
                time.sleep(0.5)
            else:
                raise RuntimeError(
                    f"分区已创建，但新盘符 {letter} 暂时不可访问（盘符分配延迟 / 被安全软件拦截）。\n"
                    "请稍等几秒；或打开“磁盘管理”确认该 FAT32 分区已分配盘符，然后点“重新部署（修复启动项）”（程序会自动复用已有 NVUEFI 分区）。")

        # ---- 2. build usbroot with make-usbroot.ps1
        self.log("▶ [2/5] 调用 nv-uefi-unlocker/make-usbroot.ps1 生成解锁载荷（从本机驱动提取固件，约 20~60 秒）...")
        build = WORK_DIR / "build"
        if build.exists():
            _rmtree_safe(build)
        try:
            _copy_unlocker_tree(UNLOCKER_DIR, build)
        except OSError as e:
            raise RuntimeError(
                "准备解锁器工作目录失败（复制 nv-uefi-unlocker 到 " + str(build) + "）：" + str(e) + "\n"
                "请确认程序目录下的 nv-uefi-unlocker 文件夹完整（含 make-usbroot.ps1 与 inputs），且系统盘有约 300 MB 空闲后重试。\n"
                "若 inputs 里有手工解压出的 NVIDIA-kernel-module-source-… 文件夹，可以删掉它（程序只用 .tar.xz 压缩包，会自动跳过该文件夹），"
                "或确认工作目录 C:\\ProgramData\\NvUnlockTool\\work\\build 未被其它程序占用后重试。")
        for junk in ("usbroot",):
            jp = build / junk
            if jp.exists():
                _rmtree_safe(jp)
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
        except RuntimeError:
            raise
        except Exception as e:
            raise RuntimeError(f"make-usbroot.ps1 启动失败：{e}")
        if timed_out:
            _tl = "\n".join(tail_lines[-8:])
            raise RuntimeError("make-usbroot.ps1 运行超时（15 分钟未结束）。最后几行输出：\n" + _tl
                               + "\n排查建议：\n" + usbroot_failure_advice(_tl))
        usbroot = build / "usbroot"
        if not (usbroot / "tx.ini").is_file():
            tail = "\n".join(tail_lines[-15:]) or out_text[-1200:]
            raise RuntimeError("make-usbroot.ps1 未生成 usbroot 载荷（退出码 %s）。\n%s\n排查建议：\n%s"
                               % (rc, tail, usbroot_failure_advice(tail)))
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
        files = sorted(p for p in usbroot.rglob("*") if p.is_file())
        need_bytes = sum(p.stat().st_size for p in files)
        need_mb = (need_bytes + 1048575) // 1048576
        pad = 6 * 1048576
        if res == "REUSE":
            # 新载荷已生成完毕，复制前一刻再清掉卷上本工具的旧载荷/残留（腾空间；不清用户其它文件）。
            try:
                _cl = clean_stick_dir(dst)
            except Exception:
                _cl = 0
            if _cl:
                self.log(f"    已清理旧 NVUEFI 分区上的残留解锁器文件（{_cl} 项），腾出空间给新载荷。")
        try:
            du = shutil.disk_usage(str(dst))
        except OSError:
            du = None
        if du is not None and du.free < need_bytes + pad:
            free_mb = du.free // 1048576
            total_mb = du.total // 1048576
            if du.total < need_bytes + pad:
                tip = (f"目标卷 {letter} 本身容量太小（总容量 {total_mb} MB，解锁器载荷约需 {need_mb + 6} MB）。\n"
                       f"处理：Win+X → 磁盘管理 → 右键该 {letter} 分区（卷标 NVUEFI）→“删除卷”，"
                       "再回到本程序点“重新部署（修复启动项）”，程序会自动新建 512 MB 的 NVUEFI 分区。")
            else:
                tip = (f"目标卷 {letter} 剩余空间不足（剩余 {free_mb} MB，解锁器载荷约需 {need_mb + 6} MB）："
                       "卷上可能有其它文件或上次中断的残留。\n"
                       f"处理：打开“磁盘管理”→ 右键该 {letter} 分区（卷标 NVUEFI）→“删除卷”，"
                       "再回到本程序点“重新部署（修复启动项）”（程序会自动新建 512 MB 分区）；或手动清空该分区后重试。")
            raise RuntimeError(f"复制解锁器文件到 {letter} 失败：分区空间不足（NO SPACE）。\n" + tip)
        count = 0
        total = len(files)
        for src in files:
            rel = src.relative_to(usbroot)
            target = dst / rel
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, target)
            except OSError as e:
                en = getattr(e, "errno", None)
                wn = getattr(e, "winerror", None)
                low = str(e).lower()
                if en == 28 or wn == 112 or "no space" in low or "disk full" in low:
                    raise RuntimeError(
                        f"复制解锁器文件到 {letter} 失败：分区空间不足（写到 {rel} 时写满，已复制 {count}/{total} 个文件）。\n"
                        f"解锁器载荷约需 {need_mb + 6} MB，该卷放不下——可能它是旧的小 NVUEFI 分区，或卷上有其它文件占用。\n"
                        f"处理：打开“磁盘管理”→ 右键该 {letter} 分区（卷标 NVUEFI）→“删除卷”，"
                        "然后回到本程序点“重新部署（修复启动项）”，程序会自动新建 512 MB 的 NVUEFI 分区。")
                raise RuntimeError(
                    f"复制解锁器文件到 {letter} 失败（{rel}）：{e}\n"
                    f"处理：确认 {letter} 分区不是只读、未被安全软件拦截；也可在“磁盘管理”删除该 NVUEFI 分区后重新部署。")
            count += 1
        if not (dst / "EFI" / "BOOT" / "BOOTX64.EFI").is_file():
            raise RuntimeError("复制后未在分区根目录找到 EFI\\BOOT\\BOOTX64.EFI。")
        self.log(f"    已复制 {count} 个文件（约 {need_mb} MB）。")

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

        # ---- 6. firmware entry: one-shot BootNext (+ rearm task) or compat head mode
        # v1.3.7：不再默认把 NVUEFI-Unlocker 置顶（旧方式在链载失败时会无限重启）。
        # 固件项留在 BootOrder 末尾当“惰性项”；每次进入 Windows 由开机自检任务把它标记为
        # 下一次启动的一次性 BootNext（{fwbootmgr} bootsequence）。固件消费后自动清除，
        # 即使这次解锁器/链载失败导致复位，下一次也会直接进入 Windows Boot Manager。
        # 若本机固件不执行 BootNext（写入失败，或上次部署后重启解锁器根本没运行），
        # 自动改用兼容模式：把启动项置顶（旧版方式），保证重启后确实会运行解锁器。
        mode_txt = "兼容模式：置顶启动" if self.prefer_legacy else "一次性触发，不置顶"
        self.log(f"▶ [5/5] 注册固件启动项 NVUEFI-Unlocker（{mode_txt}）...")
        old = fw_delete_named()
        prev_fw = (load_state() or {}).get("fw_entry_guid") or ""
        if prev_fw and prev_fw not in old:
            # 描述被固件改写时按旧 GUID 兜底删除，避免旧置顶项残留
            rc_old, _o_old = bcd(["/delete", prev_fw, "/f"])
            if rc_old == 0:
                old.append(prev_fw)
        if old:
            self.log("    已清理旧启动项：" + ", ".join(old))
        rc, out = bcd(["/copy", "{bootmgr}", "/d", "NVUEFI-Unlocker"])
        m = re.search(r"\{[0-9a-fA-F-]{36}\}", out)
        if rc != 0 or not m:
            raise RuntimeError("bcdedit /copy {bootmgr} 失败：" + out.strip()[:300])
        guid = m.group(0)
        task_ok = False
        boot_mode = ""
        boot_reason = ""
        legacy = self.prefer_legacy
        try:
            for args2, label in ((["/set", guid, "device", "partition=" + letter], "device"),
                                 (["/set", guid, "path", r"\EFI\BOOT\BOOTX64.EFI"], "path")):
                rc, out = bcd(args2)
                if rc != 0:
                    raise RuntimeError(f"bcdedit /set {label} 失败：" + out.strip()[:300])
            if not legacy:
                rc, out = bcd(["/set", "{fwbootmgr}", "displayorder", guid, "/addlast"])
                if rc != 0:
                    raise RuntimeError("bcdedit displayorder 失败：" + out.strip()[:300])
                self.log(f"    固件启动项：NVUEFI-Unlocker {guid} → partition={letter} \\EFI\\BOOT\\BOOTX64.EFI（追加到启动顺序末尾，不占默认启动位）")
                ok_task, task_detail = register_rearm_task(guid)
                if not ok_task:
                    raise RuntimeError("注册开机自检任务失败（可能被杀毒/安全软件拦截）：" + task_detail)
                task_ok = True
                ok_bn, bn_detail = set_bootnext(guid)
                if ok_bn:
                    boot_mode = "oneshot"
                    self.log("    " + task_detail)
                    self.log("    一次性 BootNext 已写入：本次重启固件先运行解锁器 → 解锁后自动进入 Windows；"
                             "以后每次开机由自检任务重新标记，失败也只影响那一次启动（不会再无限重启）。")
                    try:
                        fwv = fw_boot_order(guid)
                    except Exception:
                        fwv = {}
                    if fwv.get("ok"):
                        _vp, _ve = _fw_entry_state(fwv)
                        if not _ve or _vp < 0:
                            self.log("    ⚠ 回读校验：固件启动顺序里没有刚注册的 NVUEFI-Unlocker"
                                     "（固件可能拒绝或改写了启动项）；重启后若未解锁请重新部署。")
                        bs = fwv.get("bootsequence") or ""
                        if bs and bs != guid.lower():
                            self.log("    ⚠ 回读校验：一次性 BootNext 与刚写入的不一致（" + bs + "）；"
                                     "重启后若未解锁请重新部署。")
                    else:
                        self.log("    ⚠ 回读校验：无法读取固件启动顺序（" + _fw_err_brief(fwv) + "），"
                                 "无法确认启动项与一次性 BootNext 是否真正写入；重启后若未解锁请点“导出诊断包”发给作者。")
                else:
                    # 固件不支持 BootNext：改用兼容模式（置顶启动），并移除无用的自检任务
                    legacy = True
                    boot_reason = "bootnext-unsupported"
                    self.log("    ⚠ 固件不支持一次性 BootNext（" + bn_detail + "）；自动改用兼容模式（置顶启动）。")
            if legacy:
                if not boot_reason:
                    boot_reason = "oneshot-missed"
                    self.log("    ⚠ 上次是一次性触发部署，但重启后解锁器没有运行（loader.log 未更新，"
                             "自检任务与启动项都正常）—— 本机固件没有执行 BootNext；改用兼容模式：把 NVUEFI-Unlocker 置顶。")
                try:
                    unregister_rearm_task()
                except Exception:
                    pass
                task_ok = False
                clear_bootnext()
                rc, out = bcd(["/set", "{fwbootmgr}", "displayorder", guid, "/addfirst"])
                if rc != 0:
                    raise RuntimeError("bcdedit displayorder 失败：" + out.strip()[:300])
                ok_head, head_detail = verify_legacy_head(guid)
                if not ok_head:
                    raise RuntimeError(head_detail)
                boot_mode = "legacy-head"
                self.log(f"    固件启动项：NVUEFI-Unlocker {guid} → partition={letter} \\EFI\\BOOT\\BOOTX64.EFI（已置顶：每次开机先运行解锁器，再链式进入 Windows）")
                self.log("    ✔ 回读校验：" + head_detail)
                self.log("    兼容模式说明：与旧版一致，每次开机都会先运行解锁器；若解锁器链载 Windows 失败可能反复重启，"
                         "可进 BIOS 把 Windows Boot Manager 调回第一位，或进系统后点“还原”。")
        except Exception:
            if task_ok:
                try:
                    unregister_rearm_task()
                except Exception:
                    pass
            try:
                bcd(["/delete", guid, "/f"])
            except Exception:
                pass
            raise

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
            "boot_mode": boot_mode,
            "boot_mode_reason": boot_reason,
            "rearm_task": REARM_TASK if boot_mode == "oneshot" else "",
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

        # 0) one-shot boot trigger: rearm task + pending BootNext
        self.log("▶ 移除开机触发任务与一次性启动标记 ...")
        try:
            _ok_task, task_msg = unregister_rearm_task()
            self.log("    " + task_msg)
        except Exception as e:
            self.log("    开机触发任务清理跳过：" + str(e))
        try:
            clear_bootnext()
        except Exception:
            pass
        summary.append("开机触发任务已清理")

        # 1) firmware entries
        self.log("▶ [1/4] 移除固件启动项 NVUEFI-Unlocker ...")
        deleted = fw_delete_named()
        old_guid = st.get("fw_entry_guid") or ""
        if old_guid and old_guid not in deleted:
            rc_del, _o_del = bcd(["/delete", old_guid, "/f"])
            if rc_del == 0:
                deleted.append(old_guid)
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
QPushButton#donate { background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #fde047, stop:0.45 #f59e0b, stop:1 #fb923c); color: #1a1205; border: 2px solid #fef08a; border-radius: 11px; padding: 9px 12px; font-size: 14px; font-weight: 900; }
QPushButton#donate:hover { background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #fef9c3, stop:0.45 #fbbf24, stop:1 #fdba74); border-color: #ffffff; }
QPushButton#donate:pressed { background: #d97706; border-color: #fcd34d; }
QPushButton#update { background: #16233a; color: #93c5fd; border: 1px solid #2a3b59; border-radius: 8px; padding: 6px 10px; font-size: 12px; font-weight: 600; }
QPushButton#update:hover { background: #1c2c47; border-color: #3b82f6; color: #bfdbfe; }
QPushButton#update:pressed { background: #12203a; }
QPushButton#updateHot { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #3b82f6, stop:1 #2563eb); color: #ffffff; border: 1px solid #93c5fd; border-radius: 8px; padding: 6px 10px; font-size: 12px; font-weight: 800; }
QPushButton#updateHot:hover { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #60a5fa, stop:1 #3b82f6); border-color: #bfdbfe; }
QPushButton#updateHot:pressed { background: #1d4ed8; }
QPushButton#updateBan { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #dc2626, stop:1 #b91c1c); color: #ffffff; border: 1px solid #fca5a5; border-radius: 8px; padding: 6px 10px; font-size: 12px; font-weight: 800; }
QPushButton#updateBan:hover { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #ef4444, stop:1 #dc2626); border-color: #fecaca; }
QPushButton#updateBan:pressed { background: #991b1b; }
QPushButton#contact { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0e7490, stop:1 #0284c7); color: #ffffff; border: 1px solid #67e8f9; border-radius: 8px; padding: 6px 10px; font-size: 12px; font-weight: 700; }
QPushButton#contact:hover { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0891b2, stop:1 #0ea5e9); border-color: #cffafe; }
QPushButton#contact:pressed { background: #155e75; }
QLabel#bootmode { border-radius: 10px; padding: 3px 10px; font-size: 11px; font-weight: 600; }
QPlainTextEdit#log { background: #070d18; color: #9fb3cc; border: 1px solid #1b2a42; border-radius: 10px; font-family: Consolas, "Courier New", monospace; font-size: 12px; padding: 5px; }
QProgressBar#busy { background: #101c31; border: none; border-radius: 2px; }
QProgressBar#busy::chunk { background: #3b82f6; border-radius: 2px; }
QScrollBar:vertical { background: #0b1220; width: 8px; border-radius: 4px; }
QScrollBar::handle:vertical { background: #2b3d5c; border-radius: 4px; min-height: 24px; }
QFrame#authorcard { background: #111c30; border: 1px solid #1e2d47; border-radius: 12px; }
QLabel#atitle { color: #f8fafc; font-size: 15px; font-weight: 700; }
QLabel#acap { color: #8aa0bd; font-size: 11px; font-weight: 700; letter-spacing: 1px; }
QLabel#asub { color: #8296b4; font-size: 11px; }
QLabel#dyid { color: #f1f5f9; font-size: 13px; font-weight: 700; }
QPushButton#linkbtn { background: #16233a; color: #bfdbfe; border: 1px solid #2a3b59; border-radius: 8px; padding: 5px 10px; font-size: 12px; font-weight: 600; }
QPushButton#linkbtn:hover { background: #1c2c47; border-color: #3b82f6; color: #ffffff; }
QPushButton#linkbtn:pressed { background: #12203a; }
"""

CELL_STYLES = {
    "ON": "background:#0f261c; border:1px solid #1f8a53; color:#86efac;",
    # Turing（GTX 16 / RTX 20）的 OFF：被熔丝关闭但健康，开核时可开核并点亮（tpc_unlock = all-off）
    "OFF": "background:#4a2c0a; border:1px solid #f59e0b; color:#fde68a; font-size:11px;",
    # 非 Turing 家族（RTX 30/40）的 OFF：出厂熔丝屏蔽，本家族不可开核，用虚线与可开核的琥珀色区分
    "OFF_FIX": "background:#33241a; border:1px dashed #b45309; color:#e2c08c; font-size:11px;",
    # DEF/CP 映射不可读的行：OFF 无法判定是否健康，单独用灰蓝虚线，同样归为不可开核
    "OFF_UNK": "background:#242b38; border:1px dashed #64748b; color:#cbd5e1; font-size:11px;",
    "DEF": "background:#4c1414; border:1px solid #ef4444; color:#fecaca;",
    "REC": "background:#3b2f4a; border:1px solid #a78bfa; color:#ddd6fe;",
    "UNK": "background:#1c2637; border:1px solid #475569; color:#94a3b8;",
}
CELL_TEXT = {"ON": "ON", "OFF": "OFF·可开核", "OFF_FIX": "OFF·不可开核", "OFF_UNK": "OFF·不可开核",
             "DEF": "DEF", "REC": "REC", "UNK": "??"}
CELL_TIP = {"ON": "已启用 · 2 SM", "OFF": "被熔丝关闭 · 可开核（开核后点亮）",
            "OFF_FIX": "出厂熔丝屏蔽 · 不可开核（本家族不回收 TPC）",
            "OFF_UNK": "DEF/CP 映射不可读 · 不可开核（无法判定是否健康）",
            "DEF": "缺陷位 · 受保护", "REC": "RECONF 屏蔽", "UNK": "未知"}


def matrix_cell_view(d, row, ci, tok):
    """矩阵单元格显示键与 tooltip。

    OFF 分三态：
      · OFF（Turing，GTX 16 / RTX 20）—— 被熔丝关闭但健康，开核时可开核（tpc_unlock = all-off 点亮）；
      · OFF_FIX（RTX 30 / 40，上游不写 tpc_unlock / gpc_unlock）—— 出厂屏蔽，本家族不回收，不可开核；
      · OFF_UNK（DEF/CP 映射不可读行）—— 无法判定是否健康，不可开核。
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
        tip = f"{name}.TPC{ci} · DEF/CP 映射不可读 · 不可开核（无法判定是否健康）"
    elif row.get("gpc_disabled"):
        tip = f"{name}.TPC{ci} · 整组 GPC 关闭（GPC disabled）"
        tip += " · 可开核（gpc_unlock = all-off 两段式）" if tpc_ok else " · 不可开核（出厂屏蔽，本家族不回收 TPC）"
    elif shown == "OFF_FIX":
        tip = f"{name}.TPC{ci} · 出厂熔丝屏蔽 · 不可开核（{series} 不回收 TPC，核心数保持出厂规格）"
    elif shown == "OFF":
        tip = f"{name}.TPC{ci} · 被熔丝关闭 · 可开核（开核后由 tpc_unlock 点亮）"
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
        self.setWindowTitle(f"{APP_NAME} v{APP_VER} · 作者 {APP_AUTHOR}")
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
        self.boot_probe = {}
        self._probe_thr = None
        self._pending_update = None
        self._force_update_active = False
        self._auto_upd_running = False
        self._upd_bridge = _UpdateSignal(self)
        self._upd_bridge.checked.connect(self._on_auto_update_checked)
        self._tick = QTimer(self)
        self._tick.setInterval(1000)
        self._tick.timeout.connect(self._on_tick)
        self._build_ui()
        self._refresh_static()
        QTimer.singleShot(80, self.refresh_boot_mode)
        QTimer.singleShot(250, self.do_check)
        QTimer.singleShot(1200, self._startup_tasks)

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
        trow = QHBoxLayout()
        trow.setSpacing(8)
        t = QLabel(APP_NAME, objectName="title")
        trow.addWidget(t, 0, Qt.AlignBottom)
        self.lbl_author = QLabel(f"作者 {APP_AUTHOR}", objectName="author")
        self.lbl_author.setStyleSheet(
            "background:#16233a; color:#93c5fd; border:1px solid #26364f; border-radius:9px;"
            " padding:2px 9px; font-size:12px; font-weight:600;")
        self.lbl_author.setToolTip(
            f"本工具由 {APP_AUTHOR} 开发维护 · GitHub / Gitee：{APP_AUTHOR}\n"
            "反馈问题时请附上「导出诊断包」生成的 zip")
        trow.addWidget(self.lbl_author, 0, Qt.AlignBottom)
        left.addLayout(trow)
        self.lbl_sub = QLabel("支持 GTX 16 · RTX 20 / 30 / 40 系列 · 核心检查 / 开核 / 还原", objectName="subtitle")
        left.addWidget(self.lbl_sub)
        h.addLayout(left)
        h.addStretch(1)
        self.lbl_boot = QLabel("启动模式：检测中…", objectName="bootmode")
        self.lbl_boot.setStyleSheet("background:#16233a; color:#94a3b8; border:1px solid #26364f; border-radius:10px; padding:3px 10px; font-size:11px; font-weight:600;")
        self.lbl_boot.setToolTip("正在检测本机启动模式（UEFI / 传统 Legacy）…")
        h.addWidget(self.lbl_boot, 0, Qt.AlignVCenter)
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

        # 主体：左侧主内容列 + 右侧常驻「关注作者」卡片（抖音二维码直接贴出，无需点击）
        body = QHBoxLayout()
        body.setSpacing(12)
        col = QVBoxLayout()
        col.setSpacing(8)
        self._col = col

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
        col.addWidget(self.perf_card)

        # metric cards
        cards = QHBoxLayout()
        cards.setSpacing(10)
        self.card_tpc = self._mk_card("已激活 TPC", "-- / --", "每 TPC = 2 SM")
        self.card_sm = self._mk_card("已激活 SM / CUDA 核心", "-- / --", "Turing 64 CUDA/SM · Ampere/Ada 128 CUDA/SM")
        self.card_plm = self._mk_card("PLM 门", "--", "读取 8 个 PLM 门状态")
        self.card_ver = self._mk_card("解锁判定（FEAT 覆盖）", "--", "SS / Quadro 覆盖状态")
        for c in (self.card_tpc, self.card_sm, self.card_plm, self.card_ver):
            cards.addWidget(c[0], 1)
        col.addLayout(cards)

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
        col.addWidget(mcard)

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
        col.addWidget(self.ccard)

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
        col.addWidget(dcard)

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
        col.addLayout(bh)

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
        self.btn_export.setToolTip("导出完整文本诊断报告（含原始 ssdiag 输出）")
        self.btn_export.clicked.connect(self.export_report)
        self.btn_diagpkg = QPushButton("导出诊断包")
        self.btn_diagpkg.setObjectName("mini")
        self.btn_diagpkg.setToolTip("一键打包完整排查资料（zip）：诊断报告、原始 bcdedit 输出、部署记录、卷与 loader.log")
        self.btn_diagpkg.clicked.connect(self.export_diag_bundle)
        self.btn_log = QPushButton("展开 ▾")
        self.btn_log.setObjectName("mini")
        self.btn_log.clicked.connect(self.toggle_log)
        lh.addWidget(self.btn_copy)
        lh.addWidget(self.btn_export)
        lh.addWidget(self.btn_diagpkg)
        lh.addWidget(self.btn_log)
        col.addLayout(lh)
        self.log = QPlainTextEdit(objectName="log")
        self.log.setReadOnly(True)
        self.log.setFixedHeight(56)
        self.log.setPlainText("就绪。")
        col.addWidget(self.log)

        # footer（分两行，可换行，避免长路径撑宽窗口）
        ft = QVBoxLayout()
        ft.setSpacing(1)
        self.lbl_foot = QLabel("", objectName="subtitle")
        self.lbl_foot.setWordWrap(True)
        self.lbl_foot.setTextInteractionFlags(Qt.TextSelectableByMouse)
        ft.addWidget(self.lbl_foot)
        frow = QHBoxLayout()
        frow.setSpacing(10)
        self.lbl_foot2 = QLabel("开核会修改驱动注册表、磁盘分区与固件启动项，请先阅读说明", objectName="subtitle")
        self.lbl_foot2.setWordWrap(True)
        frow.addWidget(self.lbl_foot2, 1)
        ft.addLayout(frow)
        col.addLayout(ft)

        body.addLayout(col, 1)
        body.addWidget(self._build_author_card(), 0, Qt.AlignTop)
        outer.addLayout(body)
        outer.addStretch(1)

    def _build_author_card(self):
        """右侧常驻「关注作者」卡片：抖音号二维码直接展示（始终可见，无需点击），并提供 GitHub / Gitee 主页入口。"""
        card = QFrame(objectName="authorcard")
        card.setFixedWidth(204)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(5)

        ttl = QLabel(f"关注作者 {APP_AUTHOR}", objectName="atitle")
        ttl.setAlignment(Qt.AlignCenter)
        lay.addWidget(ttl)
        sub = QLabel("教程 · 更新动态 · 问题反馈", objectName="asub")
        sub.setAlignment(Qt.AlignCenter)
        lay.addWidget(sub)
        lay.addSpacing(4)

        # 抖音号二维码：直接贴出来，不需要像打赏那样点按钮才看到
        self.lbl_douyin_qr = QLabel(objectName="douyinQR")
        self.lbl_douyin_qr.setAlignment(Qt.AlignCenter)
        self.lbl_douyin_qr.setFixedSize(172, 172)
        self.douyin_qr = load_douyin_qr()
        self.has_douyin_qr = not self.douyin_qr.isNull()
        if self.has_douyin_qr:
            self.lbl_douyin_qr.setPixmap(
                self.douyin_qr.scaled(172, 172, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        else:
            self.lbl_douyin_qr.setText("抖音二维码缺失")
            self.lbl_douyin_qr.setStyleSheet("background:#313a3e; color:#94a3b8; border-radius:10px; font-size:12px;")
        self.lbl_douyin_qr.setToolTip("打开抖音 App 扫一扫，关注作者抖音号")
        lay.addWidget(self.lbl_douyin_qr, 0, Qt.AlignHCenter)

        dy = QLabel(f"抖音号：{AUTHOR_DOUYIN_ID}", objectName="dyid")
        dy.setAlignment(Qt.AlignCenter)
        dy.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(dy)
        hint = QLabel("打开抖音 App 扫一扫关注", objectName="asub")
        hint.setAlignment(Qt.AlignCenter)
        lay.addWidget(hint)

        lay.addSpacing(4)
        line = QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet("background:#1e2d47; border:none;")
        lay.addWidget(line)
        lay.addSpacing(2)

        cap = QLabel("访问作者主页", objectName="acap")
        cap.setAlignment(Qt.AlignCenter)
        lay.addWidget(cap)
        self.btn_github = QPushButton("GitHub 主页")
        self.btn_github.setObjectName("linkbtn")
        self.btn_github.setCursor(Qt.PointingHandCursor)
        self.btn_github.setToolTip(AUTHOR_GITHUB_URL)
        self.btn_github.clicked.connect(lambda: self._open_author_url(AUTHOR_GITHUB_URL))
        lay.addWidget(self.btn_github)
        self.btn_gitee = QPushButton("Gitee 主页")
        self.btn_gitee.setObjectName("linkbtn")
        self.btn_gitee.setCursor(Qt.PointingHandCursor)
        self.btn_gitee.setToolTip(AUTHOR_GITEE_URL)
        self.btn_gitee.clicked.connect(lambda: self._open_author_url(AUTHOR_GITEE_URL))
        lay.addWidget(self.btn_gitee)

        # 联系作者（弹出作者微信二维码）与 检查更新（从页脚移入侧栏）
        lay.addSpacing(2)
        self.btn_contact = QPushButton("联系作者")
        self.btn_contact.setObjectName("contact")
        self.btn_contact.setCursor(Qt.PointingHandCursor)
        self.btn_contact.setToolTip("遇到使用问题或建议？点开扫码添加作者微信")
        self.btn_contact.clicked.connect(self.open_contact)
        lay.addWidget(self.btn_contact)
        self.btn_update = QPushButton("检查更新")
        self.btn_update.setObjectName("update")
        self.btn_update.setCursor(Qt.PointingHandCursor)
        self.btn_update.setToolTip(f"当前版本 v{APP_VER}：检查 GitHub / Gitee 上的最新正式版，"
                                   "可在软件内直接下载、校验并更新（启动时自动检查一次）")
        self.btn_update.clicked.connect(self.open_update)
        lay.addWidget(self.btn_update)

        # 打赏作者：从页脚移入侧栏，常驻高亮显示
        lay.addSpacing(5)
        line2 = QFrame()
        line2.setFixedHeight(1)
        line2.setStyleSheet("background:#2b3a24; border:none;")
        lay.addWidget(line2)
        lay.addSpacing(3)
        dcap = QLabel("喜欢这个工具？请作者喝杯咖啡", objectName="acap")
        dcap.setAlignment(Qt.AlignCenter)
        lay.addWidget(dcap)
        self.btn_donate = QPushButton("♥ 打赏作者")
        self.btn_donate.setObjectName("donate")
        self.btn_donate.setCursor(Qt.PointingHandCursor)
        self.btn_donate.setToolTip("如果这个工具帮到了你，可以请作者喝杯咖啡（微信扫码，完全自愿）")
        self.btn_donate.clicked.connect(self.open_donate)
        lay.addWidget(self.btn_donate)
        return card

    def _open_author_url(self, url):
        """用系统默认浏览器打开作者主页；打不开时弹窗给出可手动复制的地址。"""
        try:
            ok = bool(webbrowser.open(url))
        except Exception:
            ok = False
        if not ok:
            try:
                QMessageBox.information(self, "访问作者主页", "未能自动打开浏览器，请手动访问：\n" + url)
            except Exception:
                pass
        return ok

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
            col = getattr(self, "_col", None)
            if dense and ultra:
                if col is not None:
                    col.setSpacing(4)
                self._outer.setSpacing(4)
                self._outer.setContentsMargins(22, 4, 22, 4)
            elif dense:
                if col is not None:
                    col.setSpacing(5)
                self._outer.setSpacing(5)
                self._outer.setContentsMargins(22, 6, 22, 6)
            else:
                if col is not None:
                    col.setSpacing(8)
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
            self.grid.setVerticalSpacing(2 if nrows > 9 else (4 if (nrows > 6 or (dc and nrows >= 6)) else 5))
            self._set_dense(nrows > 9 or (dc and nrows >= 6))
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
        unk_off = 0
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
                elif shown == "OFF_UNK":
                    unk_off += 1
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
        if reclaim_off:
            note += " · OFF·可开核＝开核后点亮"
        if fixed_off:
            note += " · OFF·不可开核＝出厂屏蔽"
        elif unk_off and not reclaim_off:
            note += " · OFF·不可开核＝映射不可读"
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

    def export_diag_bundle(self):
        """一键导出诊断包 zip（报告 + 原始 bcdedit 输出 + state + 卷/loader.log），方便用户发给作者排查。"""
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        dflt = WORK_DIR / f"NvUnlockTool_diag_{ts}.zip"
        desk = Path.home() / "Desktop"
        path = (desk / dflt.name) if desk.is_dir() else dflt
        try:
            fn, _f = QFileDialog.getSaveFileName(self, "导出诊断包", str(path), "诊断包 (*.zip)")
        except Exception:
            fn = str(path)
        if not fn:
            return
        if not fn.lower().endswith(".zip"):
            fn += ".zip"
        try:
            txt = self.build_report(include_raw=True)
            p, n = write_diag_bundle(fn, report_text=txt,
                                     boot_diag=getattr(self, "boot_diag", None),
                                     deploy_info=getattr(self, "deploy_info", None))
            sz = os.path.getsize(str(p))
            self.logline(f"诊断包已导出：{p}（{n} 个文件，{sz} 字节）；请把整个 zip 发给作者。")
            QMessageBox.information(self, "诊断包已导出",
                                    f"已生成诊断包：\n{p}\n\n共 {n} 个文件（{sz} 字节）。\n"
                                    "排查时请把整个 zip 原样发给作者；包内含显卡/主板型号、Windows 版本与启动配置输出，不含密码。")
        except Exception as e:
            QMessageBox.warning(self, "导出失败", str(e))

    def build_report(self, include_raw=False):
        d = self.d or {}
        L = []
        ap = L.append
        ap("=" * 68)
        ap(f" {APP_NAME} (NvUnlockTool) v{APP_VER} · 作者 {APP_AUTHOR} — 诊断报告")
        ap(f" 生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        try:
            ap(f" 系统：{platform.platform()}")
        except Exception:
            pass
        ap(f" 组件：{pkg_info()}")
        try:
            ap(" 固件启动：" + firmware_probe_text(firmware_probe()))
        except Exception:
            pass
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
                            _shown, _tip = matrix_cell_view(d, r, i, r["cells"][i])
                            parts.append(f"[{CELL_TEXT.get(_shown, '??'):^4}]")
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
            s = (f"已部署（本工具）：{str(di.get('deployed_at', '')).replace('T', ' ')} · 启动项 {di.get('guid', '')}"
                 f" · 分区 {(di.get('letter') or '?')}")
            fw = ((getattr(self, "boot_diag", None) or {}).get("fw") or {})
            if fw.get("ok"):
                pos, exists = _fw_entry_state(fw)
                if not exists:
                    s += " · ⚠ 固件中已无此启动项（请重新部署）"
                elif pos < 0:
                    s += " · ⚠ 启动项已掉出启动顺序（请重新部署）"
            elif fw.get("error"):
                s += " · ⚠ 固件启动顺序读取失败（请导出诊断包）"
            if di.get("legacy_boot"):
                if di.get("compat_boot"):
                    why = "一次性 BootNext 未生效" if di.get("boot_mode_reason") == "oneshot-missed" else "固件不支持 BootNext"
                    s += f" · 兼容模式（{why}，置顶启动）"
                else:
                    s += " · ⚠ 旧版置顶方式，建议重新部署（防启动循环）"
            return s
        if m == "manual":
            lt = f" · 分区 {di.get('letter')}" if di.get("letter") else ""
            return f"已部署（手工或其它方式）：启动项 {di.get('guid', '')}{lt}"
        if m == "partition":
            return f"检测到 NVUEFI 分区 {di.get('letter')}，但未找到开机启动项"
        return "尚未部署开核（开机不会自动开核）"

    def refresh_boot_mode(self):
        """后台探测本机启动模式（UEFI / Legacy），完成后更新头部徽章。"""
        try:
            th = self._probe_thr
            if th is not None and th.isRunning():
                return
        except Exception:
            pass
        self._probe_thr = ProbeWorker()
        self._probe_thr.sig_done.connect(self._on_boot_probe)
        self._probe_thr.start()

    def closeEvent(self, ev):
        try:
            th = getattr(self, "_probe_thr", None)
            if th is not None and th.isRunning():
                th.wait(1500)
        except Exception:
            pass
        super().closeEvent(ev)

    def _on_boot_probe(self, probe):
        self.boot_probe = probe or {}
        text, qss = boot_mode_badge(self.boot_probe)
        try:
            self.lbl_boot.setText(text)
            self.lbl_boot.setStyleSheet(qss)
            self.lbl_boot.setToolTip(boot_mode_tip(self.boot_probe))
            self.logline("本机启动模式：" + firmware_probe_text(self.boot_probe))
        except Exception:
            pass
        QTimer.singleShot(0, self._fit_window_height)

    def open_donate(self):
        try:
            dlg = DonateDialog(self)
            dlg.exec()
        except Exception as e:
            QMessageBox.information(self, "打赏作者", "收款码打开失败：" + str(e))

    def open_contact(self):
        try:
            dlg = ContactDialog(self)
            dlg.exec()
        except Exception as e:
            QMessageBox.information(self, "联系作者", "微信二维码打开失败：" + str(e))

    # ---------- in-app update
    def _startup_tasks(self):
        """启动后台任务：读取上次更新结果、清理残留临时目录、静默检查新版本。"""
        try:
            res = consume_update_result()
            if res:
                if res.upper().startswith("OK"):
                    self.logline(f"✔ 已通过软件内更新升级到 v{APP_VER}。")
                elif res.upper().startswith("FAIL"):
                    msg = res[4:].strip()
                    self.logline("⚠ 上次软件内更新未完成：" + msg)
                    QMessageBox.warning(
                        self, "更新未完成",
                        "上次软件内更新没有完成：\n" + (msg or "未知错误") +
                        "\n\n当前仍是更新前的版本。请重新点右下角「检查更新」重试，"
                        "或到 GitHub / Gitee 的 Release 页面手动下载最新版压缩包。")
        except Exception:
            pass
        try:
            threading.Thread(target=cleanup_old_updates, daemon=True, name="nv-upd-clean").start()
        except Exception:
            pass
        try:
            if not os.environ.get("NVTOOL_NO_UPDATE_CHECK"):
                self.auto_check_update()
        except Exception:
            pass

    def auto_check_update(self):
        """静默检查新版本（后台线程，不阻塞界面；仅发现新版本时高亮更新按钮）。"""
        if os.environ.get("NVTOOL_NO_UPDATE_CHECK"):
            return
        if self._auto_upd_running:
            return
        self._auto_upd_running = True
        br = self._upd_bridge

        def _work():
            try:
                res = check_latest_release(APP_VER, timeout=8.0)
            except Exception as e:
                res = {"ok": False, "has_update": False, "latest": None, "error": str(e)}
            try:
                br.checked.emit(res)
            except Exception:
                pass
        try:
            threading.Thread(target=_work, daemon=True, name="nv-check-update").start()
        except Exception:
            self._auto_upd_running = False

    def _on_auto_update_checked(self, res):
        self._auto_upd_running = False
        try:
            if not res or not res.get("ok") or not res.get("has_update"):
                return
            info = res.get("latest") or {}
            ver = info.get("version") or ""
            if not ver or not is_newer_version(ver, APP_VER):
                return
            self._pending_update = info
            if res.get("deprecated"):
                # 当前版本已被作者强制停用：红色徽章 + 日志 + 直接弹出不可关闭的更新窗口
                self._force_update_active = True
                self._set_update_badge(ver, forced=True)
                self.logline(
                    f"⛔ 当前版本 v{APP_VER} 已被作者停用，必须更新到 v{ver} 后才能继续使用。")
                QTimer.singleShot(0, self._open_forced_update)
                return
            self._set_update_badge(ver)
            self.logline(f"发现新版本 v{ver}（当前 v{APP_VER}）：点右下角「↑ 发现新版 v{ver}」可在软件内直接更新。")
        except Exception:
            pass

    def _set_update_badge(self, ver, forced=False):
        try:
            if forced:
                self.btn_update.setObjectName("updateBan")
                self.btn_update.setText(f"⛔ v{APP_VER} 已停用，点此更新")
                self.btn_update.setToolTip(
                    f"当前版本 v{APP_VER} 已被作者停用，必须更新到 v{ver} 后才能继续使用。\n"
                    "点此立即更新（下载后自动校验 SHA-256，更新完自动重启）。")
            else:
                self.btn_update.setObjectName("updateHot")
                self.btn_update.setText(f"↑ 发现新版 v{ver}")
                self.btn_update.setToolTip(
                    f"发现新版本 v{ver}（当前 v{APP_VER}）\n点此查看更新内容并在软件内一键更新"
                    "（下载后自动校验 SHA-256，更新完自动重启）。")
            self.btn_update.style().unpolish(self.btn_update)
            self.btn_update.style().polish(self.btn_update)
            self.btn_update.update()
        except Exception:
            pass

    def _open_forced_update(self):
        """自动弹出的强制更新窗口：只能更新或退出，不能继续使用旧版。"""
        try:
            dlg = UpdateDialog(self, current=APP_VER, forced=True)
            dlg.exec()
        except Exception as e:
            QMessageBox.warning(self, "此版本已停用",
                                "当前版本 v" + APP_VER + " 已被作者停用，必须更新后才能继续使用。\n\n"
                                "打开更新窗口失败：" + str(e) +
                                "\n请到 Gitee / GitHub 的 Release 页面手动下载最新版。")
        QApplication.quit()

    def open_update(self):
        try:
            dlg = UpdateDialog(self, current=APP_VER, forced=bool(getattr(self, "_force_update_active", False)))
            dlg.exec()
            if dlg.forced:
                QApplication.quit()
        except Exception as e:
            QMessageBox.information(self, "检查更新", "打开更新窗口失败：" + str(e))

    def _pill(self, kind, text=None):
        self.pill.setText(text or PILL_TEXT.get(kind, kind))
        self.pill.setStyleSheet(PILL_STYLES.get(kind, PILL_STYLES["idle"]))

    # ---------- check
    def do_check(self):
        if self.busy:
            return
        self.d = None
        self.boot_diag = {}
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
        compat_boot = bool(self.deploy_info.get("compat_boot"))
        if kind == "done" and self.deploy_info.get("mode") == "none":
            detail += ("\n未检测到本机开机自动部署（当前解锁可能来自一次性启动或手工部署）；"
                       "可点“重新部署（修复启动项）”写入每次开机自动开核。")
        elif kind != "done":
            try:
                hint = boot_diag_hint(self.boot_diag, unlocked=bool(d.get("unlocked")))
            except Exception:
                hint = ""
            if not hint and kind == "can" and d.get("unlocked"):
                # 已解锁（VERDICT=UNLOCKED）但仍显示“可以开核”：Turing 的 TPC 回收没点亮
                try:
                    hint = partial_unlock_hint(self.boot_diag, d)
                except Exception:
                    hint = ""
            detail += hint
        if self.deploy_info.get("legacy_boot") and not compat_boot and kind in ("done", "can"):
            detail += ("\n⚠ 检测到旧版开机方式（NVUEFI-Unlocker 置顶）：链载失败时可能反复重启，启动项事后还可能被固件清理；"
                       "请点“重新部署（修复启动项）”升级为一次性触发（不改当前解锁状态）。")
        self._diag_compact = bool(hint) or (bool(self.deploy_info.get("legacy_boot")) and not compat_boot)  # 有诊断提示时收紧排版，保证 1080p 仍无滚动条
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
        # 兼容模式判定：上次一次性 BootNext 部署后重启没触发解锁器，或状态记录已标记改用兼容模式
        di = self.deploy_info or {}
        st = di.get("state") or {}
        fb = ""
        try:
            fb = oneshot_fallback_reason(getattr(self, "boot_diag", None), unlocked=bool(d.get("unlocked")))
        except Exception:
            fb = ""
        prefer_legacy = bool(fb == "bootnext" or st.get("boot_mode_reason") == "oneshot-missed")
        if prefer_legacy:
            why = ("上次一次性触发（BootNext）重启后没有执行解锁器" if fb == "bootnext"
                   else "本机固件没有执行一次性触发（BootNext）")
            compat_line = (f"⚠ {why}：本次改用兼容模式 —— 把 NVUEFI-Unlocker 放到启动顺序第 1 位"
                           "（每次开机先运行解锁器，5 秒倒计时后自动进入 Windows），重启即可真正生效。\n")
        else:
            compat_line = ""
        if redeploy:
            if prefer_legacy:
                info = ("将重新生成全家族解锁载荷（GTX 16 / RTX 20 / 30 / 40 通用）、刷新 NVUEFI 分区文件；"
                        + compat_line +
                        "不改变当前已解锁的运行状态；需要重启后新部署才生效。\n\n确认重新部署吗？")
            else:
                info = ("将重新生成全家族解锁载荷（GTX 16 / RTX 20 / 30 / 40 通用）、刷新 NVUEFI 分区文件，并把 NVUEFI-Unlocker 启动项升级为一次性触发"
                        "（BootNext + 开机自检任务；不再置顶，某次链载失败也不会反复重启）。\n"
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
            if prefer_legacy:
                step3 = ("③ 添加固件启动项 NVUEFI-Unlocker（⚠ 改用兼容模式：把 NVUEFI-Unlocker 放到启动顺序第 1 位，"
                         "每次开机先运行解锁器（5 秒倒计时）再自动进入 Windows；不再用一次性 BootNext）\n")
            else:
                step3 = ("③ 添加固件启动项 NVUEFI-Unlocker（一次性触发 + 开机自检任务；每次开机 5 秒倒计时自动解锁后自动进入 Windows，"
                         "某次失败只影响一次启动、不会反复重启；若之前是旧版置顶部署，会一并清理旧启动项并升级）\n")
            info = ("将执行以下更改：\n"
                    "① 压缩一个空闲磁盘分区 512 MB，新建 FAT32 分区 NVUEFI，写入全家族解锁器\n"
                    + regline + step3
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
                                   family=fam_tok, families=d.get("families") or None, auto_run=5,
                                   prefer_legacy=prefer_legacy)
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
        st = st or {}
        compat = (st.get("boot_mode") == "legacy-head")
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
        if compat:
            why = "上次一次性触发没有执行" if st.get("boot_mode_reason") == "oneshot-missed" else "本机固件不支持一次性 BootNext"
            mode_txt = ("开机方式：兼容模式（置顶启动：" + why + "）—— NVUEFI-Unlocker 已放到启动顺序第 1 位："
                        "每次开机先运行解锁器（5 秒倒计时）再自动进入 Windows。\n"
                        "⚠ 兼容模式与旧版一致：若某次解锁器链载 Windows 失败，可能反复重启；遇到时长按电源键关机，"
                        "进 BIOS 把 Windows Boot Manager 调回第一位，或进系统后点本软件的“还原”。\n")
        else:
            mode_txt = ("开机方式：一次性触发 —— 每次进入 Windows 后由开机自检任务重新标记下一次启动；即使某次解锁器没能完成，"
                        "下一次也会直接进入 Windows，不会再陷入反复重启。\n")
        self.concl_body.setText(
            "所有文件与启动项已写入。现在需要【重启】（不要用关机再开机，也别按睡眠）。\n"
            "重启时屏幕会短暂显示解锁器的版本画面并倒计时 5 秒（按任意键可中止），随后自动进入 Windows。\n"
            + mode_txt + expect +
            "\n重启后如仍显示未开核，请再点一次“重新检查”：程序会读取 NVUEFI 分区里的 loader.log 与固件启动顺序，"
            "判断是触发没生效、解锁器没处理本卡，还是进系统后被清除。")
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
        if compat:
            tip = "重启时请勿按键（让 5 秒倒计时自动开始）。若这次卡在版本画面或没能进入 Windows，长按电源键关机；如反复如此，进 BIOS 把 Windows Boot Manager 调回第一位，或进系统后用本软件的“还原”回退。"
        else:
            tip = "重启时请勿按键（让 5 秒倒计时自动开始）。若这次卡在版本画面或没能进入 Windows，长按电源键关机再开机即可：一次性触发已被消耗，下次会直接进入 Windows（不会反复重启）；也可进系统后用本软件的“还原”回退。"
        box.setInformativeText("现在立即重启吗？\n\n" + tip + sb_note)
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
            subprocess.Popen([_sys_tool("shutdown.exe"), "/r", "/t", "5", "/c", "NV开核工具：5 秒后重启以完成开核部署"])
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
            info = "将删除 NVUEFI-Unlocker 固件启动项、移除开机自检任务与一次性启动标记、恢复显卡驱动注册表、清空解锁器文件。\n还原后需重启才生效。"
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


class UpdateDialog(QDialog):
    """软件内更新：检查版本 → 展示更新内容 → 下载 / 校验 SHA-256 / 解压 → 退出并由脚本应用更新重启。"""

    def __init__(self, parent=None, current=None, auto_start=True, forced=False):
        super().__init__(parent)
        self.current = str(current or APP_VER)
        self.info = None
        self.result = None
        self.state = "idle"
        self.forced = bool(forced)      # True：旧版已停用，只能更新或退出（不可关闭/稍后）
        self._allow_close = False
        self._check_worker = None
        self._dl_worker = None
        self._note_normal = (
            "更新包约 64 MB（只含程序本体与解锁组件，不含你的部署状态与报告）。下载后自动校验 "
            "SHA-256；安装完成后程序会自动重启，已部署的开核状态不受影响。")
        self._note_forced = (
            "此版本已被作者停用，必须更新后才能继续使用。更新包约 64 MB（不含你的部署状态与报告），"
            "下载后自动校验 SHA-256，安装完成后自动重启；若无法更新，请点「退出程序」并到 "
            "Gitee / GitHub 的 Release 页面手动下载最新版。")
        self.setWindowTitle("此版本已停用" if self.forced else "软件更新")
        self.setModal(True)
        self.setObjectName("updlg")
        self.setMinimumWidth(560)
        try:
            ic = load_icon()
            if not ic.isNull():
                self.setWindowIcon(ic)
        except Exception:
            pass
        self.setStyleSheet(
            "QDialog#updlg { background:#0d1829; }"
            "QLabel#utitle { color:#f8fafc; font-size:16px; font-weight:700; }"
            "QLabel#uver { color:#cbd5e1; font-size:13px; }"
            "QLabel#ucap { color:#e2e8f0; font-size:12px; font-weight:700; }"
            "QLabel#ustat { color:#93c5fd; font-size:12px; }"
            "QLabel#unote { color:#7f92ad; font-size:11px; }"
            "QPlainTextEdit#unotes { background:#0a1424; color:#cbd5e1; border:1px solid #23324b;"
            " border-radius:8px; font-size:12px; }"
            "QProgressBar#uprog { background:#101c31; border:1px solid #23324b; border-radius:5px; }"
            "QProgressBar#uprog::chunk { background:#3b82f6; border-radius:4px; }"
            # 本弹窗按钮固定 34px 高：覆盖全局 ghost 的 11px 上下 padding，避免文字被裁切
            "QPushButton#ghost { padding: 0px 16px; font-size: 13px; }"
            "QPushButton#updateGo { background:#16a34a; color:#ffffff; border:none; border-radius:8px;"
            " padding:0px 20px; font-size:13px; font-weight:700; }"
            "QPushButton#updateGo:hover { background:#15803d; }"
            "QPushButton#updateGo:disabled { background:#1f2c42; color:#5c6d85; }"
        )
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 18, 24, 16)
        lay.setSpacing(9)
        self.lbl_title = QLabel("软件更新", objectName="utitle")
        lay.addWidget(self.lbl_title)
        self.lbl_ver = QLabel("", objectName="uver")
        self.lbl_ver.setWordWrap(True)
        lay.addWidget(self.lbl_ver)
        self.lbl_cap = QLabel("更新内容", objectName="ucap")
        lay.addWidget(self.lbl_cap)
        self.txt_notes = QPlainTextEdit()
        self.txt_notes.setObjectName("unotes")
        self.txt_notes.setReadOnly(True)
        self.txt_notes.setFixedHeight(212)
        self.txt_notes.setLineWrapMode(QPlainTextEdit.WidgetWidth)
        lay.addWidget(self.txt_notes)
        self.lbl_cap.hide()
        self.txt_notes.hide()
        self.pbar = QProgressBar(objectName="uprog")
        self.pbar.setFixedHeight(12)
        self.pbar.setTextVisible(False)
        self.pbar.setRange(0, 100)
        self.pbar.setValue(0)
        self.pbar.hide()
        lay.addWidget(self.pbar)
        self.lbl_stat = QLabel("", objectName="ustat")
        self.lbl_stat.setWordWrap(True)
        lay.addWidget(self.lbl_stat)
        self.lbl_note = QLabel(self._note_forced if self.forced else self._note_normal, objectName="unote")
        self.lbl_note.setWordWrap(True)
        lay.addWidget(self.lbl_note)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addStretch(1)
        self.btn_alt = QPushButton("关闭", objectName="ghost")
        self.btn_alt.setCursor(Qt.PointingHandCursor)
        self.btn_alt.setFixedHeight(34)
        self.btn_alt.setMinimumWidth(96)
        self.btn_alt.clicked.connect(self._on_alt)
        self.btn_go = QPushButton("立即更新", objectName="updateGo")
        self.btn_go.setCursor(Qt.PointingHandCursor)
        self.btn_go.setFixedHeight(34)
        self.btn_go.setMinimumWidth(112)
        self.btn_go.clicked.connect(self.start_download)
        self.btn_go.hide()
        row.addWidget(self.btn_alt)
        row.addWidget(self.btn_go)
        lay.addLayout(row)
        self.adjustSize()
        if auto_start:
            QTimer.singleShot(0, self.start_check)

    # ---------- helpers
    def _stat(self, text, error=False):
        self.lbl_stat.setText(text or "")
        self.lbl_stat.setStyleSheet("color:#fca5a5;" if error else "")

    def _btn_primary(self, visible, text="立即更新", enabled=True):
        self.btn_go.setText(text)
        self.btn_go.setVisible(bool(visible))
        self.btn_go.setEnabled(bool(enabled))

    def _btn_alt(self, visible=True, text="稍后", enabled=True):
        if self.forced and text in ("稍后", "关闭"):
            text = "退出程序"
        self.btn_alt.setText(text)
        self.btn_alt.setVisible(bool(visible))
        self.btn_alt.setEnabled(bool(enabled))

    def _disconnect_workers(self):
        for attr, sigs in (("_check_worker", ("done",)), ("_dl_worker", ("progress", "done"))):
            w = getattr(self, attr, None)
            if w is None:
                continue
            for s in sigs:
                try:
                    getattr(w, s).disconnect()
                except Exception:
                    pass

    # ---------- states
    def start_check(self):
        if self._check_worker is not None and self._check_worker.isRunning():
            return
        self.state = "checking"
        self.info = None
        self.result = None
        self.lbl_title.setText("正在检查更新…")
        self.lbl_ver.setText(f"当前版本 v{self.current}，正在连接更新服务器（Gitee / GitHub）…")
        self.lbl_cap.hide()
        self.txt_notes.hide()
        self.pbar.hide()
        self._stat(f"正在查询最新正式版（当前 v{self.current}），通常 1~8 秒。")
        self._btn_primary(False)
        self._btn_alt(True, "取消", True)
        w = UpdateCheckWorker(self, current=self.current, timeout=8.0)
        self._check_worker = w
        w.done.connect(self._on_checked)
        w.start()

    def _on_checked(self, res):
        if self.state != "checking":
            return
        if not res or not res.get("ok"):
            err = (res or {}).get("error") or "未知错误"
            self._show_error("检查更新失败",
                             err + "\n\n请检查网络连接后重试；也可以到 GitHub / Gitee 的 Release 页面手动下载最新版。")
            return
        # 服务端声明当前版本已停用（最低支持版本 / 弃用版本）→ 切到强制更新模式
        info = res.get("latest") or {}
        if "deprecated" in res:
            self.forced = bool(res.get("deprecated"))
        elif "deprecated" in info:
            self.forced = bool(info.get("deprecated"))
        if not res.get("has_update"):
            self._show_latest()
            return
        self.info = info
        self.result = res
        self._show_avail(info)

    def _show_latest(self):
        self.state = "latest"
        self.lbl_title.setText("已是最新版本")
        self.lbl_ver.setText(f"当前版本 v{self.current} 已是发布的最新正式版，无需更新。")
        self.lbl_cap.hide()
        self.txt_notes.hide()
        self.pbar.hide()
        self._stat("")
        self._btn_primary(False)
        self._btn_alt(True, "关闭", True)
        self.adjustSize()

    def _show_error(self, title, text):
        self.state = "error"
        if self.forced:
            title = "此版本已停用 · " + title
            text = ("当前版本 v" + self.current + " 已被作者停用，必须更新后才能继续使用。\n" + str(text) +
                    "\n也可点「退出程序」后到 Gitee / GitHub 的 Release 页面手动下载最新版。")
            self.setWindowTitle("此版本已停用")
        self.lbl_title.setText(title)
        self.lbl_ver.setText("")
        self.lbl_cap.hide()
        self.txt_notes.hide()
        self.pbar.hide()
        self._stat(text, error=True)
        self._btn_alt(True, "关闭", True)
        self._btn_primary(True, "重试", True)
        self.adjustSize()

    def _show_avail(self, info):
        self.state = "avail"
        self.info = info
        ver = info.get("version") or "?"
        src = UPDATE_SRC_LABEL.get(info.get("source") or "", str(info.get("source") or ""))
        if self.forced:
            self.setWindowTitle("此版本已停用")
            self.lbl_title.setText(f"此版本已停用，必须更新到 v{ver}")
            self.lbl_ver.setText(
                f"当前版本 v{self.current} 已被作者停用，不能再继续使用。   →   最新版本 v{ver}（来源：{src}）")
            self.lbl_note.setText(self._note_forced)
        else:
            self.lbl_title.setText(f"发现新版本 v{ver}")
            self.lbl_ver.setText(f"当前版本 v{self.current}   →   最新版本 v{ver}（来源：{src}）")
            self.lbl_note.setText(self._note_normal)
        notes = str(info.get("notes") or "").strip()
        self.txt_notes.setPlainText(md_to_plain(notes) or "（该版本没有填写更新说明）")
        try:
            self.txt_notes.verticalScrollBar().setValue(0)
        except Exception:
            pass
        self.lbl_cap.show()
        self.txt_notes.show()
        self.pbar.hide()
        sz = 0
        try:
            sz = int(info.get("zip_size") or 0)
        except Exception:
            sz = 0
        sz_txt = f"约 {sz / 1048576:.1f} MB" if sz > 0 else "约 64 MB"
        self._btn_alt(True, "稍后", True)
        go_text = f"立即更新到 v{ver}" if self.forced else "立即更新"
        if update_supported():
            self._stat(f"更新包：{info.get('zip_name', '')}（{sz_txt}）；下载后自动校验 SHA-256。")
            self._btn_primary(True, go_text, True)
        else:
            self._btn_primary(True, go_text, False)
            if self.forced:
                self._stat("当前以源码方式运行，不支持覆盖更新；此版本已停用，请用 git pull 获取新版本。", error=True)
            else:
                self._stat("当前以源码方式运行，不支持覆盖更新，请用 git pull 获取新版本。", error=True)
        self.adjustSize()

    # ---------- download / apply
    def start_download(self):
        if self.state in ("error", "idle", "checking"):
            self.start_check()
            return
        if self.state != "avail" or not self.info:
            return
        if not update_supported():
            self._stat("当前以源码方式运行，不支持覆盖更新，请用 git pull 获取新版本。", error=True)
            return
        par = self.parent()
        if bool(getattr(par, "busy", False)):
            self._stat("核心检查 / 开核 / 还原正在进行中，请等它完成后再点「立即更新」。", error=True)
            return
        if self._dl_worker is not None and self._dl_worker.isRunning():
            return
        self.state = "downloading"
        self.pbar.setRange(0, 100)
        self.pbar.setValue(0)
        self.pbar.show()
        self._stat("准备下载…")
        self._btn_primary(False)
        self._btn_alt(True, "取消下载", True)
        w = UpdateDownloadWorker(self.info, parent=self)
        self._dl_worker = w
        w.progress.connect(self._on_dl_progress)
        w.done.connect(self._on_dl_done)
        w.start()

    def _on_dl_progress(self, done, total, label):
        if self.state != "downloading":
            return
        ver = (self.info or {}).get("version", "")
        if total and total > 0:
            self.pbar.setRange(0, int(total))
            self.pbar.setValue(min(int(done), int(total)))
            self._stat(f"正在下载 v{ver} … {done / 1048576:.1f} / {total / 1048576:.1f} MB（{label}）")
        else:
            self.pbar.setRange(0, 0)
            self._stat(f"正在下载 v{ver} … {done / 1048576:.1f} MB（{label}）")

    def _on_dl_done(self, res):
        res = res or {}
        if res.get("ok"):
            self.state = "applying"
            self.pbar.setRange(0, 100)
            self.pbar.setValue(100)
            self.pbar.show()
            self.lbl_title.setText(f"正在安装 v{res.get('version', '')}…")
            self.lbl_ver.setText("更新包已下载并通过 SHA-256 校验，正在准备替换程序文件并重启。")
            self._stat("程序即将自动退出，几秒后以新版本重新打开，请勿断电。")
            self.btn_go.hide()
            self.btn_alt.hide()
            self._apply(res)
            return
        if res.get("cancelled"):
            self.state = "avail"
            self.pbar.hide()
            if self.forced:
                self._stat("已取消下载。当前版本已停用，必须完成更新后才能继续使用。", error=True)
            else:
                self._stat("已取消下载。")
            self._btn_alt(True, "稍后", True)
            self._btn_primary(True, f"立即更新到 v{(self.info or {}).get('version', '')}" if self.forced else "立即更新", True)
            return
        self.state = "avail"
        self.pbar.hide()
        self._stat("更新失败：" + str(res.get("error") or "未知错误") +
                   ("\n当前版本已停用，请重试，或点「退出程序」后到 Gitee / GitHub 的 Release 页面手动下载最新版。"
                    if self.forced else ""), error=True)
        self._btn_alt(True, "关闭", True)
        self._btn_primary(True, "重试", True)

    def _apply(self, res):
        try:
            launch_update_apply(res["stage"], res.get("version", ""), res["work"])
        except Exception as e:
            self.state = "avail"
            self.pbar.hide()
            self._stat("无法启动更新程序：" + str(e) +
                       "\n可到 GitHub / Gitee 的 Release 页面手动下载最新版。", error=True)
            self._btn_alt(True, "关闭", True)
            self._btn_primary(True, "重试", True)
            return
        QTimer.singleShot(500, self._quit_for_update)

    def _quit_for_update(self):
        try:
            par = self.parent()
            if par is not None and hasattr(par, "logline"):
                par.logline("正在应用软件更新并重启…")
        except Exception:
            pass
        QApplication.quit()

    # ---------- close handling
    def _on_alt(self):
        if self.state == "downloading" and self._dl_worker is not None:
            self._dl_worker.cancel_update()
            self.btn_alt.setEnabled(False)
            self.btn_alt.setText("正在取消…")
            return
        if self.forced:
            # 强制更新模式：只有「退出程序」能关掉窗口
            self._allow_close = True
        self.reject()

    def reject(self):
        if self.state == "downloading" and self._dl_worker is not None and self._dl_worker.isRunning():
            self._on_alt()
            return
        if self.state == "applying":
            return
        if self.forced and not self._allow_close:
            return
        self._disconnect_workers()
        super().reject()


class DonateDialog(QDialog):
    """打赏作者：简洁的小弹窗，显示微信收款码（金额随意、完全自愿）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("打赏作者")
        self.setModal(True)
        self.setObjectName("donate")
        self.setFixedWidth(340)
        try:
            ic = load_icon()
            if not ic.isNull():
                self.setWindowIcon(ic)
        except Exception:
            pass
        self.setStyleSheet(
            "QDialog#donate { background:#0d1829; }"
            "QLabel#dtitle { color:#f8fafc; font-size:16px; font-weight:700; }"
            "QLabel#dauthor { color:#93c5fd; font-size:12px; font-weight:600; }"
            "QLabel#dsub { color:#cbd5e1; font-size:12px; }"
            "QLabel#dcap { color:#e2e8f0; font-size:13px; font-weight:600; }"
            "QLabel#dnote { color:#7f92ad; font-size:11px; }"
            "QFrame#qrwrap { background:#ffffff; border:1px solid #2a3b59; border-radius:12px; }"
            # 全局 QPushButton#ghost 带 11px 上下 padding（高 41px）；本弹窗按钮只有 34px，
            # 不覆盖 padding 会把“关闭”两字上下裁掉（高 DPI 下更明显）。
            "QPushButton#ghost { padding: 0px 16px; font-size: 13px; }"
        )
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 18)
        lay.setSpacing(9)
        t = QLabel("感谢支持", objectName="dtitle")
        t.setAlignment(Qt.AlignCenter)
        lay.addWidget(t)
        au = QLabel(f"作者：{APP_AUTHOR}", objectName="dauthor")
        au.setAlignment(Qt.AlignCenter)
        lay.addWidget(au)
        sub = QLabel("如果这个工具帮到了你，欢迎扫码请作者喝杯咖啡", objectName="dsub")
        sub.setWordWrap(True)
        sub.setAlignment(Qt.AlignCenter)
        lay.addWidget(sub)
        wrap = QFrame(objectName="qrwrap")
        wl = QVBoxLayout(wrap)
        wl.setContentsMargins(10, 10, 10, 10)
        wl.setSpacing(0)
        ql = QLabel()
        ql.setAlignment(Qt.AlignCenter)
        ql.setFixedSize(224, 224)
        self.qr = load_donate_qr()
        self.has_qr = not self.qr.isNull()
        if self.has_qr:
            ql.setPixmap(self.qr.scaled(220, 220, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        else:
            ql.setText("收款码图片缺失")
            ql.setStyleSheet("color:#334155; font-size:12px;")
        wl.addWidget(ql, 0, Qt.AlignCenter)
        lay.addWidget(wrap, 0, Qt.AlignHCenter)
        cap = QLabel("微信扫码 · 金额随意", objectName="dcap")
        cap.setAlignment(Qt.AlignCenter)
        lay.addWidget(cap)
        note = QLabel("打赏完全自愿，不影响任何功能", objectName="dnote")
        note.setAlignment(Qt.AlignCenter)
        lay.addWidget(note)
        btn = QPushButton("关闭")
        btn.setObjectName("ghost")
        btn.setCursor(Qt.PointingHandCursor)
        btn.setFixedHeight(34)
        btn.setMinimumWidth(96)
        btn.clicked.connect(self.accept)
        lay.addWidget(btn)


class ContactDialog(QDialog):
    """联系作者：弹出作者微信二维码，扫码添加好友。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("联系作者")
        self.setModal(True)
        self.setObjectName("contact")
        self.setFixedWidth(340)
        try:
            ic = load_icon()
            if not ic.isNull():
                self.setWindowIcon(ic)
        except Exception:
            pass
        self.setStyleSheet(
            "QDialog#contact { background:#0d1829; }"
            "QLabel#dtitle { color:#f8fafc; font-size:16px; font-weight:700; }"
            "QLabel#dauthor { color:#93c5fd; font-size:12px; font-weight:600; }"
            "QLabel#dsub { color:#cbd5e1; font-size:12px; }"
            "QLabel#dcap { color:#e2e8f0; font-size:13px; font-weight:600; }"
            "QLabel#dnote { color:#7f92ad; font-size:11px; }"
            "QFrame#qrwrap { background:#ffffff; border:1px solid #2a3b59; border-radius:12px; }"
            # 与打赏弹窗一致：避免全局 ghost 按钮 11px 上下 padding 把“关闭”裁掉
            "QPushButton#ghost { padding: 0px 16px; font-size:13px; }"
        )
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 18)
        lay.setSpacing(9)
        t = QLabel("联系作者", objectName="dtitle")
        t.setAlignment(Qt.AlignCenter)
        lay.addWidget(t)
        au = QLabel(f"作者：{APP_AUTHOR}", objectName="dauthor")
        au.setAlignment(Qt.AlignCenter)
        lay.addWidget(au)
        sub = QLabel("遇到使用问题或有建议，欢迎扫码添加作者微信", objectName="dsub")
        sub.setWordWrap(True)
        sub.setAlignment(Qt.AlignCenter)
        lay.addWidget(sub)
        wrap = QFrame(objectName="qrwrap")
        wl = QVBoxLayout(wrap)
        wl.setContentsMargins(10, 10, 10, 10)
        wl.setSpacing(0)
        ql = QLabel()
        ql.setAlignment(Qt.AlignCenter)
        ql.setFixedSize(224, 224)
        self.qr = load_wechat_qr()
        self.has_qr = not self.qr.isNull()
        if self.has_qr:
            ql.setPixmap(self.qr.scaled(220, 220, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        else:
            ql.setText("微信二维码图片缺失")
            ql.setStyleSheet("color:#334155; font-size:12px;")
        wl.addWidget(ql, 0, Qt.AlignCenter)
        lay.addWidget(wrap, 0, Qt.AlignHCenter)
        cap = QLabel("微信扫码 · 添加作者为好友", objectName="dcap")
        cap.setAlignment(Qt.AlignCenter)
        lay.addWidget(cap)
        note = QLabel("添加时请备注来意（如：开核工具问题）", objectName="dnote")
        note.setAlignment(Qt.AlignCenter)
        lay.addWidget(note)
        btn = QPushButton("关闭")
        btn.setObjectName("ghost")
        btn.setCursor(Qt.PointingHandCursor)
        btn.setFixedHeight(34)
        btn.setMinimumWidth(96)
        btn.clicked.connect(self.accept)
        lay.addWidget(btn)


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
