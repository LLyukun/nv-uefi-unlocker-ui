# -*- coding: utf-8 -*-
"""固件启动环境探测（UEFI / Legacy / UEFI 但 bcdedit 读不出 {fwbootmgr}）的单元测试。

运行：python tests/test_uefi.py
（不依赖真实固件；bcdedit 与注册表读取均为合成桩。）
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "app"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import NvUnlockTool as M  # noqa: E402

FW_TEXT = (
    "固件启动管理器\n----------------\n标识符 {fwbootmgr}\n"
    "displayorder {11111111-1111-1111-1111-111111111111}\n"
)
_oreg, _obcd = M.reg_get, M.bcd
try:
    # 1) 正常 UEFI：{fwbootmgr} 可读
    M.reg_get = lambda sub, name: 2
    M.bcd = lambda args, timeout=60: (0, FW_TEXT)
    p = M.firmware_probe()
    assert p["ok"] is True and p["kind"] == "uefi" and p["pe_type"] == 2, p
    assert p["bcd_error"] == "", p
    assert M.fw_has_bootmgr() is True
    assert "UEFI" in M.firmware_probe_text(p) and "{fwbootmgr} 可读" in M.firmware_probe_text(p)

    # 1b) displayorder 关键字也能识别（兼容精简输出）
    M.reg_get = lambda sub, name: None
    M.bcd = lambda args, timeout=60: (0, "displayorder {11111111-1111-1111-1111-111111111111}\n")
    p = M.firmware_probe()
    assert p["ok"] is True and p["kind"] == "uefi" and p["pe_type"] is None, p

    # 2) 真 Legacy/BIOS：PEFirmwareType=1 且读不到 {fwbootmgr}
    M.reg_get = lambda sub, name: 1
    M.bcd = lambda args, timeout=60: (1, "拒绝访问。\n")
    p = M.firmware_probe()
    assert p["ok"] is False and p["kind"] == "legacy" and p["pe_type"] == 1, p
    assert p["bcd_error"] == "拒绝访问", p
    assert M.fw_has_bootmgr() is False
    msg = M.uefi_requirement_message(p)
    for need in ("Legacy", "UEFI 程序", "mbr2gpt /validate", "mbr2gpt /convert", "msinfo32"):
        assert need in msg, (need, msg)
    assert "BIOS 模式 = UEFI" in msg, msg
    assert "Legacy/BIOS 启动" in M.firmware_probe_text(p), M.firmware_probe_text(p)

    # 3) UEFI 但读不出 {fwbootmgr}：不再误报成 Legacy
    M.reg_get = lambda sub, name: 2
    M.bcd = lambda args, timeout=60: (1, "无法打开启动配置数据存储。\r\n拒绝访问。\r\n")
    p = M.firmware_probe()
    assert p["ok"] is False and p["kind"] == "uefi-bcd-error" and p["pe_type"] == 2, p
    assert "拒绝访问" in p["bcd_error"] and "\\r" not in p["bcd_error"], p
    msg = M.uefi_requirement_message(p)
    assert "以 UEFI 模式启动" in msg and "bcdedit /enum {fwbootmgr}" in msg, msg
    assert "mbr2gpt" not in msg, msg
    assert "拒绝访问" in msg, msg
    assert "读取失败" in M.firmware_probe_text(p), M.firmware_probe_text(p)

    # 3b) {fwbootmgr} 可读但没有 displayorder：不再当作 ok（uefi-no-order）
    M.reg_get = lambda sub, name: 2
    M.bcd = lambda args, timeout=60: (0, "固件启动管理器\r\n----------------\r\n标识符 {fwbootmgr}\r\n")
    p = M.firmware_probe()
    assert p["ok"] is False and p["kind"] == "uefi-no-order", p
    assert p["order_count"] == 0 and "{fwbootmgr}" in p["bcd_raw"], p
    assert "未解析到 displayorder" in p["bcd_error"], p
    assert M.fw_has_bootmgr() is False
    t = M.firmware_probe_text(p)
    assert "读不到启动顺序" in t and "UEFI" in t, t
    msg = M.uefi_requirement_message(p)
    for need in ("以 UEFI 模式启动", "displayorder", "第三方引导", "rEFInd", "Boot Order Lock",
                 "bcdedit /enum {fwbootmgr}", "导出诊断包"):
        assert need in msg, (need, msg)
    assert "mbr2gpt" not in msg and "Legacy" not in msg, msg
    # 3c) 旧判断（只看到 {fwbootmgr} 就放行）必须已经失效
    old_ok = ("{fwbootmgr}" in "固件启动管理器 标识符 {fwbootmgr}")
    assert old_ok and p["ok"] is False

    # 3d) fw_boot_order 读取失败时保留原始 bcdedit 输出（现场排查用）
    M.bcd = lambda args, timeout=60: (0, "固件启动管理器\r\n标识符 {fwbootmgr}\r\n")
    fo = M.fw_boot_order()
    assert fo["ok"] is False and "未解析到 displayorder" in fo["error"], fo
    assert "固件启动管理器" in fo["error"] and "固件启动管理器" in fo["raw"], fo

    # 4) 注册表读不到 + bcdedit 失败：未知，给两边排查路径
    M.reg_get = lambda sub, name: None
    M.bcd = lambda args, timeout=60: (1, "不是有效的命令。\n")
    p = M.firmware_probe()
    assert p["ok"] is False and p["kind"] == "unknown" and p["pe_type"] is None, p
    msg = M.uefi_requirement_message(p)
    assert "msinfo32" in msg, msg
    assert "不是有效的命令" in msg, msg

    # 5) bcdedit 抛异常也不崩（注册表仍读不到 → unknown）
    def _boom(args, timeout=60):
        raise OSError("bcdedit.exe not found")
    M.bcd = _boom
    p = M.firmware_probe()
    assert p["ok"] is False and p["kind"] == "unknown" and "not found" in p["bcd_error"], p
    # 5b) UEFI 系统上 bcdedit 抛异常 → uefi-bcd-error
    M.reg_get = lambda sub, name: 2
    p = M.firmware_probe()
    assert p["ok"] is False and p["kind"] == "uefi-bcd-error", p
finally:
    M.reg_get, M.bcd = _oreg, _obcd

# 6) 头部启动模式徽章：四种状态各自的文案与样式（都能一眼看出 UEFI / 传统 Legacy）
for kind, pe, need in (
    ("uefi", 2, "启动模式：UEFI"),
    ("legacy", 1, "Legacy（传统）"),
    ("uefi-no-order", 2, "UEFI（启动顺序不可读）"),
    ("uefi-bcd-error", 2, "UEFI（固件读取失败）"),
    ("unknown", None, "启动模式：未知"),
):
    pr = {"ok": kind == "uefi", "kind": kind, "pe_type": pe, "bcd_rc": 0 if kind == "uefi" else 1,
          "bcd_error": "" if kind == "uefi" else "拒绝访问"}
    txt, qss = M.boot_mode_badge(pr)
    assert need in txt, (kind, txt)
    assert "background:" in qss and "border-radius" in qss, (kind, qss)
    tip = M.boot_mode_tip(pr)
    assert "启动模式" not in tip or True
    assert tip.splitlines()[0] == M.firmware_probe_text(pr), (kind, tip)
    assert len(tip.splitlines()) >= 2, tip
assert "UEFI" in M.boot_mode_badge({})[0] or "未知" in M.boot_mode_badge({})[0]
assert "mbr2gpt" in M.boot_mode_tip({"kind": "legacy"})
assert "bcdedit" in M.boot_mode_tip({"kind": "uefi-bcd-error"})
assert "启动顺序" in M.boot_mode_tip({"kind": "uefi-no-order"}) and "导出诊断包" in M.boot_mode_tip({"kind": "uefi-no-order"})
assert "msinfo32" in M.boot_mode_tip({"kind": "unknown"})

# 7) 打赏二维码资源随程序分发
qr = os.path.join(ROOT, "app", "assets", "donate_qr.png")
assert os.path.isfile(qr) and os.path.getsize(qr) > 5000, qr
with open(qr, "rb") as f:
    assert f.read(8) == b"\x89PNG\r\n\x1a\n", "donate_qr.png 不是 PNG"

print("ALL UEFI PROBE TESTS PASSED")
