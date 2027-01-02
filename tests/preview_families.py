# -*- coding: utf-8 -*-
"""多家族界面离屏渲染 + 尺寸检查（GTX 16 / RTX 20 / RTX 30 / RTX 40）。

运行：QT_QPA_PLATFORM=offscreen build/venv/Scripts/python.exe tests/preview_families.py
"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C://Windows//Fonts")
os.environ.setdefault("NVTOOL_NO_UPDATE_CHECK", "1")
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "app"))
sys.path.insert(0, HERE)

import NvUnlockTool as M  # noqa: E402
import families as F  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

M.MainWindow.do_check = lambda self: None
_REAL_DIAG = M.deploy_diagnostics
_BOOT = {"kind": "uefi"}


def _fake_probe():
    k = _BOOT["kind"]
    if k == "uefi":
        return {"ok": True, "kind": "uefi", "pe_type": 2, "bcd_rc": 0, "bcd_error": ""}
    if k == "legacy":
        return {"ok": False, "kind": "legacy", "pe_type": 1, "bcd_rc": 1, "bcd_error": "拒绝访问"}
    return {"ok": False, "kind": "uefi-bcd-error", "pe_type": 2, "bcd_rc": 1, "bcd_error": "拒绝访问"}


M.firmware_probe = _fake_probe  # 预览不读取本机真实固件状态


def _no_diag(di=None):
    return {}


M.deploy_diagnostics = _no_diag  # 预览不读取本机真实 loader.log / 固件启动顺序

# 模拟用户 v1.3.6 报告：部署记录在，但固件里已经没有 NVUEFI-Unlocker 启动项、loader.log 不存在
_FAKE_GONE = {
    "mode": "tool", "deployed_at": "2027-01-01T01:35:50", "letter": "X:",
    "log": {"exists": False}, "boot_mode": "legacy-head", "oneshot": False, "rearm_task": "",
    "fw": {"ok": True, "first": "Windows Boot Manager", "our_pos": -1, "our_guid": "", "error": "",
           "bootsequence": "", "our_exists": False, "our_desc": "", "desc_changed": False,
           "expected_guid": "{079ca442-05b7-11f2-a6ae-00a7451405c4}",
           "order": [{"guid": "{bbbbbbbb-05b7-11f2-a6ae-00a7451405c4}", "desc": "Windows Boot Manager"}],
           "entries": [{"guid": "{bbbbbbbb-05b7-11f2-a6ae-00a7451405c4}", "desc": "Windows Boot Manager"}]},
}

# v1.3.7 修复场景：部署为一次性触发，重启后解锁器没有运行（固件未执行 BootNext）→ 提示改用兼容模式
_GUIDV7 = "{079ca442-05b7-11f2-a6ae-00a7451405c4}"
_FAKE_MISS = {
    "mode": "tool", "deployed_at": "2027-01-01T01:35:50", "letter": "X:",
    "log": {"exists": False}, "boot_mode": "oneshot", "boot_mode_reason": "",
    "oneshot": True, "compat": False, "rearm_task": "Ready|\\", "pending_reboot": False,
    "fw": {"ok": True, "first": "Windows Boot Manager", "our_pos": 1, "our_guid": _GUIDV7, "error": "",
           "bootsequence": _GUIDV7, "our_exists": True, "our_desc": "NVUEFI-Unlocker", "desc_changed": False,
           "expected_guid": _GUIDV7,
           "order": [{"guid": "{bbbbbbbb-05b7-11f2-a6ae-00a7451405c4}", "desc": "Windows Boot Manager"},
                     {"guid": _GUIDV7, "desc": "NVUEFI-Unlocker"}],
           "entries": [{"guid": "{bbbbbbbb-05b7-11f2-a6ae-00a7451405c4}", "desc": "Windows Boot Manager"},
                       {"guid": _GUIDV7, "desc": "NVUEFI-Unlocker"}]},
}
# v1.3.7 修复场景：SS 已解锁（VERDICT=UNLOCKED）但 TPC 没点亮 → 结论仍落回“可以开核”
_FAKE_PARTIAL = {
    "mode": "tool", "deployed_at": "2027-01-01T01:35:50", "letter": "X:",
    "log": {"exists": True, "path": "X:////loader.log", "size": 184320, "mtime": 0.0,
            "mtime_str": "2027-01-01 18:30:00", "outcome": "unlocked", "this_boot": True,
            "after_deploy": True, "summary": "资产家族 tu10x · 处理 1 张 / 跳过 0 张 · EFI 侧解锁成功（unlock=true）",
            "key_lines": ["[  13131ms] INFO : loader::tx: HANDOFF-OUT: ss0=0x88888888 | tu10x:unlock=true"],
            "tail": ["[  13131ms] INFO : loader::tx: HANDOFF-OUT: ss0=0x88888888 | tu10x:unlock=true"]},
    "boot_mode": "oneshot", "boot_mode_reason": "", "oneshot": True, "compat": False,
    "rearm_task": "Ready|\\", "pending_reboot": False,
    "fw": _FAKE_MISS["fw"],
}


def _mk_deploy(legacy=False, compat=False):
    def _f():
        d = {"mode": "tool", "deployed_at": "2026-12-31T13:50:00",
             "guid": "{1b2c3d4e-0000-4000-8000-000000000001}", "letter": "X:",
             "state": {"app_version": M.APP_VER}, "legacy_boot": legacy}
        if compat:
            d.update({"compat_boot": True, "boot_mode": "legacy-head", "boot_mode_reason": "oneshot-missed",
                      "state": {"app_version": M.APP_VER, "boot_mode": "legacy-head",
                                "boot_mode_reason": "oneshot-missed"}})
        return d
    return _f


M.detect_deployment = _mk_deploy(False)

app = QApplication(sys.argv)
app.setStyleSheet(M.STYLE)

S_3070 = F.make_sample(gpu="NVIDIA GeForce RTX 3070", dev="2484", die="GA104",
                       verdict="UNLOCKED", verdict_fam="ampere", rows=F.rows_for("GA104", off={(4, 0)}),
                       gsp_line="EnableGpuFirmware unset (LEGACY mode)")
S_3060 = F.make_sample(gpu="NVIDIA GeForce RTX 3060", dev="2504", die="GA106",
                       verdict="NOT_UNLOCKED", verdict_fam="ampere", unlocked=False,
                       ss0="0x00000000", ss1="0x00000000", en_sw="0x00000000",
                       rows=F.rows_for("GA106", deff={(0, 3)}))
S_4090 = F.make_sample(gpu="NVIDIA GeForce RTX 4090", dev="2684", fam_line="ad10x (Ada)", die="AD102",
                       verdict="UNLOCKED", verdict_fam="ada",
                       rows=F.rows_for("AD102", off={(1, 0), (2, 0)}, gpc_disabled={0}))
S_4080 = F.make_sample(gpu="NVIDIA GeForce RTX 4080", dev="2704", fam_line="ad10x (Ada)", die="AD103",
                       verdict="UNLOCKED", verdict_fam="ada", rows=F.rows_for("AD103", off={(0, 0), (1, 0)}))
S_4070TIS = F.make_sample(gpu="NVIDIA GeForce RTX 4070 Ti SUPER", dev="2705", fam_line="ad10x (Ada)", die="AD103",
                          verdict="NOT_UNLOCKED", verdict_fam="ada", unlocked=False,
                          ss0="0x00000000", ss1="0x00000000", en_sw="0x00000000",
                          rows=F.rows_for("AD103", off={(0, 0), (1, 0), (6, 0)}, gpc_disabled={3}))
S_1660S = F.make_sample(gpu="NVIDIA GeForce GTX 1660 SUPER", dev="21c4",
                        fam_line="tu11x (Turing TU116/117)", die="TU116",
                        verdict="NOT_UNLOCKED (TU11x fuse-shadow checklist incomplete; FEAT SS0/SS1 are not the verdict)",
                        verdict_fam="turing", unlocked=False, ss0="0x00000000", ss1="0x00000000",
                        en_sw="0x00000000", rows=F.rows_for("TU116", off={(2, 0)}), turing_check=True)

S_4090_STOCK = F.make_sample(gpu="NVIDIA GeForce RTX 4090", dev="2684", fam_line="ad10x (Ada)", die="AD102",
                             verdict="NOT_UNLOCKED", verdict_fam="ada", unlocked=False,
                             ss0="0x00000000", ss1="0x00000000", en_sw="0x00000000",
                             rows=F.rows_for("AD102", off={(1, 0), (2, 0)}, gpc_disabled={0}))
S_2050 = F.make_sample(gpu="NVIDIA GeForce RTX 2050", dev="25ad", fam_line="ga102 (Ampere)", die="GA107",
                       verdict="UNLOCKED", verdict_fam="ampere",
                       rows=F.rows_for("GA107", off={(0, 0), (1, 0)}))
S_2070S = F.make_sample(gpu="NVIDIA GeForce RTX 2070 SUPER", dev="1e84", die="TU104",
                        verdict="NOT_UNLOCKED", verdict_fam="turing", unlocked=False,
                        ss0="0x4060000", ss1="0x5", en_sw="0x00000000",
                        rows=F.rows_for("TU104", off={(0, 0), (1, 0), (2, 0)}, deff={(4, 0)}),
                        turing_check=True)
S_2070S_PARTIAL = F.make_sample(gpu="NVIDIA GeForce RTX 2070 SUPER", dev="1e84", die="TU104",
                                verdict="UNLOCKED", verdict_fam="turing", unlocked=True,
                                ss0="0x88888888", ss1="0x00000008", en_sw="0x00000001",
                                rows=F.rows_for("TU104", off={(0, 0), (1, 0), (2, 0)}, deff={(4, 0)}),
                                turing_check=True)
CASES = [
    ("gtx1660s_can", S_1660S),
    ("rtx2050_done", S_2050),
    ("rtx3070_done", S_3070),
    ("rtx3060_can", S_3060),
    ("rtx4070tis_can", S_4070TIS),
    ("rtx4080_done", S_4080),
    ("rtx4090_done", S_4090),
    ("rtx4090_can", S_4090_STOCK),
    # 旧版置顶部署的迁移提示（v1.3.7）：状态栏 + 结论卡片各多一行，确认 1080p 仍不溢出
    ("rtx4090_can_legacy", S_4090_STOCK),
    ("rtx2050_done_legacy", S_2050),
    # 用户报告形态：旧版部署后启动项已从固件消失（最长的状态栏 + 结论提示组合）
    ("rtx2070s_entry_gone", S_2070S),
    # v1.3.7：Legacy 启动徽章 + 旧版置顶部署提示（最长的头部 + 最长的结论提示）
    ("rtx4090_can_bootlegacy_legacy", S_4090_STOCK),
    # v1.3.7 修复：一次性 BootNext 部署后重启没触发 → 提示改用兼容模式
    ("rtx2070s_bootnext_miss", S_2070S),
    # v1.3.7 修复：SS 已解锁但 TPC 未点亮（部分生效提示）；兼容模式部署状态栏
    ("rtx2070s_partial", S_2070S_PARTIAL),
    ("rtx2050_done_compat", S_2050),
]


def run(name, text):
    d = M.parse_ssdiag(text)
    gone = name.endswith("_entry_gone")
    miss = name.endswith("_bootnext_miss")
    partial = name.endswith("_partial")
    compat = name.endswith("_compat")
    _BOOT["kind"] = "legacy" if "bootlegacy" in name else "uefi"
    M.detect_deployment = _mk_deploy(name.endswith("_legacy") or gone, compat)
    if gone:
        M.deploy_diagnostics = lambda di=None: _FAKE_GONE
    elif miss:
        M.deploy_diagnostics = lambda di=None: _FAKE_MISS
    elif partial:
        M.deploy_diagnostics = lambda di=None: _FAKE_PARTIAL
    else:
        M.deploy_diagnostics = _no_diag
    w = M.MainWindow()
    w.resize(1280, 1100)
    w.show()
    for _ in range(3):
        app.processEvents()
    w._on_boot_probe(_fake_probe())
    w._apply_result(d)
    for _ in range(6):
        app.processEvents()
    cw = w.centralWidget()
    msh = cw.minimumSizeHint()
    got = w.grab()
    out = os.path.join(HERE, f"preview_{name}.png")
    got.save(out)
    ok_w = msh.width() <= 1280
    # 1080p 可用高度（窗口含标题栏/边框约 39px）
    ok_h = got.height() <= 1041
    print(f"{name:16} size={got.width()}x{got.height()}  minW={msh.width()}  "
          f"matrix_rows={len(d['matrix'])}  h_ok_1080p={ok_h}  w_ok={ok_w}  -> {os.path.basename(out)}")
    w.close()
    return ok_w, ok_h


bad = []
for name, text in CASES:
    ok_w, ok_h = run(name, text)
    if not ok_w:
        bad.append(f"{name}: width overflow")
    if not ok_h:
        bad.append(f"{name}: height > 1080p")
print("RESULT:", "OK" if not bad else "; ".join(bad))
sys.exit(1 if bad else 0)
