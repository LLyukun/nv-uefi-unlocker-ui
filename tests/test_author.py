# -*- coding: utf-8 -*-
"""作者信息（LLyukun）在界面/报告/打赏弹窗中的展示测试。

运行：QT_QPA_PLATFORM=offscreen build/venv/Scripts/python.exe tests/test_author.py
"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C://Windows//Fonts")
os.environ.setdefault("NVTOOL_NO_UPDATE_CHECK", "1")
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
APP = os.path.join(ROOT, "app", "NvUnlockTool.py")
sys.path.insert(0, os.path.join(ROOT, "app"))

with open(APP, "r", encoding="utf-8") as f:
    SRC = f.read()

# 1. 常量与各处引用（静态）
assert 'APP_AUTHOR = "LLyukun"' in SRC, "缺少 APP_AUTHOR 常量"
assert 'AUTHOR_GITHUB_URL = f"https://github.com/{APP_AUTHOR}"' in SRC, "缺少 GitHub 主页常量"
assert 'AUTHOR_GITEE_URL = f"https://gitee.com/{APP_AUTHOR}"' in SRC, "缺少 Gitee 主页常量"
assert 'AUTHOR_DOUYIN_ID = "LLyukun"' in SRC, "缺少抖音号常量"
assert 'setWindowTitle(f"{APP_NAME} v{APP_VER} · 作者 {APP_AUTHOR}")' in SRC, "窗口标题未带作者"
assert 'f"作者 {APP_AUTHOR}", objectName="author"' in SRC, "顶部作者徽章缺失"
assert 'v{APP_VER} · 作者 {APP_AUTHOR} — 诊断报告' in SRC, "诊断报告抬头未带作者"
assert 'f"作者：{APP_AUTHOR}", objectName="dauthor"' in SRC, "打赏弹窗作者行缺失"
assert 'objectName="authorcard"' in SRC and 'objectName="douyinQR"' in SRC, "缺少右侧关注作者卡片/抖音二维码"
assert 'QPushButton("GitHub 主页")' in SRC and 'QPushButton("Gitee 主页")' in SRC, "缺少作者主页按钮"
assert 'QPushButton("联系作者")' in SRC and 'class ContactDialog' in SRC, "缺少联系作者按钮/弹窗"
assert 'def load_wechat_qr' in SRC, "缺少微信二维码加载函数"
assert 'def open_contact' in SRC, "缺少 open_contact"
assert 'frow.addWidget(self.btn_update' not in SRC, "检查更新按钮不应再留在页脚"
assert 'def load_douyin_qr' in SRC, "缺少抖音二维码加载函数"
# 打包配置必须带上抖音二维码素材（否则打包后侧栏显示“抖音二维码缺失”）
spec = os.path.join(ROOT, "build", "pyi_spec", "NvUnlockTool.spec")
if os.path.isfile(spec):
    with open(spec, "r", encoding="utf-8") as f:
        assert "douyin_qr.png" in f.read(), "spec 未打包 douyin_qr.png"
if os.path.isfile(spec):
    with open(spec, "r", encoding="utf-8") as f:
        assert "wechat_qr.png" in f.read(), "spec 未打包 wechat_qr.png"
wx = os.path.join(ROOT, "app", "assets", "wechat_qr.png")
if os.path.isfile(wx):
    from PIL import Image
    _im = Image.open(wx)
    assert _im.size == (642, 642) and _im.mode == "RGBA", (_im.size, _im.mode)
for rel in ("app/assets/douyin_qr.png", "douyin_qr.png"):
    if rel.startswith("app/"):
        p = os.path.join(ROOT, rel)
        if os.path.isfile(p):
            from PIL import Image
            im = Image.open(p)
            assert im.size == (552, 552) and im.mode == "RGBA", (im.size, im.mode)
print("[1] 静态断言 OK")

import NvUnlockTool as M  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QFrame  # noqa: E402

assert M.APP_AUTHOR == "LLyukun", M.APP_AUTHOR
assert M.AUTHOR_GITHUB_URL == "https://github.com/LLyukun", M.AUTHOR_GITHUB_URL
assert M.AUTHOR_GITEE_URL == "https://gitee.com/LLyukun", M.AUTHOR_GITEE_URL
assert M.AUTHOR_DOUYIN_ID == "LLyukun", M.AUTHOR_DOUYIN_ID

app = QApplication(sys.argv)
app.setStyleSheet(M.STYLE)

# 2. 主窗口：标题栏 / 顶部徽章 / 报告抬头
M.MainWindow.do_check = lambda self: None
M.MainWindow.refresh_boot_mode = lambda self: None
M.MainWindow._startup_tasks = lambda self: None
M.detect_deployment = lambda *a, **k: {"mode": "none"}
M.deploy_diagnostics = lambda *a, **k: {}
M.firmware_probe = lambda *a, **k: {"ok": True, "kind": "uefi", "pe_type": 2, "bcd_rc": 0, "bcd_error": ""}

w = M.MainWindow()
w.show()
for _ in range(4):
    app.processEvents()

assert "LLyukun" in w.windowTitle() and "作者" in w.windowTitle(), w.windowTitle()
la = w.findChild(QLabel, "author")
assert la is not None, "找不到顶部作者徽章"
assert la.text() == "作者 LLyukun", la.text()
assert la.isVisible() and la.width() > 0 and la.height() > 0, (la.isVisible(), la.width(), la.height())
assert "LLyukun" in la.toolTip() and "Gitee" in la.toolTip(), la.toolTip()
# 徽章必须与标题同一行（不增加窗口高度）
t = w.findChild(QLabel, "title")
assert t is not None and abs(la.mapTo(w, la.rect().bottomLeft()).y()
                             - t.mapTo(w, t.rect().bottomLeft()).y()) <= 12, "作者徽章不在标题行"
assert la.mapTo(w, la.rect().topLeft()).x() > t.mapTo(w, t.rect().topLeft()).x() + t.width() - 1, "徽章应在标题右侧"

rep = w.build_report(include_raw=False)
assert "作者 LLyukun" in rep and "诊断报告" in rep, "报告抬头缺作者"

# 2b. 右侧常驻「关注作者」卡片：抖音二维码直接展示（不用点按钮），主页按钮可打开浏览器
card = w.findChild(QFrame, "authorcard")
assert card is not None and card.isVisible(), "找不到右侧关注作者卡片"
qr = w.findChild(QLabel, "douyinQR")
assert qr is not None and qr.isVisible(), "抖音二维码未直接显示"
assert qr.pixmap() is not None and not qr.pixmap().isNull(), "抖音二维码图片未加载"
assert qr.width() >= 160 and qr.height() >= 160, (qr.width(), qr.height())
assert w.has_douyin_qr is True, "has_douyin_qr 应为 True"
dyids = [x.text() for x in card.findChildren(QLabel) if x.text().startswith("抖音号")]
assert dyids == ["抖音号：LLyukun"], dyids
assert card.width() <= 230, ("侧栏过宽", card.width())
# 卡片必须直接可见（不依赖任何点击/弹窗）
assert card.geometry().width() > 0 and card.height() > 0
# 主内容列与侧栏左右并排（同一水平带，不增加窗口高度）
assert card.mapTo(w, card.rect().topLeft()).x() > w.log.mapTo(w, w.log.rect().topLeft()).x(), "侧栏应在右侧"

import webbrowser  # noqa: E402
_calls = []
_orig_open = webbrowser.open
webbrowser.open = lambda url, *a, **k: (_calls.append(url), True)[1]
try:
    btns = {b.text(): b for b in card.findChildren(QPushButton)}
    assert "GitHub 主页" in btns and "Gitee 主页" in btns, list(btns)
    assert btns["GitHub 主页"].isVisible() and btns["Gitee 主页"].isVisible()
    assert btns["GitHub 主页"].height() >= btns["GitHub 主页"].fontMetrics().height() + 6, "按钮太矮"
    btns["GitHub 主页"].click()
    btns["Gitee 主页"].click()
    assert _calls == ["https://github.com/LLyukun", "https://gitee.com/LLyukun"], _calls
    assert btns["GitHub 主页"].toolTip() == "https://github.com/LLyukun"
    assert btns["Gitee 主页"].toolTip() == "https://gitee.com/LLyukun"
finally:
    webbrowser.open = _orig_open

# 2c. 打赏作者 / 联系作者 / 检查更新 都在右侧卡片内（页脚不再放按钮）
assert 'frow.addWidget(self.btn_update' not in SRC, "检查更新不应再留在页脚"
don = w.findChild(QPushButton, "donate")
assert don is not None and don.isVisible(), "找不到打赏按钮"
assert don is w.btn_donate, "打赏按钮实例不一致"
assert don.parent() is card, "打赏按钮应在右侧关注作者卡片内"
assert don.width() >= 160 and don.height() >= 34, ("打赏按钮过小", don.width(), don.height())
assert "♥" in don.text() and "打赏作者" in don.text(), don.text()
assert don.mapTo(w, don.rect().topLeft()).x() > w.log.mapTo(w, w.log.rect().topLeft()).x(), "打赏按钮应在右侧侧栏"
assert don.mapTo(w, don.rect().topLeft()).y() < card.mapTo(w, card.rect().topLeft()).y() + card.height()
assert "联系作者" in btns and btns["联系作者"] is w.btn_contact, "侧栏缺少联系作者按钮"
assert btns["联系作者"].isVisible() and btns["联系作者"].parent() is card
assert btns["联系作者"].width() >= 160 and btns["联系作者"].height() >= 28, (
    btns["联系作者"].width(), btns["联系作者"].height())
assert "检查更新" in btns and btns["检查更新"] is w.btn_update, "侧栏缺少检查更新按钮"
assert btns["检查更新"].isVisible() and btns["检查更新"].parent() is card, "检查更新应在右侧卡片内"
assert btns["检查更新"].width() >= 160 and btns["检查更新"].height() >= 28, (
    btns["检查更新"].width(), btns["检查更新"].height())
assert "v" + M.APP_VER in btns["检查更新"].toolTip(), btns["检查更新"].toolTip()
# 点击仍能打开对应弹窗（用桩替换，避免阻塞）
_dialogs = []
_orig_open_donate = w.open_donate
_orig_open_update = w.open_update
_orig_open_contact = w.open_contact
w.open_donate = lambda: _dialogs.append("donate")
w.open_update = lambda: _dialogs.append("update")
w.open_contact = lambda: _dialogs.append("contact")
try:
    don.click()
    btns["联系作者"].click()
    btns["检查更新"].click()
    assert _dialogs == ["donate", "contact", "update"], _dialogs
finally:
    w.open_donate = _orig_open_donate
    w.open_update = _orig_open_update
    w.open_contact = _orig_open_contact
w.close()
print("[2] 主窗口 OK: title=%r  badge=%r  %dx%d  card=%dx%d  qr=%dx%d  links=%s  donate=%dx%d  contact=%dx%d  update=%dx%d" % (
    w.windowTitle(), la.text(), la.width(), la.height(), card.width(), card.height(),
    qr.width(), qr.height(), _calls, don.width(), don.height(),
    btns["联系作者"].width(), btns["联系作者"].height(),
    btns["检查更新"].width(), btns["检查更新"].height()))

# 3. 打赏弹窗：作者行
dq = M.DonateDialog()
dq.show()
for _ in range(4):
    app.processEvents()
da = dq.findChild(QLabel, "dauthor")
assert da is not None, "打赏弹窗缺作者行"
assert da.text() == "作者：LLyukun", da.text()
assert da.isVisible() and da.width() > 0, da.isVisible()
subs = [x.text() for x in dq.findChildren(QLabel, "dsub")]
assert any("请作者喝杯咖啡" in s for s in subs) and all("LLyukun" not in s for s in subs), subs
btn = dq.findChild(QPushButton)
assert btn is not None and btn.text() == "关闭"
fm = btn.fontMetrics()
assert btn.height() >= fm.height() + 8, ("关闭按钮太矮", btn.height(), fm.height())
dq.close()
print("[3] 打赏弹窗 OK: %r  size=%dx%d" % (da.text(), dq.width(), dq.height()))

# 4. 联系作者弹窗：标题、微信二维码加载、关闭按钮
cd = M.ContactDialog()
cd.show()
for _ in range(4):
    app.processEvents()
assert cd.windowTitle() == "联系作者", cd.windowTitle()
ct = cd.findChild(QLabel, "dtitle")
assert ct is not None and ct.text() == "联系作者", ct.text() if ct else None
cau = cd.findChild(QLabel, "dauthor")
assert cau is not None and cau.text() == "作者：LLyukun", cau.text() if cau else None
assert cd.has_qr is True, "assets/wechat_qr.png 未加载"
assert cd.qr.width() == cd.qr.height() == 642, (cd.qr.width(), cd.qr.height())
cqr = [x for x in cd.findChildren(QLabel) if x.pixmap() is not None and not x.pixmap().isNull()]
assert cqr, "联系作者弹窗未显示微信二维码"
cbtn = cd.findChild(QPushButton)
assert cbtn is not None and cbtn.text() == "关闭", cbtn.text() if cbtn else None
assert cbtn.height() >= cbtn.fontMetrics().height() + 8, ("关闭按钮太矮", cbtn.height())
cd.close()
print("[4] 联系作者弹窗 OK: %r  has_qr=%s  size=%dx%d" % (ct.text(), cd.has_qr, cd.width(), cd.height()))

print("ALL AUTHOR TESTS PASSED")
