# -*- coding: utf-8 -*-
"""v1.3.7 修复：开核重启后仍显示“可以开核”的诊断 / 自愈（兼容模式）测试。

覆盖两类情形：
  A. 重启时解锁器没有运行（一次性 BootNext 没被固件执行 / 任务没赶上 / 尚未重启）
     → 区分提示；固件不执行 BootNext 时重新部署自动改用兼容模式（置顶启动）；
  B. 解锁器运行了但结果仍是未解锁（进 Windows 后掉锁 / 只解锁了 SS、TPC 没点亮）。

运行：python tests/test_reboot_still_can.py
"""
import os
import sys
import tempfile
import time
import types
from datetime import datetime
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "app"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import NvUnlockTool as M  # noqa: E402

GUID = "{A1B2C3D4-1111-2222-3333-444455556666}"
GU = GUID.lower()
G1 = "{aaaaaaaa-1111-2222-3333-444444444444}"
BOOT_TS = datetime(2027, 1, 2, 12, 0, 0).timestamp()
DEP_PAST = "2027-01-02T11:00:00"
DEP_NOW = "2027-01-02T12:05:00"


def eq(a, b, msg):
    if a != b:
        raise AssertionError(f"{msg}: {a!r} != {b!r}")


def make_loader_log(tmp, lines, mtime):
    p = Path(tmp) / "loader.log"
    p.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    os.utime(p, (mtime, mtime))
    return str(p)


OK_LINES = [
    "[    533ms] INFO : loader::logging: nv-uefi-unlocker v2.3.0-rc7",
    "[   1401ms] INFO : loader: CONFIRM: armed mode - 5s countdown auto-runs, ANY key aborts",
    "[   6469ms] INFO : loader::tx_prep: CONFIRM: 5s armed countdown elapsed - PROCEED (marker file opted in)",
    "[   6971ms] INFO : loader: TX: device 10de:1e84 -> asset family 'tu10x'",
    "[  13131ms] INFO : loader::tx: HANDOFF-OUT: ss0=0x88888888 ss1=0x00000008 | tu10x:unlock=true",
    "[  13179ms] INFO : loader: TX: multi-GPU pass complete (1 target(s): 1 attempted, 0 skipped - per-card verdicts above)",
]

# ---------------------------------------------------------------- 1. 部署尚未重启
_ost, _ob, _of, _od = M.system_boot_ts, M.bcd, M.fw_entries, M.rearm_task_state
try:
    M.system_boot_ts = lambda: BOOT_TS
    M.bcd = lambda args, timeout=60: (0, "displayorder  " + G1 + "\n")
    M.fw_entries = lambda: [(G1, "Windows Boot Manager", "")]
    M.rearm_task_state = lambda: "Ready|\\"
    tmp = tempfile.mkdtemp(prefix="nvu_reboot_")
    di = {"mode": "tool", "deployed_at": DEP_NOW, "guid": GUID, "letter": tmp,
          "state": {"deployed_at": DEP_NOW, "fw_entry_guid": GUID, "boot_mode": "oneshot"}}
    bd = M.deploy_diagnostics(di)
    eq(bd["pending_reboot"], True, "deployed after boot -> pending reboot")
    eq(bd["oneshot"], True, "oneshot flag")
    eq(bd["compat"], False, "not compat")
    h = M.boot_diag_hint(bd, unlocked=False)
    assert "尚未重启" in h and "重新检查" in h, h
    eq(M.oneshot_fallback_reason(bd, unlocked=False), "", "pending reboot is not a BootNext miss")
finally:
    M.system_boot_ts, M.bcd, M.fw_entries, M.rearm_task_state = _ost, _ob, _of, _od

