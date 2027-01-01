# -*- coding: utf-8 -*-
"""v1.3.7 一次性开机触发（BootNext + 开机自检任务）的单元测试。

运行：python tests/test_bootnext.py
（不依赖真实显卡、管理员权限或真实 bcdedit；bcdedit / 任务计划调用均为合成桩。）
"""
import os
import sys
import tempfile
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "app"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import NvUnlockTool as M  # noqa: E402

# 固定“本次开机时间”，让 deploy_diagnostics 的 pending_reboot / this_boot 判定可复现
from datetime import datetime as _dt  # noqa: E402
M.system_boot_ts = lambda: _dt(2027, 1, 1, 12, 0, 0).timestamp()

GUID = "{A1B2C3D4-1111-2222-3333-444455556666}"
GU = GUID.lower()
G1 = "{aaaaaaaa-1111-2222-3333-444444444444}"
G2 = "{bbbbbbbb-1111-2222-3333-444444444444}"


def eq(a, b, msg):
    if a != b:
        raise AssertionError(f"{msg}: {a!r} != {b!r}")


# ------------------------------------------------------------ 1. 触发脚本内容
txt = M.rearm_cmd_text(GUID)
assert txt.startswith("@echo off\r\n"), repr(txt[:40])
assert f"bcdedit /set {{fwbootmgr}} bootsequence {GUID} >nul 2>&1" in txt, txt
assert "for /L %%i in (1,1,20) do (" in txt, txt
assert "if not errorlevel 1 exit /b 0" in txt, txt
assert txt.endswith("\r\n"), repr(txt[-10:])
for bad in ("", "abc", "A1B2C3D4", "{123}", "{}"):
    try:
        M.rearm_cmd_text(bad)
        raise SystemExit(f"rearm_cmd_text({bad!r}) 应拒绝非法 GUID")
    except ValueError:
        pass

# ------------------------------------------------------- 2. {fwbootmgr} 解析
FW = (
    "固件启动管理器\n"
    "----------------\n"
    "标识符                  {fwbootmgr}\n"
    f"displayorder            {G1}\n"
    f"                        {G2}\n"
    f"bootsequence            {GUID}\n"
    "timeout                 0\n"
)
p = M.parse_fwbootmgr(FW)
eq(p["order"], [G1, G2], "displayorder parsed")
eq(p["bootsequence"], GU, "bootsequence parsed + lowercased")
p0 = M.parse_fwbootmgr("displayorder  " + G1 + "\n")
eq((p0["order"], p0["bootsequence"]), ([G1], ""), "no bootsequence")

_ob, _of = M.bcd, M.fw_entries
try:
    M.bcd = lambda args, timeout=60: (0, FW)
    M.fw_entries = lambda: [(G1, "Windows Boot Manager", ""), (G2, "NVUEFI-Unlocker", "")]
    fw = M.fw_boot_order()
    eq(fw["ok"], True, "fw ok")
    eq(fw["bootsequence"], GU, "fw bootsequence")
    eq(fw["our_pos"], 1, "our_pos from desc")
    eq(fw["order"][1]["desc"], "NVUEFI-Unlocker", "order desc")
finally:
    M.bcd, M.fw_entries = _ob, _of

# ------------------------------------------- 3. register_rearm_task 生成与校验
tmp = tempfile.mkdtemp(prefix="nvu_rearm_")
_od, _ops, _ost, _oh = M.data_dir, M.run_ps_text, M.rearm_task_state, M.run_hidden
seen = {}
try:
    M.data_dir = lambda: Path(tmp)

    def _fake_ps(script, extra_args=None, cwd=None, timeout=300):
        seen["ps"] = script
        return (0, "OK", "")

    M.run_ps_text = _fake_ps
    M.rearm_task_state = lambda: "Ready|\\"
    ok, detail = M.register_rearm_task(GUID)
    assert ok, detail
    cmd = (Path(tmp) / "rearm_bootnext.cmd").read_text(encoding="ascii")
    assert f"bootsequence {GUID}" in cmd, cmd
    ps = seen.get("ps", "")
    for need in ("Register-ScheduledTask", M.REARM_TASK, "AtStartup", "NT AUTHORITY\\SYSTEM",
                 str(Path(tmp) / "rearm_bootnext.cmd"), "cmd.exe"):
        assert need in ps, (need, ps)
finally:
    M.data_dir, M.run_ps_text, M.rearm_task_state, M.run_hidden = _od, _ops, _ost, _oh

# 任务状态查询：解析 PowerShell 输出最后一行
_ops = M.run_ps_text
try:
    M.run_ps_text = lambda script, extra_args=None, cwd=None, timeout=300: (0, "\nReady|\\\n", "")
    eq(M.rearm_task_state(), "Ready|\\", "task state parse")
    M.run_ps_text = lambda script, extra_args=None, cwd=None, timeout=300: (1, "", "not found")
    eq(M.rearm_task_state(), "", "task state missing")
