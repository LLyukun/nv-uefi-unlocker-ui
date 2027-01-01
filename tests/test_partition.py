# -*- coding: utf-8 -*-
"""建立 NVUEFI 临时启动分区（“临时安装盘”）失败的修复测试。

覆盖：
  1. PS_PARTITION 脚本能力（尺寸阶梯 / 盘符等待 / 半成品格式化复用 / 卷诊断备注 / 候选过滤 / 临时目录兜底）；
  2. PowerShell 语法可解析（有 powershell.exe 时）；
  3. partition_failure_advice / partition_failure_message 按 DETAIL 关键字归类给出可操作建议；
  4. usbroot_failure_advice 按 make-usbroot 输出给出建议；
  5. DeployWorker 第 1 步：NOSPACE / 超时 报错文案；第 2 步失败文案。

运行：python tests/test_partition.py
"""
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "app"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import NvUnlockTool as M  # noqa: E402


def eq(a, b, msg):
    if a != b:
        raise AssertionError(f"{msg}: {a!r} != {b!r}")


def has(text, *needles, msg=""):
    for n in needles:
        if n not in text:
            raise AssertionError(f"{msg} missing {n!r} in: {text[:600]!r}")


# ------------------------------------------------ 1. PS_PARTITION 静态检查
ps = M.PS_PARTITION
has(ps, "NVUEFI", "RESULT", "REUSE", "CREATED", "NOSPACE", msg="ps basic")
# 尺寸阶梯与最小 192MB
has(ps, "$minMB = 192", "foreach ($x in @($SizeMB, 448, 384, 320, 256, 192))", msg="size ladder")
# 候选门槛不再要求 768MB 空闲：只要 >= 192MB + 16MB 即可尝试
has(ps, "$minNeed = [int64]$minMB * 1MB", "$pad = [int64]16 * 1MB", "$_.Free -gt ($minNeed + $pad)", msg="candidate threshold")
# Storage 方式按可压缩量动态决定尺寸（不再固定 512）
has(ps, "Get-PartitionSupportedSize", "$shrinkableMB", "not enough shrinkable space", "-Size $partBytes", msg="dynamic storage")
# diskpart 方式：多尺寸尝试 + 等盘符 + 挂载兜底 + 失败原因提取
has(ps, "Wait-Letter", "Try-MountNewVolume", "Dp-FailedReason", "assign letter=$letter", "delete partition override", msg="diskpart ladder")
# 半成品 NVUEFI 卷（非 FAT32）重新格式化复用
has(ps, "$broken", "format fs=fat32 quick label=NVUEFI", "REFORMATTED", msg="reformat broken nvuefi")
# 卷诊断备注（BitLocker / MBR 4 主分区 / 只读）
has(ps, "Test-BitLockerOn", "bitlocker=on", "mbr-primary=4", "disk=readonly", "Get-VolNote", msg="vol note")
# 候选过滤：跳过可移动盘/非 NTFS（回退循环中）
has(ps, "DriveType]::Fixed", "DriveFormat -ne 'NTFS'", msg="candidate filter")
# TEMP 不可写时回退到 SystemRoot\Temp
has(ps, "SystemRoot ('Temp\\nvu_dp_'", msg="temp fallback")
# 输出 SIZE_MB / METHOD 供日志展示
has(ps, "Emit 'SIZE_MB'", "Emit 'METHOD'", msg="emit size/method")
# 总时长预算，避免多候选把 10 分钟超时耗尽
has(ps, "$budgetSec = 240", "time budget exceeded", msg="time budget")
# 最小分区尺寸不低于 192（脚本里不应再出现固定 512 的 minimum）
assert "minimum=$SizeMB" not in ps
assert re.search(r"param\(\[int\]\$SizeMB = 512\)", ps)