# ------------------------------------- 2. 本次开机没跑解锁器：一次性 BootNext 未被执行
# 固件启动顺序里有我们的项、自检任务就绪、loader.log 不存在 → 判定为 BootNext 没执行
FW_OURS = ("displayorder  " + G1 + "\n                " + GUID + "\n")
try:
    M.system_boot_ts = lambda: BOOT_TS
    M.bcd = lambda args, timeout=60: (0, FW_OURS)
    M.fw_entries = lambda: [(G1, "Windows Boot Manager", ""), (GUID, "NVUEFI-Unlocker", "")]
    M.rearm_task_state = lambda: "Ready|\\"
    tmp = tempfile.mkdtemp(prefix="nvu_reboot_")
    di = {"mode": "tool", "deployed_at": DEP_PAST, "guid": GUID, "letter": tmp,
          "state": {"deployed_at": DEP_PAST, "fw_entry_guid": GUID, "boot_mode": "oneshot"}}
    bd = M.deploy_diagnostics(di)
    eq((bd["pending_reboot"], bd["oneshot"], bd["compat"]), (False, True, False), "oneshot diag")
    eq(bd["fw"]["our_pos"], 1, "entry at end of order")
    h = M.boot_diag_hint(bd, unlocked=False)
    assert "没有 loader.log" in h and "一次性触发（BootNext）" in h and "兼容模式" in h, h
    eq(M.oneshot_fallback_reason(bd, unlocked=False), "bootnext", "fallback reason")
    eq(M.oneshot_fallback_reason(bd, unlocked=True), "", "unlocked -> no fallback")
    # 自检任务缺失/禁用 → 先提示任务问题，不切兼容模式
    for task_state in ("", "Disabled|\\"):
        bd_t = dict(bd, rearm_task=task_state)
        assert "自检任务缺失" in M.boot_diag_hint(bd_t, unlocked=False)
        eq(M.oneshot_fallback_reason(bd_t, unlocked=False), "", "task missing -> no compat")
    # 启动项掉出启动顺序 → 先提示重建，不切兼容模式
    M.bcd = lambda args, timeout=60: (0, "displayorder  " + G1 + "\n")
    bd_d = M.deploy_diagnostics(di)
    assert "已不在启动顺序里" in M.boot_diag_hint(bd_d, unlocked=False)
    eq(M.oneshot_fallback_reason(bd_d, unlocked=False), "", "dropped entry -> no compat")
    # 固件里彻底没这个项 → 提示重建
    M.fw_entries = lambda: [(G1, "Windows Boot Manager", "")]
    bd_g = M.deploy_diagnostics(di)
    assert "固件里已找不到 NVUEFI-Unlocker 启动项" in M.boot_diag_hint(bd_g, unlocked=False)
    eq(M.oneshot_fallback_reason(bd_g, unlocked=False), "", "entry gone -> no compat")
finally:
    M.system_boot_ts, M.bcd, M.fw_entries, M.rearm_task_state = _ost, _ob, _of, _od

# --------------------------- 3. 以前跑过解锁器（但本次开机没跑）：区分“这次的日志”与“旧日志”
try:
    M.system_boot_ts = lambda: BOOT_TS
    M.bcd = lambda args, timeout=60: (0, FW_OURS)
    M.fw_entries = lambda: [(G1, "Windows Boot Manager", ""), (GUID, "NVUEFI-Unlocker", "")]
    M.rearm_task_state = lambda: "Ready|\\"
    tmp = tempfile.mkdtemp(prefix="nvu_reboot_")
    make_loader_log(tmp, OK_LINES, BOOT_TS - 3600)  # 上一次开机写的
    di = {"mode": "tool", "deployed_at": DEP_PAST, "guid": GUID, "letter": tmp,
          "state": {"deployed_at": DEP_PAST, "fw_entry_guid": GUID, "boot_mode": "oneshot"}}
    bd = M.deploy_diagnostics(di)
    eq(bd["log"]["exists"], True, "old log exists")
    eq(bd["log"]["this_boot"], False, "old log is not this boot")
    eq(bd["log"]["after_deploy"], True, "old log is after deploy")
    h = M.boot_diag_hint(bd, unlocked=False)
    assert "本次开机没有运行解锁器" in h and "15 秒" in h and "平台复位" not in h, h
    eq(M.oneshot_fallback_reason(bd, unlocked=False), "", "worked before -> timing miss, not compat")
    # 本次开机刚写的日志（unlock=true）但显卡仍未解锁 → 进 Windows 后掉锁
    make_loader_log(tmp, OK_LINES, BOOT_TS + 30)
    bd2 = M.deploy_diagnostics(di)
    eq(bd2["log"]["this_boot"], True, "fresh log is this boot")
    h2 = M.boot_diag_hint(bd2, unlocked=False)
    assert "unlock=true" in h2 and "平台复位" in h2, h2
    eq(M.oneshot_fallback_reason(bd2, unlocked=False), "", "loader ran -> not BootNext miss")
finally:
    M.system_boot_ts, M.bcd, M.fw_entries, M.rearm_task_state = _ost, _ob, _of, _od

# ---------------------------------------------------- 4. 兼容模式（置顶启动）的文案与状态
bd_c = {"mode": "tool", "deployed_at": DEP_PAST, "letter": "X:", "log": {"exists": False},
        "fw": {"ok": True, "order": [], "our_pos": 0, "first": "NVUEFI-Unlocker", "our_guid": GU,
               "error": "", "our_exists": True, "bootsequence": ""},
        "oneshot": False, "compat": True, "rearm_task": ""}
