# -*- coding: utf-8 -*-
"""开机解锁诊断（loader.log / 固件启动顺序 / 结论提示）的单元测试。

运行：python tests/test_diag.py
（不依赖真实显卡与管理员权限；fw boot order 用合成的 bcdedit 输出驱动。）
"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "app"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import NvUnlockTool as M  # noqa: E402

NOW = 1798740000.0  # 任意固定时间戳


def make_log(lines):
    d = tempfile.mkdtemp(prefix="nvu_diag_")
    p = os.path.join(d, "loader.log")
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    os.utime(p, (NOW, NOW))
    return d


BANNER = [
    "[    533ms] INFO : loader::logging: nv-uefi-unlocker v2.3.0-rc7 (tx builds carry the gated transaction; readonly = console output only)",
    "[    647ms] INFO : loader::banner:  armed: \\i_know_what_i_am_doing.txt = 5s auto-run, any key aborts",
    "[   1401ms] INFO : loader: CONFIRM: armed mode (i_know_what_i_am_doing, marker or tx.ini) - 5s countdown auto-runs, ANY key aborts",
]
PROCEED = "[   6469ms] INFO : loader::tx_prep: CONFIRM: 5s armed countdown elapsed - PROCEED (marker file opted in)"


def eq(a, b, msg):
    if a != b:
        raise AssertionError(f"{msg}: {a!r} != {b!r}")


# ---------------------------------------------------------------- 1. ga102 成功解锁
d = make_log(BANNER + [PROCEED,
                       "[   6971ms] INFO : loader: TX: device 10de:2484 -> asset family 'ga102'",
                       "[  13131ms] INFO : loader::tx: HANDOFF-OUT: ss0=0xbadf5040 ss1=0xbadf5040 | tu10x:unlock=false ga/ada:ss0_unlock=true ss1_unlock=true plm_open=true",
                       "[  13179ms] INFO : loader: TX: multi-GPU pass complete (1 target(s): 1 attempted, 0 skipped - per-card verdicts above)"])
log = M.read_loader_log(d)
eq(log["exists"], True, "exists")
eq(log["family"], "ga102", "family")
eq((log["attempted"], log["skipped"]), (1, 0), "attempted/skipped")
eq(log["efi_unlocked"], True, "efi_unlocked")
eq(log["proceeded"], True, "proceeded")
eq(log["aborted"], False, "aborted")
eq(log["outcome"], "unlocked", "outcome unlocked")

# ---------------------------------------------------------------- 2. 倒计时内按键中止
d2 = make_log(BANNER + ["[   2000ms] INFO : loader: CONFIRM: key pressed - ABORT (no writes)"])
log2 = M.read_loader_log(d2)
eq(log2["outcome"], "aborted", "outcome aborted")
eq(log2["efi_unlocked"], None, "aborted efi")
eq(log2["proceeded"], False, "aborted not proceeded")

# ---------------------------------------------------------------- 3. 跳过了本卡（无资产家族）
d3 = make_log(BANNER + [PROCEED,
                        "[  13179ms] INFO : loader: TX: multi-GPU pass complete (1 target(s): 0 attempted, 1 skipped - no asset family)"] )
log3 = M.read_loader_log(d3)
eq((log3["attempted"], log3["skipped"]), (0, 1), "skip counts")
eq(log3["outcome"], "skipped", "outcome skipped")

# ---------------------------------------------------------------- 4. 只有确认屏（中途退出）
d4 = make_log(BANNER + ["[   1401ms] INFO : loader: something stopped here"])
log4 = M.read_loader_log(d4)
eq(log4["outcome"], "confirm_only", "outcome confirm_only")

# ---------------------------------------------------------------- 5. 不存在的分区目录
d5 = tempfile.mkdtemp(prefix="nvu_diag_empty_")
log5 = M.read_loader_log(d5)
eq(log5["exists"], False, "missing exists")
eq(log5["outcome"], "none", "missing outcome")

# ---------------------------------------------------------------- 6. 固件启动顺序解析
FW_TEXT = """Firmware Boot Manager
--------------------
identifier              {fwbootmgr}
displayorder            {11111111-1111-1111-1111-111111111111}
                        {22222222-2222-2222-2222-222222222222}
timeout                 0
"""
_orig_bcd, _orig_fw = M.bcd, M.fw_entries
try:
    M.bcd = lambda args, timeout=60: (0, FW_TEXT if any("fwbootmgr" in str(a) for a in args) else "")
    M.fw_entries = lambda: [("{11111111-1111-1111-1111-111111111111}", "^NVUEFI-Unlocker", ""),
                            ("{22222222-2222-2222-2222-222222222222}", "Windows Boot Manager", "")]
    fw = M.fw_boot_order()
    eq(fw["ok"], True, "fw ok")
    eq(fw["our_pos"], 0, "fw our_pos first")
    eq(fw["first"], "NVUEFI-Unlocker", "fw first desc cleans ^")
    M.bcd = lambda args, timeout=60: (1, "拒绝访问。")
    eq(M.fw_boot_order()["ok"], False, "fw denied")
finally:
    M.bcd, M.fw_entries = _orig_bcd, _orig_fw

# ---------------------------------------------------------------- 7. 三类提示文案
def bd_of(letter, loginfo, mode="tool", dep="2026-12-31T23:20:00"):
    return {"mode": mode, "deployed_at": dep, "letter": letter, "log": loginfo,
            "fw": {"ok": True, "order": [], "our_pos": -1, "first": "", "our_guid": "", "error": ""}}

# 7.1 没有 loader.log → 提示解锁器没运行
h = M.boot_diag_hint(bd_of(d5, log5), unlocked=False)
assert "没有 loader.log" in h and "没有 NVUEFI-Unlocker 启动项" in h, h
# 7.2 loader.log 早于部署时间 → 提示部署后没运行
old = dict(log); old["after_deploy"] = False
h = M.boot_diag_hint(bd_of(d, old), unlocked=False)
assert "旧记录" in h and "没运行解锁器" in h, h
# 7.3 EFI 解锁成功但系统未生效
ok_log = dict(log); ok_log["after_deploy"] = True
h = M.boot_diag_hint(bd_of(d, ok_log), unlocked=False)
assert "unlock=true" in h and "平台复位" in h, h
# 7.4 EFI 判定失败
bad_log = dict(log3); bad_log["after_deploy"] = True; bad_log["efi_unlocked"] = False; bad_log["outcome"] = "not_unlocked"
h = M.boot_diag_hint(bd_of(d3, bad_log), unlocked=False)
assert "unlock=false" in h, h
# 7.5 已解锁时不提示
eq(M.boot_diag_hint(bd_of(d, ok_log), unlocked=True), "", "no hint when unlocked")
# 7.6 模式 none 且无日志时不提示
eq(M.boot_diag_hint({"mode": "none", "log": {"exists": False}, "fw": {}}, unlocked=False), "", "no hint mode none")

# ---------------------------------------------------------------- 8. 运行日志 / 报告文本
lines = M.boot_diag_log_lines(bd_of(d, ok_log), unlocked=False)
assert any("开机解锁日志" in x for x in lines), lines
assert any("unlock=true" in x for x in lines), lines
rep = M.boot_diag_report_lines(bd_of(d5, log5), unlocked=False)
assert any("loader.log：不存在" in x for x in rep), rep
assert any("没有执行" in x for x in rep), rep
rep2 = M.boot_diag_report_lines(bd_of(d, ok_log), unlocked=False)
assert any("loader.log：存在" in x for x in rep2), rep2
assert any("HANDOFF-OUT" in x for x in rep2), rep2

print("ALL DIAG TESTS PASSED")