finally:
    M.run_ps_text = _ops

# ------------------------------------------------------- 4. 旧部署 → legacy_boot
_ol = M.load_state
try:
    M.load_state = lambda: {"deployed_at": "2026-12-31T23:50:00", "fw_entry_guid": GUID}
    di = M.detect_deployment()
    eq(di["mode"], "tool", "mode tool")
    eq(di["legacy_boot"], True, "old state is legacy")
    M.load_state = lambda: {"deployed_at": "2027-01-01T10:00:00", "fw_entry_guid": GUID,
                            "boot_mode": "oneshot"}
    eq(M.detect_deployment()["legacy_boot"], False, "oneshot state not legacy")
finally:
    M.load_state = _ol

# ------------------------------------------- 5. 一次性触发下的诊断提示不误报
FW_OK = {"ok": True, "order": [], "our_pos": 3, "first": "", "our_guid": GU, "error": "",
         "bootsequence": ""}
bd = {"mode": "tool", "deployed_at": "2027-01-01T10:00:00", "letter": "X:",
      "log": {"exists": False}, "fw": FW_OK, "oneshot": True, "rearm_task": "Ready|\\"}
h = M.boot_diag_hint(bd, unlocked=False)
assert "自检任务缺失" not in h and "BootNext" in h, h
h2 = M.boot_diag_hint(dict(bd, rearm_task=""), unlocked=False)
assert "自检任务缺失" in h2, h2
h3 = M.boot_diag_hint(dict(bd, rearm_task="Disabled|\\"), unlocked=False)
assert "自检任务缺失" in h3, h3

lines = M.boot_diag_log_lines(bd, unlocked=False)
assert any("一次性触发" in x for x in lines), lines
assert any("开机自检任务" in x for x in lines), lines
assert not any("不在第一位" in x for x in lines), lines

rep = M.boot_diag_report_lines(bd, unlocked=False)
assert any("一次性 BootNext" in x for x in rep), rep
assert any("一次性触发，位置正常" in x for x in rep), rep
assert not any("不在第一位" in x for x in rep), rep

# 旧部署（legacy）仍给出原来的“不在第 1 位”提示
bd_old = dict(bd, oneshot=False, rearm_task="")
h_old = M.boot_diag_hint(bd_old, unlocked=False)
assert "第 4 位" in h_old and "重新部署修复" in h_old, h_old
lines_old = M.boot_diag_log_lines(bd_old, unlocked=False)
assert any("旧版置顶方式" in x for x in lines_old), lines_old
rep_old = M.boot_diag_report_lines(bd_old, unlocked=False)
assert any("旧版置顶方式" in x for x in rep_old), rep_old

# 一次性触发下，loader.log 存在且早于部署 → 仍是“部署后没运行”提示
old_log = {"exists": True, "after_deploy": False, "mtime_str": "2027-01-01 09:00:00",
           "outcome": "unlocked"}
h4 = M.boot_diag_hint(dict(bd, log=old_log), unlocked=False)
assert "旧记录" in h4, h4

# ------------------------- 6. 自检任务：BootNext 失败时把启动项追加回顺序再重试
assert f"bcdedit /set {{fwbootmgr}} displayorder {GUID} /addlast >nul 2>&1" in txt, txt
assert txt.index("displayorder") < txt.index("for /L %%i"), "先尝试补回启动顺序，再进入重试循环"

# ------------------------- 7. 固件启动项按 GUID 识别（描述被改写 / 掉出顺序 / 已删除）
FW_G1_ONLY = "displayorder            " + G1 + "\n"
_ob, _of = M.bcd, M.fw_entries
try:
    M.bcd = lambda args, timeout=60: (0, FW_G1_ONLY)
    # 7.1 描述被固件改写（仍按 GUID 认出来）
    M.fw_entries = lambda: [(G1, "Windows Boot Manager", ""), (GUID, "UEFI OS", "")]
    fw = M.fw_boot_order(GUID)
    eq(fw["ok"], True, "guid ok")
    eq(fw["our_pos"], -1, "guid desc-changed not in this order")
    eq(fw["our_exists"], True, "guid desc-changed still registered")
    eq(fw["desc_changed"], True, "guid desc-changed flag")
    eq(fw["our_desc"], "UEFI OS", "guid desc-changed desc")
    # 7.2 在启动顺序里但描述被改写
    FW_WITH_OURS = "displayorder            " + G1 + "\n                        " + GUID + "\n"
    M.bcd = lambda args, timeout=60: (0, FW_WITH_OURS)
    fw = M.fw_boot_order(GUID)
    eq(fw["our_pos"], 1, "guid in order pos")
    eq(fw["our_exists"], True, "guid in order exists")
    eq(fw["desc_changed"], True, "guid in order desc_changed")
    # 7.3 掉出启动顺序（固件里还登记着）
    M.bcd = lambda args, timeout=60: (0, FW_G1_ONLY)
    M.fw_entries = lambda: [(G1, "Windows Boot Manager", ""), (GUID, "NVUEFI-Unlocker", "")]
    fw = M.fw_boot_order(GUID)
    eq((fw["our_pos"], fw["our_exists"], fw["desc_changed"]), (-1, True, False), "dropped from order")
    # 7.4 固件里已彻底找不到（被清理 / BIOS 重置）
    M.fw_entries = lambda: [(G1, "Windows Boot Manager", "")]
    fw = M.fw_boot_order(GUID)
    eq((fw["our_pos"], fw["our_exists"]), (-1, False), "entry deleted from firmware")
    eq(fw["expected_guid"], GU, "expected_guid lowercased")
    # 7.5 无 GUID 时仍按描述匹配（手工部署 / 旧记录）
    M.bcd = lambda args, timeout=60: (0, FW_WITH_OURS)
    M.fw_entries = lambda: [(G1, "Windows Boot Manager", ""), (GUID, "NVUEFI-Unlocker", "")]
    fw = M.fw_boot_order("")
    eq((fw["our_pos"], fw["our_exists"]), (1, True), "desc fallback match")
