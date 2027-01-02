# -*- coding: utf-8 -*-
"""v1.3.9 排查增强测试：固件启动顺序不可读的拦截/提示、兼容模式置顶回读校验、导出诊断包。

运行：python tests/test_diag_bundle.py
"""
import os
import sys
import tempfile
import zipfile
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "app"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import NvUnlockTool as M  # noqa: E402

GUID = "{A1B2C3D4-1111-2222-3333-444455556666}"
G1 = "{11111111-2222-3333-4444-555555555555}"
DEP_PAST = "2027-01-02T11:00:00"


def has(text, *needles, msg=""):
    for n in needles:
        if n not in text:
            raise AssertionError(f"[{msg}] missing {n!r} in: {text[:600]!r}")


# ------------------------------------------- 1. 兼容模式置顶写入后回读校验
_orig_fbo = M.fw_boot_order
_orig_bcd = M.bcd
_orig_fwe = M.fw_entries
try:
    # 1a 回读正常：我们排第 1 位
    M.fw_boot_order = lambda guid="": {
        "ok": True, "order": [{"guid": GUID.lower(), "desc": "NVUEFI-Unlocker"}],
        "our_pos": 0, "our_exists": True, "our_desc": "NVUEFI-Unlocker", "error": ""}
    ok, detail = M.verify_legacy_head(GUID)
    assert ok is True and "第 1 位" in detail and "NVUEFI-Unlocker" in detail, (ok, detail)

    # 1b 被其它启动项顶到后面（回读 pos=1）→ 失败并中止部署
    M.fw_boot_order = lambda guid="": {
        "ok": True, "order": [], "our_pos": 1, "our_exists": True, "our_desc": "NVUEFI-Unlocker", "error": ""}
    ok, detail = M.verify_legacy_head(GUID)
    assert ok is False, detail
    has(detail, "回读校验失败", "第 2 位", "应为第 1 位", "中止部署", msg="pos1")

    # 1c 固件里已找不到该启动项
    M.fw_boot_order = lambda guid="": {
        "ok": True, "order": [], "our_pos": -1, "our_exists": False, "our_desc": "", "error": ""}
    ok, detail = M.verify_legacy_head(GUID)
    assert ok is False, detail
    has(detail, "回读校验失败", "找不到", "NVUEFI-Unlocker", "中止部署", msg="gone")

    # 1d 写入后仍读不到固件启动顺序 → 不再报告“部署完成”
    M.fw_boot_order = lambda guid="": {
        "ok": False, "order": [], "our_pos": -1, "our_exists": False,
        "error": "未解析到 displayorder（bcdedit 原始输出：固件启动管理器 标识符 {fwbootmgr}）"}
    ok, detail = M.verify_legacy_head(GUID)
    assert ok is False, detail
    has(detail, "仍无法读取固件启动顺序", "未解析到 displayorder", "中止部署", "第三方引导", "导出诊断包", msg="unreadable")
    assert "固件启动管理器" not in detail, "card detail should stay concise (raw output left to logs/bundle)"

    # 1e 走真实 fw_boot_order + 桩 bcd：置顶后顺序为 [GUID, Windows] → ok
    M.fw_boot_order = _orig_fbo
    M.bcd = lambda args, timeout=60: (0, f"displayorder  {GUID}\n                {G1}\n")
    M.fw_entries = lambda: [(GUID, "NVUEFI-Unlocker", ""), (G1, "Windows Boot Manager", "")]
    ok, detail = M.verify_legacy_head(GUID)
    assert ok is True and "第 1 位" in detail, (ok, detail)
    # 顺序为 [Windows, GUID] → 顶到第 2 位 → 失败
    M.bcd = lambda args, timeout=60: (0, f"displayorder  {G1}\n                {GUID}\n")
    ok, detail = M.verify_legacy_head(GUID)
    assert ok is False and "第 2 位" in detail, (ok, detail)
    # 读不到 displayorder → 失败
    M.bcd = lambda args, timeout=60: (0, "固件启动管理器\r\n标识符 {fwbootmgr}\r\n")
    ok, detail = M.verify_legacy_head(GUID)
    assert ok is False and "仍无法读取固件启动顺序" in detail and "未解析到 displayorder" in detail, (ok, detail)
finally:
    M.fw_boot_order, M.bcd, M.fw_entries = _orig_fbo, _orig_bcd, _orig_fwe