# ------------------------------------------------ 2. PowerShell 语法可解析
def _check_ps_syntax(script_text):
    exe = None
    for cand in ("powershell.exe", "pwsh.exe", "pwsh"):
        try:
            subprocess.run([cand, "-NoProfile", "-Command", "exit 0"], capture_output=True, timeout=20)
            exe = cand
            break
        except Exception:
            continue
    if not exe:
        return "skip"
    with tempfile.TemporaryDirectory() as td:
        fp = Path(td) / "part.ps1"
        fp.write_bytes(b"\xef\xbb\xbf" + script_text.encode("utf-8"))
        cmd = ("$e=$null;$t=$null;[void][System.Management.Automation.Language.Parser]::ParseFile('"
               + str(fp).replace("'", "''") + "',[ref]$t,[ref]$e);"
               "if($e.Count){$e|ForEach-Object{Write-Output $_.Message};exit 1}else{exit 0}")
        r = subprocess.run([exe, "-NoProfile", "-Command", cmd], capture_output=True, timeout=40,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if r.returncode != 0:
            raise AssertionError("PS syntax error: " + r.stdout.decode("utf-8", "replace")[:500]
                                 + r.stderr.decode("utf-8", "replace")[:300])
    return "ok"


s1 = _check_ps_syntax(M.PS_PARTITION)
s2 = _check_ps_syntax(M.PS_REMOVE_PARTITION)
print("powershell syntax:", s1, s2)


# ------------------------------------------------ 3. 失败归类建议
cases = [
    ("bitlocker=on", "BitLocker"),
    ("C: freeMB=100 storage=[x] diskpart=[size=192MB=The disk is write-protected] [disk=readonly]", "只读"),
    ("C: storage=[no basic partition] diskpart=[] [mbr-primary=4]", "MBR"),
    ("no free drive letter available", "盘符"),
    ("C: storage=[not enough shrinkable space (shrinkable=120MB, need>=208MB)] diskpart=[]", "休眠"),
    ("C: storage=[no basic partition] diskpart=[size=512MB=The disk is not a basic disk / dynamic volume]", "动态磁盘"),
    ("C: storage=[access is denied] diskpart=[Virtual Disk Service error]", "管理员"),
    ("C: storage=[The parameter is incorrect 0x80070057] diskpart=[]", "分区调整被系统拒绝"),
    ("something totally unknown happened", "未能从输出中识别"),
]
for detail, needle in cases:
    adv = M.partition_failure_advice(detail, "ERROR")
    has(adv, needle, msg=f"advice[{detail[:30]}]")
# 仅有 NOSPACE（无其它关键字）时给空间不足建议
has(M.partition_failure_advice("", "NOSPACE"), "压缩", msg="NOSPACE default")

# BitLocker 优先于其它关键字
adv = M.partition_failure_advice("bitlocker=on not enough shrinkable", "NOSPACE")
has(adv, "BitLocker", msg="bitlocker priority")
assert "休眠" not in adv

# 完整错误文案
msg = M.partition_failure_message("NOSPACE", "C: NTFS free=0.20GB size=100.0GB | C: freeMB=200 storage=[not enough shrinkable space (shrinkable=190MB, need>=208MB)] diskpart=[size=192MB=not enough space]")
has(msg, "创建 NVUEFI 临时启动分区失败（NOSPACE）", "512 MB", "最小可降到 192 MB", "休眠", "检查详情（DETAIL）",
    "手动兜底", "压缩卷", "卷标填 NVUEFI", "重新部署（修复启动项）", "重新检查", msg="failure message")
# 超长 detail 截断
msg2 = M.partition_failure_message("ERROR", "x" * 5000)
assert "…" in msg2 and len(msg2) < 4000, len(msg2)
# 空 detail / 空 res 也有兜底
msg3 = M.partition_failure_message("", "")
has(msg3, "未知错误", "未能从输出中识别", "（未返回详细信息）", msg="empty message")


# ------------------------------------------------ 4. usbroot 失败建议
has(M.usbroot_failure_advice("fetch: download timed out"), "网络下载失败", msg="usb net")
has(M.usbroot_failure_advice("Access is denied."), "权限/拦截", msg="usb acl")
has(M.usbroot_failure_advice("DriverStore nv_dispi not found"), "驱动/固件", msg="usb drv")
has(M.usbroot_failure_advice("No space left on device"), "磁盘空间不足", msg="usb space")
has(M.usbroot_failure_advice("something odd"), "重启电脑后再试", msg="usb default")


# ------------------------------------------------ 5. DeployWorker 各步报错
def fake_probe():
    return {"ok": True, "kind": "uefi", "pe_type": 2, "bcd_error": "", "detail": ""}


orig = (M.find_ssdiag, M.find_make_script, M.is_admin, M.firmware_probe, M.run_ps_text,
        M.run_ps_file_stream, M.WORK_DIR, M.UNLOCKER_DIR)
try:
    M.find_ssdiag = lambda: Path("dummy_ssdiag.exe")
    M.find_make_script = lambda: Path("dummy_make.ps1")
    M.is_admin = lambda: True
    M.firmware_probe = fake_probe

    # 5a NOSPACE：按 DETAIL 归类（此处是空间不足）+ detail 原样带出
    M.run_ps_text = lambda script, extra_args=None, cwd=None, timeout=300: (
        2,
        "RESULT=NOSPACE\nDETAIL=C: NTFS free=0.30GB size=100.0GB [net] | "
        "C: freeMB=300 storage=[not enough shrinkable space (shrinkable=260MB, need>=208MB)] "
        "diskpart=[size=512MB=not enough space ; size=256MB=not enough space]",
        "")
    got = None
    try:
        M.DeployWorker("1e84")._deploy()
    except RuntimeError as e:
        got = str(e)
    assert got, "should fail"
    has(got, "创建 NVUEFI 临时启动分区失败（NOSPACE）", "压缩", "手动兜底", "freeMB=300", "size=256MB", msg="deploy NOSPACE")

    # 5b 超时：subprocess.TimeoutExpired → 友好中文提示
    def _timeout(*a, **k):
        raise subprocess.TimeoutExpired("powershell.exe", 600)
    M.run_ps_text = _timeout
    got = None
    try:
        M.DeployWorker("1e84")._deploy()
    except RuntimeError as e:
        got = str(e)
    assert got, "should fail on timeout"
    has(got, "创建 NVUEFI 临时启动分区超时", "压缩卷", "新建简单卷", "NVUEFI", msg="deploy timeout")

    # 5c 分区建好了但没返回盘符
    M.run_ps_text = lambda script, extra_args=None, cwd=None, timeout=300: (0, "RESULT=CREATED\nLETTER=\n", "")
    got = None
    try:
        M.DeployWorker("1e84")._deploy()
    except RuntimeError as e:
        got = str(e)
    assert got and "未返回有效盘符" in got, got

    # 5d 第 2 步 make-usbroot 未生成 usbroot：带排查建议
    with tempfile.TemporaryDirectory() as td:
        ul = Path(td) / "nv-uefi-unlocker"
        ul.mkdir()
        (ul / "dummy.txt").write_text("x", encoding="utf-8")
        M.UNLOCKER_DIR = ul
        M.WORK_DIR = Path(td) / "work"
        sysdrive = (Path(ROOT).drive or "C:").rstrip(":")
        M.run_ps_text = lambda script, extra_args=None, cwd=None, timeout=300: (
            0, f"RESULT=CREATED\nLETTER={sysdrive}\nDISKN=0\nPARTN=2\nSRC_LETTER=C\nSIZE_MB=384\nMETHOD=diskpart\n", "")
        M.run_ps_file_stream = lambda *a, **k: (1, "fetch: download timed out\nfailed", False)
        got = None
        try:
            M.DeployWorker("1e84")._deploy()
        except RuntimeError as e:
            got = str(e)
        assert got, "should fail at step2"
        has(got, "make-usbroot.ps1 未生成 usbroot 载荷", "排查建议", "网络下载失败", msg="deploy step2 fail")

    # 5e 第 2 步超时也带排查建议
    with tempfile.TemporaryDirectory() as td:
        ul = Path(td) / "nv-uefi-unlocker"
        ul.mkdir()
        (ul / "dummy.txt").write_text("x", encoding="utf-8")
        M.UNLOCKER_DIR = ul
        M.WORK_DIR = Path(td) / "work"
        M.run_ps_file_stream = lambda *a, **k: (1, "", True)
        got = None
        try:
            M.DeployWorker("1e84")._deploy()
        except RuntimeError as e:
            got = str(e)
        assert got and "运行超时" in got and "排查建议" in got, got
finally:
    (M.find_ssdiag, M.find_make_script, M.is_admin, M.firmware_probe, M.run_ps_text,
     M.run_ps_file_stream, M.WORK_DIR, M.UNLOCKER_DIR) = orig

print("ALL PARTITION TESTS PASSED")