finally:
    M.bcd, M.fw_entries = _ob, _of

# ------------------------- 8. 报告里的启动项丢失场景（用户 v1.3.6 报告：记录在、启动项没了）
tmp = tempfile.mkdtemp(prefix="nvu_novlog_")
_od, _ob, _of, _ost = M.data_dir, M.bcd, M.fw_entries, M.rearm_task_state
try:
    M.bcd = lambda args, timeout=60: (0, FW_G1_ONLY)
    M.fw_entries = lambda: [(G1, "Windows Boot Manager", "")]
    M.rearm_task_state = lambda: "Ready|\\"
    di = {"mode": "tool", "deployed_at": "2027-01-01T01:35:50", "guid": GUID, "letter": tmp,
          "state": {"deployed_at": "2027-01-01T01:35:50", "fw_entry_guid": GUID}}
    bd_missing = M.deploy_diagnostics(di)
    eq(bd_missing["fw"]["our_exists"], False, "diag: entry gone")
    eq(bd_missing["oneshot"], False, "diag: legacy state")
    h = M.boot_diag_hint(bd_missing, unlocked=False)
    assert "没有 NVUEFI-Unlocker 启动项" in h and "重新部署（修复启动项）" in h and "一次性触发" in h, h
    ln = "\n".join(M.boot_diag_log_lines(bd_missing, unlocked=False))
    assert "固件里没有 NVUEFI-Unlocker 启动项" in ln and "记录 " + GU in ln, ln
    rp = "\n".join(M.boot_diag_report_lines(bd_missing, unlocked=False))
    assert "固件里已找不到该启动项" in rp and GU in rp, rp
    assert "启动项仍在固件中" not in rp, rp
    # 掉出顺序（固件里还在）
    M.fw_entries = lambda: [(G1, "Windows Boot Manager", ""), (GUID, "NVUEFI-Unlocker", "")]
    bd_dropped = M.deploy_diagnostics(di)
    eq((bd_dropped["fw"]["our_pos"], bd_dropped["fw"]["our_exists"]), (-1, True), "diag: dropped")
    h = M.boot_diag_hint(bd_dropped, unlocked=False)
    assert "已不在启动顺序里" in h and "重新部署（修复启动项）" in h, h
    rp = "\n".join(M.boot_diag_report_lines(bd_dropped, unlocked=False))
    assert "启动项仍在固件中，但已掉出启动顺序" in rp, rp
    # 一次性触发下的两种异常
    bd_os = dict(bd_missing, oneshot=True, boot_mode="oneshot", rearm_task="Ready|\\")
    h = M.boot_diag_hint(bd_os, unlocked=False)
    assert "固件里已找不到 NVUEFI-Unlocker 启动项" in h and "重建" in h, h
    bd_os2 = dict(bd_dropped, oneshot=True, boot_mode="oneshot", rearm_task="Ready|\\")
    h = M.boot_diag_hint(bd_os2, unlocked=False)
    assert "已不在启动顺序里" in h and "BootNext 仍可直接调用" in h, h
    # 一次性触发、位置正常：不出现丢失提示
    M.bcd = lambda args, timeout=60: (0, FW_WITH_OURS)
    M.fw_entries = lambda: [(G1, "Windows Boot Manager", ""), (GUID, "NVUEFI-Unlocker", "")]
    bd_ok = dict(bd_missing, oneshot=True, boot_mode="oneshot", rearm_task="Ready|\\")
    bd_ok = M.deploy_diagnostics(di)
    h = M.boot_diag_hint(dict(bd_ok, oneshot=True), unlocked=False)
    assert "BootNext" in h and "找不到" not in h and "不在启动顺序" not in h, h
finally:
    M.data_dir, M.bcd, M.fw_entries, M.rearm_task_state = _od, _ob, _of, _ost

print("ALL BOOTNEXT TESTS PASSED")