# ----------------------------- 2. 固件启动顺序不可读：结论卡片 / 日志提示不再误怪 Secure Boot
bd = {"mode": "tool", "deployed_at": DEP_PAST, "letter": "X:", "log": {"exists": False},
      "fw": {"ok": False, "order": [], "our_pos": -1, "our_exists": False,
             "error": "未解析到 displayorder（bcdedit 原始输出：固件启动管理器 标识符 {fwbootmgr}）"},
      "oneshot": False, "compat": True, "rearm_task": ""}
h = M.boot_diag_hint(bd, unlocked=False)
has(h, "固件启动顺序读取失败", "未解析到 displayorder", "第三方引导", "导出诊断包", msg="compat fw unreadable")
assert "Secure Boot 仍开启" not in h, h
assert "固件启动管理器" not in h, "hint should not dump raw output"
assert "请重新部署（修复启动项），详情见下方运行日志" not in h, h
ln = "\n".join(M.boot_diag_log_lines(bd, unlocked=False))
has(ln, "固件启动顺序：读取失败", "未解析到 displayorder", "固件启动管理器", "请导出诊断包", msg="log fw unreadable")

# 一次性触发 + 固件顺序不可读：不要落到“重启太快”的误导分支
bd_os = {"mode": "tool", "deployed_at": DEP_PAST, "letter": "X:", "log": {"exists": False},
         "fw": {"ok": False, "error": "未解析到 displayorder"}, "oneshot": True, "compat": False,
         "rearm_task": "Ready|\\"}
h2 = M.boot_diag_hint(bd_os, unlocked=False)
has(h2, "固件启动顺序读取失败", "BootNext", "导出诊断包", msg="oneshot fw unreadable")
assert "重启太快" not in h2, h2

# 状态栏提示
w = type("W", (), {})()
w.deploy_info = {"mode": "tool", "deployed_at": DEP_PAST, "guid": GUID, "letter": "X:", "legacy_boot": True,
                 "compat_boot": True}
w.boot_diag = {"fw": {"ok": False, "error": "未解析到 displayorder"}}
st = M.MainWindow._state_text(w)
assert "固件启动顺序读取失败" in st and "导出诊断包" in st, st

# 固件顺序读不出来时，部署入口直接给出可操作说明（不再静默降级/假成功）
_od = (M.find_ssdiag, M.find_make_script, M.is_admin, M.firmware_probe, M.run_ps_text)
try:
    called = []

    def _should_not_run(*a, **k):
        called.append(1)
        raise AssertionError("partition step must not run when firmware probe fails")

    M.find_ssdiag = lambda: Path("dummy.exe")
    M.find_make_script = lambda: Path("dummy.ps1")
    M.is_admin = lambda: True
    M.firmware_probe = lambda: {"ok": False, "kind": "uefi-no-order", "pe_type": 2,
                                "bcd_error": "未解析到 displayorder（bcdedit 原始输出：标识符 {fwbootmgr}）"}
    M.run_ps_text = _should_not_run
    got = None
    try:
        M.DeployWorker("1e84", tpc_unlock=False, family="tu10x")._deploy()
    except RuntimeError as e:
        got = str(e)
    assert got, "deploy should fail when fw order unreadable"
    has(got, "displayorder", "第三方引导", "Boot Order Lock", "bcdedit /enum {fwbootmgr}", "导出诊断包", msg="deploy gate")
    assert not called, "partition step should not run"
finally:
    M.find_ssdiag, M.find_make_script, M.is_admin, M.firmware_probe, M.run_ps_text = _od


