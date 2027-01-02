# -*- coding: utf-8 -*-
"""离屏渲染打赏弹窗与启动模式徽章示例截图。

运行：QT_QPA_PLATFORM=offscreen build/venv/Scripts/python.exe tests/preview_donate.py
"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C://Windows//Fonts")
os.environ.setdefault("NVTOOL_NO_UPDATE_CHECK", "1")
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "app"))

import NvUnlockTool as M  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication(sys.argv)
app.setStyleSheet(M.STYLE)

dq = M.DonateDialog()
dq.show()
for _ in range(4):
    app.processEvents()
assert dq.has_qr, "assets/donate_qr.png 未加载"
assert dq.qr.width() == dq.qr.height() and dq.qr.width() >= 300, (dq.qr.width(), dq.qr.height())
# 关闭按钮不得压扁文字：按钮高度必须 >= 字体行高，且文字像素上下都要留白（曾因全局 ghost 的 11px 上下 padding
# 与 32px 固定高度冲突，把“关闭”两字上下裁掉）
from PySide6.QtWidgets import QPushButton  # noqa: E402
_btn = dq.findChild(QPushButton)
assert _btn is not None and _btn.text() == "关闭", "找不到关闭按钮"
_fm = _btn.fontMetrics()
assert _btn.height() >= _fm.height() + 8, ("关闭按钮太矮", _btn.height(), _fm.height())
_img = _btn.grab().toImage()
_lit = [y for y in range(_img.height())
        if max(_img.pixelColor(x, y).red() + _img.pixelColor(x, y).green() + _img.pixelColor(x, y).blue()
               for x in range(_img.width())) > 330]
assert _lit, "关闭按钮上看不到文字像素"
assert _lit[0] >= 3 and _lit[-1] <= _img.height() - 4, ("关闭按钮文字贴边/被裁切", _lit[0], _lit[-1], _img.height())
out = os.path.join(HERE, "preview_donate.png")
dq.grab().save(out)
print("donate size", dq.width(), dq.height(), "btn", _btn.width(), _btn.height(),
      "text_rows", (_lit[0], _lit[-1]), "has_qr", dq.has_qr, "qr", dq.qr.width(), dq.qr.height(), "->", os.path.basename(out))

# 启动模式徽章四种状态
from PySide6.QtWidgets import QLabel  # noqa: E402
for kind, pe in (("uefi", 2), ("legacy", 1), ("uefi-bcd-error", 2), ("unknown", None)):
    p = {"ok": kind == "uefi", "kind": kind, "pe_type": pe, "bcd_rc": 0 if kind == "uefi" else 1, "bcd_error": ""}
    txt, qss = M.boot_mode_badge(p)
    tip = M.boot_mode_tip(p)
    assert txt and "启动模式" in txt and tip, (kind, txt, tip)
    print(kind, "->", txt, "|", tip.splitlines()[-1][:40])
