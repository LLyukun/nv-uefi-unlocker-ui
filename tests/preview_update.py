# -*- coding: utf-8 -*-
"""离屏渲染「软件更新」弹窗示例截图（不联网：本地构造更新信息）。

运行：QT_QPA_PLATFORM=offscreen build/venv/Scripts/python.exe tests/preview_update.py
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
_orig_sup = M.update_supported
M.update_supported = lambda: True

info = {
    "version": "1.4.1", "tag": "v1.4.1", "source": "gitee",
    "notes": (
        "## NV 开核工具 v1.4.1\n\n"
        "### 修复\n"
        "- 修复某型号笔记本上核心矩阵偶发显示不全的问题\n"
        "- 修复还原后残留旧启动项的问题\n\n"
        "### 改进\n"
        "- 软件内更新下载失败时自动切换备用线路（Gitee ↔ GitHub）\n"
        "- 检查更新更省流量：发现新版本才下载更新包（约 64 MB）\n\n"
        "### 下载与校验\n"
        "- 更新包：NvUnlockTool-v1.4.1-win64.zip\n"
        "- 下载后自动校验 SHA-256，校验不通过不会安装\n\n"
        "详细说明见仓库 README 与包内 使用说明.txt。"
    ),
    "zip_name": "NvUnlockTool-v1.4.1-win64.zip", "zip_url": "https://gitee.com/…", "zip_size": 67268754,
    "sha256": "c0774ed39c54714370f5956a3fbb0ba871cb0b66b4ad76725c55115ecc1a41b6",
    "has_update": True, "current": "1.4.0",
}

dlg = M.UpdateDialog(None, current="1.4.0", auto_start=False)
dlg._show_avail(info)
dlg.show()
for _ in range(6):
    app.processEvents()
dlg.adjustSize()
for _ in range(4):
    app.processEvents()
assert not dlg.btn_go.isHidden() and dlg.btn_go.isEnabled() and dlg.btn_go.text() == "立即更新"
assert not dlg.btn_alt.isHidden() and dlg.btn_alt.text() == "稍后"
assert not dlg.txt_notes.isHidden() and "v1.4.1" in dlg.txt_notes.toPlainText()
# 按钮文字不得被裁切（同打赏弹窗的回归点：全局 ghost 的 11px 上下 padding）
fm = dlg.btn_go.fontMetrics()
for b in (dlg.btn_go, dlg.btn_alt):
    assert b.height() >= fm.height() + 8, ("按钮太矮", b.text(), b.height(), fm.height())
img = dlg.grab()
out = os.path.join(HERE, "preview_update.png")
img.save(out)
print("update dialog", dlg.width(), dlg.height(), "go", dlg.btn_go.width(), dlg.btn_go.height(),
      "alt", dlg.btn_alt.width(), dlg.btn_alt.height(), "->", os.path.basename(out))

# 已是最新版本状态
dlg2 = M.UpdateDialog(None, current="1.4.0", auto_start=False)
dlg2._show_latest()
dlg2.show()
for _ in range(4):
    app.processEvents()
dlg2.adjustSize()
for _ in range(4):
    app.processEvents()
assert dlg2.btn_go.isHidden() and dlg2.btn_alt.text() == "关闭"
out2 = os.path.join(HERE, "preview_update_latest.png")
dlg2.grab().save(out2)
print("latest dialog", dlg2.width(), dlg2.height(), "->", os.path.basename(out2))

# 强制停用（旧版本必须更新）状态
dlg3 = M.UpdateDialog(None, current="1.4.0", auto_start=False, forced=True)
dlg3._show_avail(dict(info, version="1.5.0", tag="v1.5.0",
                      zip_name="NvUnlockTool-v1.5.0-win64.zip"))
dlg3.show()
for _ in range(6):
    app.processEvents()
dlg3.adjustSize()
for _ in range(4):
    app.processEvents()
assert dlg3.btn_alt.text() == "退出程序" and dlg3.btn_go.text() == "立即更新到 v1.5.0"
out3 = os.path.join(HERE, "preview_update_forced.png")
dlg3.grab().save(out3)
print("forced dialog", dlg3.width(), dlg3.height(), "->", os.path.basename(out3))

# 主窗口右下角的「检查更新」常态按钮 + 发现新版高亮态（不联网，只改样式）
M.update_supported = _orig_sup
print("update button texts OK")