# -------------------------------------------------------- 3. 导出诊断包（zip）
with tempfile.TemporaryDirectory() as td:
    tdp = Path(td)
    state_p = tdp / "state.json"
    state_p.write_text('{"deployed_at": "2027-01-02T11:00:00", "fw_entry_guid": "%s", '
                       '"boot_mode": "legacy-head", "stick": {"letter": "X:"}}' % GUID, encoding="utf-8")
    cmd_p = tdp / "rearm_bootnext.cmd"
    cmd_p.write_text(f"@echo off\r\nbcdedit /set {{fwbootmgr}} bootsequence {GUID}\r\n", encoding="ascii")
    log_p = tdp / "loader.log"
    log_p.write_text("[ 100ms] INFO : loader: TX: tu10x:unlock=true\n", encoding="utf-8")

    orig = (M.STATE_FILE, M.rearm_cmd_path, M.find_nvuefi_letter, M.run_hidden, M.run_ps_text,
            M.reg_get, M.is_admin, M.firmware_probe)
    calls = []

    def fake_run_hidden(args, cwd=None, timeout=300, enc=None):
        calls.append(list(args))
        exe = str(args[0]).lower()
        if "bcdedit" in exe:
            if "{fwbootmgr}" in args:
                return 0, (f"固件启动管理器\r\n----------------\r\n标识符 {{fwbootmgr}}\r\n"
                           f"displayorder  {GUID}\r\n"), ""
            if "firmware" in args:
                return 0, f"固件应用程序 (101fffff)\r\n标识符 {GUID}\r\n描述 NVUEFI-Unlocker\r\n", ""
            return 0, "Windows 启动管理器\r\n标识符 {bootmgr}\r\n", ""
        if "schtasks" in exe:
            return 0, "任务名: NvUnlockTool-RearmBootNext\r\n状态: 已就绪\r\n", ""
        return 0, "", ""

    def fake_ps(script, extra_args=None, cwd=None, timeout=300):
        if "Win32_BaseBoard" in script:
            return 0, "Manufacturer : Micro-Star International Co., Ltd.\r\nProduct : MAG B560M\r\n", ""
        if "Get-Disk" in script:
            return 0, "Number FriendlyName PartitionStyle\r\n0 NVMe Disk GPT\r\n", ""
        if "Get-ChildItem" in script:
            return 0, "FullName Length\r\nX:\\EFI\\BOOT\\BOOTX64.EFI 1024000\r\nX:\\tx.ini 128\r\n", ""
        return 0, "ok", ""

    try:
        M.STATE_FILE = state_p
        M.rearm_cmd_path = lambda: cmd_p
        M.find_nvuefi_letter = lambda: "X:"
        M.run_hidden = fake_run_hidden
        M.run_ps_text = fake_ps
        M.reg_get = lambda sub, name: 2
        M.is_admin = lambda: True
        M.firmware_probe = lambda: {"ok": False, "kind": "uefi-no-order", "pe_type": 2,
                                    "bcd_error": "未解析到 displayorder"}
        bd_in = {"mode": "tool", "letter": "X:", "log": {"exists": True, "path": str(log_p)}}
        zpath = tdp / "diag.zip"
        p, n = M.write_diag_bundle(zpath, report_text="REPORT-XYZ 诊断报告", boot_diag=bd_in,
                                   deploy_info={"mode": "tool", "letter": "X:"})
        assert p == zpath and zpath.is_file() and n >= 12, (p, n)
        with zipfile.ZipFile(zpath) as z:
            names = sorted(z.namelist())
            expected = ["00_README.txt", "01_report.txt", "02_bcdedit_fwbootmgr.txt", "03_bcdedit_firmware.txt",
                        "04_bcdedit_bootmgr.txt", "05_state.json", "06_rearm_bootnext.cmd", "07_schtasks.txt",
                        "08_hardware.txt", "09_disks.txt", "10_nvuefi_listing.txt", "11_loader.log"]
            assert names == expected, names
            rd = lambda nm: z.read(nm).decode("utf-8-sig", errors="replace")
            has(rd("00_README.txt"), "导出诊断包", "发给作者", "隐私提示", "bcdedit /enum {fwbootmgr}", msg="readme")
            assert "REPORT-XYZ" in rd("01_report.txt")
            has(rd("02_bcdedit_fwbootmgr.txt"), "bcdedit.exe", "/enum {fwbootmgr}", "displayorder", GUID, msg="bcd fw")
            has(rd("03_bcdedit_firmware.txt"), "NVUEFI-Unlocker", msg="bcd firmware")
            has(rd("04_bcdedit_bootmgr.txt"), "Windows 启动管理器", msg="bcd bootmgr")
            has(rd("05_state.json"), "legacy-head", GUID, msg="state")
            has(rd("06_rearm_bootnext.cmd"), "bootsequence", GUID, msg="rearm cmd")
            has(rd("07_schtasks.txt"), "NvUnlockTool-RearmBootNext", msg="schtasks")
            has(rd("08_hardware.txt"), "PEFirmwareType = 2", "MAG B560M", "读不到启动顺序", msg="hardware")
            has(rd("09_disks.txt"), "NVMe Disk", msg="disks")
            has(rd("10_nvuefi_listing.txt"), "X:", "BOOTX64.EFI", "tx.ini", msg="nvuefi listing")
            has(rd("11_loader.log"), "tu10x:unlock=true", msg="loader log")
        # 确认确实调用了 bcdedit 与 schtasks
        flat = " ".join(" ".join(c) for c in calls)
        has(flat, "bcdedit.exe", "/enum {fwbootmgr}", "firmware", "schtasks.exe", "NvUnlockTool-RearmBootNext", msg="cmds")

        # 3b 单项失败不致命：命令执行抛异常时仍生成 zip，失败写进对应文件
        def boom_hidden(*a, **k):
            raise OSError("boom-cmd")
        M.run_hidden = boom_hidden
        z2 = tdp / "diag_fail.zip"
        p2, n2 = M.write_diag_bundle(z2)
        assert p2.is_file() and n2 >= 12
        with zipfile.ZipFile(z2) as z:
            has(z.read("02_bcdedit_fwbootmgr.txt").decode("utf-8-sig"), "boom-cmd", "执行失败", msg="fail soft")
            has(z.read("01_report.txt").decode("utf-8-sig"), "未生成报告", msg="empty report placeholder")
            has(z.read("10_nvuefi_listing.txt").decode("utf-8-sig"), "NVUEFI", msg="listing still present")
    finally:
        (M.STATE_FILE, M.rearm_cmd_path, M.find_nvuefi_letter, M.run_hidden, M.run_ps_text,
         M.reg_get, M.is_admin, M.firmware_probe) = orig