assert "兼容模式" in M.boot_diag_hint(bd_c, unlocked=False) and "Secure Boot" in M.boot_diag_hint(bd_c, unlocked=False)
ln = "\n".join(M.boot_diag_log_lines(bd_c, unlocked=False))
assert "兼容模式" in ln and "旧版置顶方式" not in ln, ln
rp = "\n".join(M.boot_diag_report_lines(bd_c, unlocked=False))
assert "兼容模式" in rp and "旧版置顶方式" not in rp, rp
# 兼容模式下被顶到第 2 位 → 明确提示重新部署
bd_c2 = dict(bd_c, fw=dict(bd_c["fw"], our_pos=1))
assert "兼容模式下" in M.boot_diag_hint(bd_c2, unlocked=False)
# 状态栏文案
w = types.SimpleNamespace(deploy_info={"mode": "tool", "deployed_at": DEP_PAST, "guid": GUID, "letter": "X:",
                                       "legacy_boot": True, "compat_boot": True,
                                       "boot_mode_reason": "oneshot-missed"}, boot_diag={})
st_txt = M.MainWindow._state_text(w)
assert "兼容模式" in st_txt and "一次性 BootNext 未生效" in st_txt and "旧版置顶方式" not in st_txt, st_txt
w2 = types.SimpleNamespace(deploy_info={"mode": "tool", "deployed_at": DEP_PAST, "guid": GUID, "letter": "X:",
                                        "legacy_boot": True, "compat_boot": False}, boot_diag={})
assert "旧版置顶方式" in M.MainWindow._state_text(w2)
# detect_deployment：legacy-head 视为兼容模式，v1.3.6 旧记录（无 boot_mode）不算
_ol = M.load_state
try:
    M.load_state = lambda: {"deployed_at": DEP_PAST, "fw_entry_guid": GUID, "boot_mode": "legacy-head",
                            "boot_mode_reason": "oneshot-missed"}
    di = M.detect_deployment()
    eq((di["compat_boot"], di["legacy_boot"], di["boot_mode_reason"]), (True, True, "oneshot-missed"), "compat state")
    M.load_state = lambda: {"deployed_at": DEP_PAST, "fw_entry_guid": GUID}
    di = M.detect_deployment()
    eq((di["compat_boot"], di["legacy_boot"]), (False, True), "old state not compat")
    M.load_state = lambda: {"deployed_at": DEP_PAST, "fw_entry_guid": GUID, "boot_mode": "oneshot"}
    di = M.detect_deployment()
    eq((di["compat_boot"], di["legacy_boot"]), (False, False), "oneshot state")
finally:
    M.load_state = _ol

# ------------------------------------------- 5. 部分生效：VERDICT=UNLOCKED 但 TPC 没点亮
D_PARTIAL = {"family": "tu10x", "unlocked": True, "off": 4, "gpc_off": 0, "active_tpc": 20, "full_tpc": 24}
bd_live = {"mode": "tool", "log": {"exists": True, "outcome": "unlocked", "this_boot": True}}
h = M.partial_unlock_hint(bd_live, D_PARTIAL)
assert "部分生效" in h and "tpc_unlock" in h and "4 个健康 TPC" in h, h
# 本次开机没跑解锁器 → 说明可能来自残留
h_old = M.partial_unlock_hint({"mode": "tool", "log": {"exists": True, "outcome": "unlocked", "this_boot": False}},
                              D_PARTIAL)
assert "本次开机解锁器没有运行" in h_old, h_old
# 未解锁 / 非 Turing / 没有可回收 TPC → 不输出
eq(M.partial_unlock_hint(bd_live, dict(D_PARTIAL, unlocked=False)), "", "not unlocked")
eq(M.partial_unlock_hint(bd_live, dict(D_PARTIAL, family="ga102")), "", "non-turing")
eq(M.partial_unlock_hint(bd_live, dict(D_PARTIAL, off=0)), "", "nothing to reclaim")

# ------------------------------------------- 6. DeployWorker 兼容模式开关
eq(M.DeployWorker("1e84").prefer_legacy, False, "default oneshot")
eq(M.DeployWorker("1e84", prefer_legacy=True).prefer_legacy, True, "prefer legacy")
eq(M.DeployWorker("1e84", prefer_legacy=True).gsp, True, "turing still gsp")

print("ALL REBOOT-STILL-CAN TESTS PASSED")
