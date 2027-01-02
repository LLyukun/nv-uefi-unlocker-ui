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

print("PART 1-5 PASSED")

# ------------------------------------------------ 6. 复用分区安全（ESP 误复用）/ 空间不足 / 找不到 PowerShell
# 6a：PS_PARTITION 新能力：ESP 识别与排除、必须带本工具标记、清理旧载荷、容量/空闲报告、卷标校验
has(ps, "Test-IsEsp", "Clear-OwnStick", "VOL_MB", "FREE_MB", "CLEANED", "Test-PartReady",
    "nvuu-stick.json", msg="reuse safety")
assert "EFI\\BOOT\\BOOTX64.EFI')) { $nv" not in ps, "old unsafe reuse (EFI loader only) still present"
has(ps, "c12a7328-f81f-11d2-ba4b-00a0c93ec93b", "Test-PartReady $letter", msg="esp guid / created check")
# REUSE 输出新字段
has(ps, "Emit 'VOL_MB'", "Emit 'CLEANED'", "Emit 'LABEL'", msg="reuse emits")

# 6b：系统工具按绝对路径定位（不依赖 PATH）
pw = M.find_powershell()
assert Path(pw).is_file() and "powershell" in pw.lower(), pw
for nm in ("bcdedit.exe", "shutdown.exe", "schtasks.exe"):
    pth = M._sys_tool(nm)
    assert Path(pth).is_file() and os.path.isabs(pth), (nm, pth)

# 6c：找不到 powershell → 可读中文（不再裸 [WinError 2]）
orig_fp = M.find_powershell
old_wd0 = M.WORK_DIR
try:
    M.find_powershell = lambda: r"Z:\nope\powershell.exe"
    with tempfile.TemporaryDirectory() as td:
        M.WORK_DIR = Path(td)
        got = ""
        try:
            M.run_ps_text("Write-Output 1", timeout=10)
        except RuntimeError as e:
            got = str(e)
        has(got, "无法启动 PowerShell", "找不到该程序", "WindowsPowerShell", "安全软件", msg="ps missing text")
        got2 = ""
        try:
            M.run_ps_file_stream(Path(td) / "x.ps1", cwd=td, timeout=10)
        except RuntimeError as e:
            got2 = str(e)
        has(got2, "无法启动 PowerShell", "安全软件", msg="ps missing stream")
finally:
    M.find_powershell = orig_fp
    M.WORK_DIR = old_wd0

# 6d：bcdedit 找不到 → 可读中文；DeployWorker 通用兜底把 FileNotFoundError 转中文
orig_rh = M.run_hidden
try:
    def _nf(*a, **k):
        raise FileNotFoundError(2, "系统找不到指定的文件。")
    M.run_hidden = _nf
    got = ""
    try:
        M.bcd(["/enum"])
    except RuntimeError as e:
        got = str(e)
    has(got, "无法运行 bcdedit.exe", "安全软件", msg="bcd missing")
finally:
    M.run_hidden = orig_rh
txt = M._friendly_deploy_error(FileNotFoundError("[WinError 2] 系统找不到指定的文件。"))
has(txt, "WinError 2", "安全软件", "powershell", msg="friendly error")

# 6e：DeployWorker 复用/空间检查
import types as _types  # noqa: E402
import shutil as _shutil  # noqa: E402

sysdrive = ((Path(ROOT).drive or "C:").rstrip(":") or "C").upper()


def _fake_stream_factory():
    def _f(path, extra_args=None, cwd=None, timeout=1200, on_line=None):
        usb = Path(cwd) / "usbroot"
        (usb / "EFI" / "BOOT").mkdir(parents=True, exist_ok=True)
        (usb / "EFI" / "BOOT" / "BOOTX64.EFI").write_bytes(b"MZ" + b"\0" * 1024)
        (usb / "tx.ini").write_text("chain_target = \\EFI\\Microsoft\\Boot\\bootmgfw.efi\n", encoding="utf-8")
        return 0, "ok", False
    return _f


orig2 = (M.find_ssdiag, M.find_make_script, M.is_admin, M.firmware_probe, M.run_ps_text,
         M.run_ps_file_stream, M.WORK_DIR, M.UNLOCKER_DIR, M.clean_stick_dir)