# ------------------------------------------------------- 4. 界面按钮：导出诊断包
src = Path(ROOT, "app", "NvUnlockTool.py").read_text(encoding="utf-8")
has(src, 'QPushButton("导出诊断包")', "def export_diag_bundle", "def write_diag_bundle", "def collect_diag_bundle",
    msg="ui button")
has(src, '"OFF·可开核"', '"OFF·不可开核"', msg="cell labels")

# 4b 界面导出方法（绕过文件对话框/弹窗）：应生成 zip 并写运行日志
with tempfile.TemporaryDirectory() as td:
    zpath = Path(td) / "from_ui.zip"

    class _FakeWin:
        boot_diag = {}
        deploy_info = {}

        def __init__(self):
            self.logs = []

        def build_report(self, include_raw=False):
            assert include_raw is True
            return "FAKE-REPORT-FROM-UI"

        def logline(self, s):
            self.logs.append(s)

    o_sfd, o_info, o_warn = M.QFileDialog.getSaveFileName, M.QMessageBox.information, M.QMessageBox.warning
    o_state = M.STATE_FILE
    o_rh, o_ps, o_find, o_reg, o_adm = M.run_hidden, M.run_ps_text, M.find_nvuefi_letter, M.reg_get, M.is_admin
    try:
        M.QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (str(zpath), "zip"))
        infos = []
        M.QMessageBox.information = staticmethod(lambda *a, **k: infos.append(a))
        M.QMessageBox.warning = staticmethod(lambda *a, **k: (_ for _ in ()).throw(AssertionError("warning: %r" % (a,))))
        M.STATE_FILE = Path(td) / "no_such_state.json"
        M.run_hidden = lambda *a, **k: (0, "stub-out", "")
        M.run_ps_text = lambda *a, **k: (0, "stub-ps", "")
        M.find_nvuefi_letter = lambda: ""
        M.reg_get = lambda sub, name: 2
        M.is_admin = lambda: True
        win = _FakeWin()
        M.MainWindow.export_diag_bundle(win)
        assert zpath.is_file(), "zip not written"
        assert any("诊断包已导出" in s and str(zpath) in s for s in win.logs), win.logs
        assert infos, "should show info dialog"
        with zipfile.ZipFile(zpath) as z:
            has(z.read("01_report.txt").decode("utf-8-sig"), "FAKE-REPORT-FROM-UI", msg="ui report")
            assert "00_README.txt" in z.namelist()
    finally:
        M.QFileDialog.getSaveFileName, M.QMessageBox.information, M.QMessageBox.warning = o_sfd, o_info, o_warn
        M.STATE_FILE = o_state
        M.run_hidden, M.run_ps_text, M.find_nvuefi_letter, M.reg_get, M.is_admin = o_rh, o_ps, o_find, o_reg, o_adm

print("ALL DIAG BUNDLE TESTS PASSED")
