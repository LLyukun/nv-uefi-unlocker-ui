# -*- coding: utf-8 -*-
"""离屏渲染「联系作者」弹窗（微信二维码）示例截图。

运行：QT_QPA_PLATFORM=offscreen build/venv/Scripts/python.exe tests/preview_contact.py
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
from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

app = QApplication(sys.argv)
app.setStyleSheet(M.STYLE)

dq = M.ContactDialog()
dq.show()
for _ in range(4):
    app.processEvents()
assert dq.has_qr, "assets/wechat_qr.png 未加载"
assert dq.qr.width() == dq.qr.height() and dq.qr.width() >= 300, (dq.qr.width(), dq.qr.height())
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
out = os.path.join(HERE, "preview_contact.png")
dq.grab().save(out)
print("contact size", dq.width(), dq.height(), "btn", _btn.width(), _btn.height(),
      "text_rows", (_lit[0], _lit[-1]), "has_qr", dq.has_qr, "qr", dq.qr.width(), dq.qr.height(),
      "->", os.path.basename(out))