orig_du = _shutil.disk_usage
orig_cp = _shutil.copyfile
try:
    M.find_ssdiag = lambda: Path("dummy_ssdiag.exe")
    M.find_make_script = lambda: Path("dummy_make.ps1")
    M.is_admin = lambda: True
    M.firmware_probe = fake_probe

    # 6e1 旧小卷（96MB）：自动删卷 → 重建 512MB → 走到第 2 步（mock 失败）
    with tempfile.TemporaryDirectory() as td:
        ul = Path(td) / "nv-uefi-unlocker"
        ul.mkdir()
        (ul / "dummy.txt").write_text("x", encoding="utf-8")
        M.UNLOCKER_DIR = ul
        M.WORK_DIR = Path(td) / "work"
        calls = []

        def _ps_text_small(script, extra_args=None, cwd=None, timeout=300):
            calls.append((script, [str(x) for x in (extra_args or [])]))
            if script == M.PS_REMOVE_PARTITION:
                return 0, "RESULT=REMOVED\nEXTEND=OK C\n", ""
            if script == M.PS_PARTITION and sum(1 for c, _ in calls if c == M.PS_PARTITION) == 1:
                return 0, (f"RESULT=REUSE\nLETTER={sysdrive}\nDISKN=1\nPARTN=4\nLABEL=NVUEFI\n"
                           "VOL_MB=96\nFREE_MB=20\nCLEANED=3\n"), ""
            return 0, f"RESULT=CREATED\nLETTER={sysdrive}\nDISKN=1\nPARTN=5\nSRC_LETTER={sysdrive}\nSIZE_MB=512\nMETHOD=diskpart\n", ""

        M.run_ps_text = _ps_text_small
        M.run_ps_file_stream = lambda *a, **k: (1, "boom", False)
        w = M.DeployWorker("1e84", tpc_unlock=False, family="ga102")
        wlogs = []
        w.log = wlogs.append
        got = None
        try:
            w._deploy()
        except RuntimeError as e:
            got = str(e)
        assert got is not None, "should fail at step2"
        seq = [("REMOVE" if c == M.PS_REMOVE_PARTITION else ("PARTITION")) for c, _ in calls]
        eq(seq, ["PARTITION", "REMOVE", "PARTITION"], "small-volume replace sequence")
        eq(calls[1][1][:6], ["-DiskNumber", "1", "-PartitionNumber", "4", "-Letter", sysdrive + ":"],
           "remove args")
        assert any("仅 96 MB" in x and "替换" in x for x in wlogs), wlogs
        has(got, "make-usbroot.ps1 未生成 usbroot 载荷", msg="6e1 reached step2")

    # 6e2 正常复用（512MB）：直接复用并在日志里显示容量，不删卷
    with tempfile.TemporaryDirectory() as td:
        ul = Path(td) / "nv-uefi-unlocker"
        ul.mkdir()
        (ul / "dummy.txt").write_text("x", encoding="utf-8")
        M.UNLOCKER_DIR = ul
        M.WORK_DIR = Path(td) / "work"
        M.run_ps_text = lambda script, extra_args=None, cwd=None, timeout=300: (
            0, f"RESULT=REUSE\nLETTER={sysdrive}\nDISKN=0\nPARTN=3\nLABEL=NVUEFI\nVOL_MB=512\nFREE_MB=430\nCLEANED=0\n", "")
        M.run_ps_file_stream = lambda *a, **k: (1, "boom", False)
        w = M.DeployWorker("1e84", tpc_unlock=False, family="ga102")
        wlogs = []
        w.log = wlogs.append
        try:
            w._deploy()
        except RuntimeError:
            pass
        assert any("512 MB" in x and "直接复用" in x for x in wlogs), wlogs
        assert not any("仅 " in x and "替换" in x for x in wlogs), wlogs

    # 6e3 复用卷先清理旧载荷（7 项），随后剩余空间不足：复制前拦截并给中文指引
    with tempfile.TemporaryDirectory() as td:
        ul = Path(td) / "nv-uefi-unlocker"
        ul.mkdir()
        (ul / "dummy.txt").write_text("x", encoding="utf-8")
        M.UNLOCKER_DIR = ul
        M.WORK_DIR = Path(td) / "work"
        M.run_ps_text = lambda script, extra_args=None, cwd=None, timeout=300: (
            0, f"RESULT=REUSE\nLETTER={sysdrive}\nDISKN=0\nPARTN=3\nLABEL=NVUEFI\nVOL_MB=512\nFREE_MB=10\nCLEANED=0\n", "")
        M.run_ps_file_stream = _fake_stream_factory()
        M.clean_stick_dir = lambda dst: 7
        _shutil.disk_usage = lambda p: _types.SimpleNamespace(total=200 * 1048576, used=199 * 1048576, free=1 * 1048576)
        w = M.DeployWorker("1e84", tpc_unlock=False, family="ga102")
        wlogs = []
        w.log = wlogs.append
        got = None
        try:
            w._deploy()
        except RuntimeError as e:
            got = str(e)
        assert got, "should raise on low space"
        assert any("残留解锁器文件（7 项）" in x for x in wlogs), wlogs
        has(got, "分区空间不足", "NO SPACE", "剩余空间不足", "删除卷", msg="6e3 low free")
        assert "[Errno 28]" not in got

    # 6e4 复制途中写满（Errno 28）：可读中文，不再是裸 Errno 28
    with tempfile.TemporaryDirectory() as td:
        ul = Path(td) / "nv-uefi-unlocker"
        ul.mkdir()
        (ul / "dummy.txt").write_text("x", encoding="utf-8")
        M.UNLOCKER_DIR = ul
        M.WORK_DIR = Path(td) / "work"
        M.run_ps_text = lambda script, extra_args=None, cwd=None, timeout=300: (
            0, f"RESULT=REUSE\nLETTER={sysdrive}\nDISKN=0\nPARTN=3\nLABEL=NVUEFI\nVOL_MB=512\nFREE_MB=430\nCLEANED=0\n", "")
        M.run_ps_file_stream = _fake_stream_factory()
        M.clean_stick_dir = lambda dst: 0
        _shutil.disk_usage = lambda p: _types.SimpleNamespace(total=1024 * 1048576, used=100 * 1048576, free=900 * 1048576)

        def _cp_full(src, d, *a, **k):
            ds = str(d).upper()
            if ds.startswith(sysdrive + ":\\") and ("BOOTX64.EFI" in ds or ds.lower().endswith("\\TX.INI")):
                raise OSError(28, "No space left on device")
            return orig_cp(src, d, *a, **k)

        _shutil.copyfile = _cp_full
        got = None
        try:
            M.DeployWorker("1e84", tpc_unlock=False, family="ga102")._deploy()
        except RuntimeError as e:
            got = str(e)
        assert got, "should raise on copy full"
        has(got, "复制解锁器文件到", "分区空间不足", "已复制 0/2 个文件", "删除卷", msg="6e4 copy enospc")

    # 6f clean_stick_dir：只清本工具自己的文件，用户文件保留
    M.clean_stick_dir = orig2[8]
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        (d / "EFI" / "BOOT").mkdir(parents=True)
        (d / "EFI" / "BOOT" / "BOOTX64.EFI").write_bytes(b"x")
        (d / "tx.ini").write_text("a", encoding="utf-8")
        (d / "fwimage_tu10x.bin").write_bytes(b"12345")
        (d / "loader.log").write_text("log", encoding="utf-8")
        (d / "user.txt").write_text("keep", encoding="utf-8")
        n = M.clean_stick_dir(d)
        assert not (d / "EFI").exists() and not (d / "tx.ini").exists() and not (d / "fwimage_tu10x.bin").exists()
        assert not (d / "loader.log").exists()
        assert (d / "user.txt").is_file(), "user file must stay"
        eq(n, 4, "clean count (EFI dir + tx.ini + fwimage + loader.log)")
finally:
    _shutil.disk_usage = orig_du
    _shutil.copyfile = orig_cp
    (M.find_ssdiag, M.find_make_script, M.is_admin, M.firmware_probe, M.run_ps_text,
     M.run_ps_file_stream, M.WORK_DIR, M.UNLOCKER_DIR, M.clean_stick_dir) = orig2

print("ALL PARTITION TESTS PASSED")

# 7) v1.3.10 回归：解锁器工作目录复制——inputs 下预解压源码树（超 MAX_PATH）不再导致 [WinError 3]
_SRC_PY = open(os.path.join(ROOT, "app", "NvUnlockTool.py"), encoding="utf-8").read()
assert "def _long_path(" in _SRC_PY and "def _rmtree_safe(" in _SRC_PY and "def _copy_unlocker_tree(" in _SRC_PY
assert "_copy_unlocker_tree(UNLOCKER_DIR, build)" in _SRC_PY
assert "shutil.copytree(UNLOCKER_DIR, build)" not in _SRC_PY
assert "NVIDIA-kernel-module-source" in _SRC_PY  # 报错文案提示可删掉手工解压目录

with tempfile.TemporaryDirectory() as td:
    src = os.path.join(td, "NvUnlockTool-v1.3.8-win64", "NvUnlockTool", "nv-uefi-unlocker")
    os.makedirs(os.path.join(src, "inputs"))
    with open(os.path.join(src, "make-usbroot.ps1"), "w", encoding="utf-8") as f:
        f.write("x")
    for nm in ("NVIDIA-kernel-module-source-610.43.03.tar.xz", "gsp_rm_boot_dbg.bin", "extra.pkg.tar.zst"):
        with open(os.path.join(src, "inputs", nm), "wb") as f:
            f.write(b"x")
    # 用户/工具预解压出的 NVIDIA 源码树（深路径）
    _deep_root = os.path.join(M._long_path(os.path.join(src, "inputs", "NVIDIA-kernel-module-source-610.43.03")),
                              "src", "libraries", "libspdm", "spdm_secured_message_lib")
    os.makedirs(_deep_root, exist_ok=True)
    with open(os.path.join(_deep_root, "spdm_secured_message_lib.a"), "wb") as f:
        f.write(b"deep")
    # 非 inputs 下的深层文件：仍必须能复制（长路径前缀生效）
    _deep2 = os.path.join(M._long_path(os.path.join(src, "EFI")), *(["d" * 60] * 5))
    os.makedirs(_deep2, exist_ok=True)
    with open(os.path.join(_deep2, "deep.bin"), "wb") as f:
        f.write(b"d2")
    # 上次的 usbroot 输出目录不应被拷走
    os.makedirs(os.path.join(src, "usbroot"))
    with open(os.path.join(src, "usbroot", "tx.ini"), "w", encoding="utf-8") as f:
        f.write("x")

    # 目标根路径故意拉长（贴近 C:/ProgramData/NvUnlockTool/work/build）
    dst = os.path.join(td, "w" * 120, "build")
    M._copy_unlocker_tree(src, dst)
    assert os.path.isfile(os.path.join(dst, "make-usbroot.ps1"))
    assert os.path.isfile(os.path.join(dst, "inputs", "NVIDIA-kernel-module-source-610.43.03.tar.xz"))
    assert os.path.isfile(os.path.join(dst, "inputs", "gsp_rm_boot_dbg.bin"))
    assert os.path.isfile(os.path.join(dst, "inputs", "extra.pkg.tar.zst"))
    assert not os.path.exists(os.path.join(dst, "inputs", "NVIDIA-kernel-module-source-610.43.03")), "预解压源码树必须跳过"
    assert not os.path.exists(os.path.join(dst, "usbroot")), "旧 usbroot 必须跳过"
    _got = []
    for _dp, _dns, _fns in os.walk(M._long_path(dst)):
        for _f in _fns:
            _got.append(os.path.relpath(os.path.join(_dp, _f), M._long_path(dst)))
    assert any(g.startswith("EFI") and g.endswith("deep.bin") for g in _got), "非 inputs 深层文件必须复制成功"

    # 旧版本失败后残留的深层工作目录：_rmtree_safe 必须能清掉（否则重试会继续失败）
    _stale = os.path.join(M._long_path(dst), "stale", "a" * 80, "b" * 80, "c" * 80)
    os.makedirs(_stale, exist_ok=True)
    with open(os.path.join(_stale, "x.txt"), "wb") as f:
        f.write(b"s")
    M._rmtree_safe(dst)
    assert not os.path.exists(M._long_path(dst)), "超长残留目录必须清理干净"
    M._rmtree_safe(src)  # 先清掉深路径源树，避免 tempfile 清理走 shutil.rmtree 在测试宿主上失败
