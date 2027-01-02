# -*- coding: utf-8 -*-
"""v1.4.0 软件内更新测试：版本比较、Release 解析、双平台回退、下载/SHA-256/解压、
应用脚本、结果回读、界面状态机。

运行：python tests/test_update.py
"""
import hashlib
import http.server
import importlib
import os
import shutil
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "app"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import NvUnlockTool as M  # noqa: E402

SHA = "c0774ed39c54714370f5956a3fbb0ba871cb0b66b4ad76725c55115ecc1a41b6"


def has(text, *needles, msg=""):
    for n in needles:
        if n not in text:
            raise AssertionError(f"[{msg}] missing {n!r} in: {text[:600]!r}")


# ------------------------------------------------------------ 1. 版本比较
assert M.version_tuple("v1.4.0") == (1, 4, 0)
assert M.version_tuple("1.3.10") == (1, 3, 10)
assert M.version_tuple(" v2.0") == (2, 0)
assert M.version_tuple("") == () and M.version_tuple("abc") == ()
assert M.is_newer_version("1.4.0", "1.3.10") is True, "1.4.0 应大于 1.3.10（按数字而非字符串）"
assert M.is_newer_version("1.3.10", "1.3.9") is True
assert M.is_newer_version("1.3.9", "1.3.10") is False
assert M.is_newer_version("1.4.0", "1.4.0") is False
assert M.is_newer_version("1.4", "1.4.0") is False
assert M.is_newer_version("1.4.1", "1.4") is True
assert M.is_newer_version("", "1.4.0") is False
print("1. version compare OK")

# ---------------------------------------------------- 2. SHA-256 提取
assert M.extract_update_sha256(f"- SHA-256：`{SHA}`\n") == SHA
assert M.extract_update_sha256(f"SHA-256: {SHA}") == SHA
assert M.extract_update_sha256(f"SHA256：{SHA.upper()}") == SHA
assert M.extract_update_sha256("SHA-256：`" + "a" * 64 + "`\n") == "a" * 64
assert M.extract_update_sha256("没有校验值") == ""
assert M.extract_update_sha256("") == ""
print("2. sha256 extract OK")

# Markdown → 弹窗纯文本
_md = M.md_to_plain("## 标题\n### 修复\n- 修复 **核心** 问题\n- 见 [`说明`](https://x.y)\n> 引用")
has(_md, "标题", "- 修复 核心 问题", "见 说明（https://x.y）", "引用", msg="md_to_plain")
assert "##" not in _md and "**" not in _md and "`" not in _md and "###" not in _md, _md
assert M.md_to_plain("") == "" and M.md_to_plain(None) == ""
print("2b. md_to_plain OK")

# ---------------------------------------------------- 3. Release 解析
GITEE_JSON = {
    "tag_name": "v1.4.1", "name": "v1.4.1 — 测试",
    "body": f"## 更新\n- SHA-256：`{SHA}`\n",
    "assets": [
        {"name": "NvUnlockTool-v1.4.1-win64.zip", "size": None, "file_size": 67268754,
         "browser_download_url": "https://gitee.com/LLyukun/nv-uefi-unlocker-ui/releases/download/v1.4.1/NvUnlockTool-v1.4.1-win64.zip"},
        {"name": "v1.4.1.zip", "browser_download_url": "https://gitee.com/x/archive/v1.4.1.zip"},
    ],
}
g = M.parse_update_release(GITEE_JSON, "gitee")
assert g["version"] == "1.4.1" and g["tag"] == "v1.4.1" and g["source"] == "gitee"
assert g["sha256"] == SHA
assert g["zip_name"] == "NvUnlockTool-v1.4.1-win64.zip"
assert g["zip_url"].endswith("/v1.4.1/NvUnlockTool-v1.4.1-win64.zip")
assert g["zip_size"] == 67268754
assert "SHA-256" in g["notes"]

# GitHub：说明里没写 SHA-256，但 asset 带 digest → 仍可取到
GH_JSON = {
    "tag_name": "v1.4.1",
    "body": "no hash here",
    "assets": [{"name": "NvUnlockTool-v1.4.1-win64.zip", "size": 67268754,
                "digest": "sha256:" + SHA,
                "browser_download_url": "https://github.com/LLyukun/nv-uefi-unlocker-ui/releases/download/v1.4.1/NvUnlockTool-v1.4.1-win64.zip"}],
}
h = M.parse_update_release(GH_JSON, "github")
assert h["sha256"] == SHA and h["source"] == "github" and h["zip_size"] == 67268754
# GitHub：既无 digest 也无正文 SHA-256 → sha256 为空（prepare_update 会拒绝并提示手动下载）
_nodigest_assets = [dict(a) for a in GH_JSON["assets"]]
_nodigest_assets[0].pop("digest")
h2 = M.parse_update_release({"tag_name": "v1.4.1", "body": "", "assets": _nodigest_assets}, "github")
assert h2["sha256"] == "", h2
# 资产缺失时按约定拼出默认附件名与下载地址
h3 = M.parse_update_release({"tag_name": "v1.4.2", "body": ""}, "gitee")
assert h3["zip_name"] == "NvUnlockTool-v1.4.2-win64.zip"
assert h3["zip_url"] == "https://gitee.com/LLyukun/nv-uefi-unlocker-ui/releases/download/v1.4.2/NvUnlockTool-v1.4.2-win64.zip"
assert M.parse_update_release(None, "gitee") is None
assert M.parse_update_release({"tag_name": "nightly"}, "gitee") is None
print("3. parse release OK")

# ---------------------------------------------------- 4. 下载源顺序
u = M.update_download_urls(g)
assert [l for l, _ in u][0].startswith("Gitee") and [l for l, _ in u][1] == "GitHub", u
assert u[0][1].startswith("https://gitee.com/") and u[1][1].startswith("https://github.com/")
assert "v1.4.1/NvUnlockTool-v1.4.1-win64.zip" in u[1][1]
u2 = M.update_download_urls(h)
assert [l for l, _ in u2][0] == "GitHub", u2
print("4. download urls OK")

# ------------------------------------------- 5. 最新版本查询（桩 _http_get_json）
_orig_get = M._http_get_json
calls = []


def _fake_get_factory(gitee_resp=None, github_resp=None):
    def _f(url, timeout=8.0, headers=None):
        calls.append(url)
        if "gitee.com" in url:
            if isinstance(gitee_resp, Exception):
                raise gitee_resp
            return gitee_resp
        if isinstance(github_resp, Exception):
            raise github_resp
        return github_resp
    return _f


try:
    # 5a Gitee 有新版本 → 直接用 Gitee，不再查 GitHub
    calls.clear()
    M._http_get_json = _fake_get_factory(gitee_resp=GITEE_JSON, github_resp=GH_JSON)
    r = M.check_latest_release("1.3.10", timeout=5)
    assert r["ok"] and r["has_update"] and r["latest"]["version"] == "1.4.1" and r["latest"]["source"] == "gitee", r
    assert len(calls) == 1 and "gitee.com" in calls[0], calls

    # 5b 同版本 / 更旧版本 → has_update=False（不降级）
    M._http_get_json = _fake_get_factory(gitee_resp={"tag_name": "v1.3.10", "body": "", "assets": []})
    r = M.check_latest_release("1.3.10", timeout=5)
    assert r["ok"] and r["has_update"] is False, r
    r = M.check_latest_release("1.4.0", timeout=5)
    assert r["ok"] and r["has_update"] is False, r

    # 5c Gitee 不可用 → 回退 GitHub
    calls.clear()
    M._http_get_json = _fake_get_factory(gitee_resp=TimeoutError("timed out"), github_resp=GH_JSON)
    r = M.check_latest_release("1.3.10", timeout=5)
    assert r["ok"] and r["has_update"] and r["latest"]["source"] == "github", r
    has(r["latest"]["sha256"], SHA)
    assert len(calls) == 2, calls

    # 5d Gitee 返回垃圾 → 回退 GitHub
    M._http_get_json = _fake_get_factory(gitee_resp={"message": "blocked"}, github_resp=GH_JSON)
    r = M.check_latest_release("1.3.10", timeout=5)
    assert r["ok"] and r["latest"]["source"] == "github", r

    # 5d2 强制停用：最新 Release 说明带“最低支持版本 / 弃用版本”→ 旧版 deprecated=True
    _dep_body = f"最低支持版本：1.4.0\n- SHA-256：`{SHA}`\n"
    _dep_json = {"tag_name": "v1.5.0", "body": _dep_body,
                 "assets": [{"name": "NvUnlockTool-v1.5.0-win64.zip", "size": 1, "digest": "sha256:" + SHA}]}
    M._http_get_json = _fake_get_factory(gitee_resp=_dep_json)
    r = M.check_latest_release("1.3.10", timeout=5)
    assert r["ok"] and r["has_update"] and r["deprecated"] is True and r["latest"]["deprecated"] is True, r
    r = M.check_latest_release("1.5.0", timeout=5)
    assert r["ok"] and r["has_update"] is False and r["deprecated"] is False, r
    r = M.check_latest_release("1.4.0", timeout=5)
    assert r["ok"] and r["has_update"] and r["deprecated"] is False, "1.4.0 是最低支持版本，不应停用"
    r = M.check_latest_release("1.4.9", timeout=5)
    assert r["ok"] and r["deprecated"] is False, "1.4.9 不低于 1.4.0 不应停用"
    # 点名停用具体版本
    _ban_json = {"tag_name": "v1.5.0", "body": f"弃用版本：1.4.0, 1.4.1\nSHA-256：{SHA}\n", "assets": []}
    M._http_get_json = _fake_get_factory(gitee_resp=_ban_json)
    assert M.check_latest_release("1.4.1", timeout=5)["deprecated"] is True
    assert M.check_latest_release("1.4.0", timeout=5)["deprecated"] is True
    assert M.check_latest_release("1.4.2", timeout=5)["deprecated"] is False
    assert M.check_latest_release("1.3.10", timeout=5)["deprecated"] is False
    # 最低支持版本写得比最新版本还高 → 按最新版本封顶，不会把最新版自己锁死
    _hi_json = {"tag_name": "v1.5.0", "body": "最低支持版本：9.9.9\n", "assets": []}
    M._http_get_json = _fake_get_factory(gitee_resp=_hi_json)
    assert M.check_latest_release("1.5.0", timeout=5)["deprecated"] is False
    assert M.check_latest_release("1.4.0", timeout=5)["deprecated"] is True

    # 5e 两个源都失败 → ok=False，错误里带两个平台名
    import urllib.error
    M._http_get_json = _fake_get_factory(
        gitee_resp=urllib.error.URLError(OSError("getaddrinfo failed")),
        github_resp=urllib.error.URLError(TimeoutError("timed out")))
    r = M.check_latest_release("1.3.10", timeout=5)
    assert r["ok"] is False and r["has_update"] is False and r["latest"] is None and r["deprecated"] is False
    has(r["error"], "无法连接更新服务器", "Gitee", "GitHub", "连接超时", msg="both fail")
finally:
    M._http_get_json = _orig_get
print("5. check_latest_release OK")

# ------------------------------------------- 5b. 强制停用规则解析
assert M.extract_min_supported("最低支持版本：1.5.0\n") == "1.5.0"
assert M.extract_min_supported("最低支持版本: `v1.4.2`") == "1.4.2"
assert M.extract_min_supported("MIN_VERSION: v2.0") == "2.0"
assert M.extract_min_supported("min_supported：1.4.0") == "1.4.0"
assert M.extract_min_supported("最低版本 1.4.0") == ""
assert M.extract_min_supported("没有规则") == ""
assert M.extract_min_supported("") == ""
assert M.extract_banned_versions("弃用版本：1.4.0, 1.4.1\nSHA-256：abc") == ["1.4.0", "1.4.1"]
assert M.extract_banned_versions("停用版本: v1.3.10 v1.3.9") == ["1.3.10", "1.3.9"]
assert M.extract_banned_versions("DEPRECATED: 1.4.0") == ["1.4.0"]
assert M.extract_banned_versions("弃用版本：无") == []
assert M.extract_banned_versions("") == []
_info_min = {"version": "1.5.0", "min_supported": "1.4.0", "banned": []}
assert M.is_deprecated_version("1.4.0", _info_min) is False, "最低支持版本本身不应被停用"
assert M.is_deprecated_version("1.3.10", _info_min) is True
assert M.is_deprecated_version("1.4.1", _info_min) is False
assert M.is_deprecated_version("1.5.0", _info_min) is False
assert M.is_deprecated_version("1.4.0", {"version": "1.5.0", "min_supported": "1.4.0", "banned": ["1.4.0"]}) is True
assert M.is_deprecated_version("1.4", {"version": "1.5.0", "min_supported": "", "banned": ["1.4.0"]}) is True
assert M.is_deprecated_version("1.4.0", {"version": "1.3.10", "min_supported": "1.4.0", "banned": ["1.4.0"]}) is False
assert M.is_deprecated_version("1.4.0", {"version": "1.5.0", "min_supported": "", "banned": []}) is False
# parse_update_release 也会带上规则字段
_pd = M.parse_update_release({"tag_name": "v1.5.0", "body": "最低支持版本：1.4.0\n弃用版本：1.4.1\n", "assets": []}, "gitee")
assert _pd["min_supported"] == "1.4.0" and _pd["banned"] == ["1.4.1"], _pd
print("5b. deprecation rules OK")

# ------------------------------------------- 6. 本地 HTTP 服务器：下载 / 校验 / 解压
_SRV_ROOT = tempfile.mkdtemp(prefix="nvu_upd_srv_")
_SRV_FILES = {}


class _H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        data = _SRV_FILES.get(self.path)
        if data is None:
            self.send_response(404)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


_srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _H)
_port = _srv.server_address[1]
threading.Thread(target=_srv.serve_forever, daemon=True).start()
_BASE = f"http://127.0.0.1:{_port}"


def _make_release_zip(extra_bad=None, with_exe=True, top="NvUnlockTool"):
    p = os.path.join(_SRV_ROOT, f"rel_{time.time_ns()}.zip")
    with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED) as z:
        if with_exe:
            z.writestr(f"{top}/NvUnlockTool.exe", b"NEW-EXE-" + os.urandom(8))
        z.writestr(f"{top}/使用说明.txt", "新版说明 v9.9.9")
        z.writestr(f"{top}/nv-uefi-unlocker/make-usbroot.ps1", "# ps")
        z.writestr(f"{top}/nv-uefi-unlocker/inputs/a.bin", b"\x00\x01\x02")
        if extra_bad:
            z.writestr(extra_bad, "evil")
    return p


try:
    good_zip = _make_release_zip()
    good_bytes = open(good_zip, "rb").read()
    good_sha = hashlib.sha256(good_bytes).hexdigest()
    _SRV_FILES["/good.zip"] = good_bytes
    _SRV_FILES["/bad.zip"] = b"not a zip / html error page"

    # 6a 正常下载 → 进度回调 → SHA-256 通过 → 解压出 NvUnlockTool/NvUnlockTool.exe → zip 已删
    root = tempfile.mkdtemp(prefix="nvu_upd_root_")
    prog = []
    res = M.prepare_update(
        {"version": "9.9.9", "source": "test", "zip_name": "NvUnlockTool-v9.9.9-win64.zip",
         "zip_url": _BASE + "/good.zip", "zip_size": len(good_bytes), "sha256": good_sha},
        root=root, progress=lambda d, t, l: prog.append((d, t, l)))
    assert res["ok"] and res["version"] == "9.9.9"
    stage = Path(res["stage"])
    assert (stage / "NvUnlockTool.exe").read_bytes().startswith(b"NEW-EXE-")
    assert (stage / "nv-uefi-unlocker" / "inputs" / "a.bin").read_bytes() == b"\x00\x01\x02"
    assert (stage / "使用说明.txt").read_text(encoding="utf-8") == "新版说明 v9.9.9"
    assert stage.parent.name.startswith("NvUnlockTool_update_9.9.9")
    assert not (stage.parent / "NvUnlockTool-v9.9.9-win64.zip").exists(), "解压后应删掉 zip 省空间"
    assert prog and prog[-1][0] == len(good_bytes) and prog[-1][1] == len(good_bytes), prog
    assert prog[-1][2] == "Gitee（码云）" or prog[-1][2], prog

    # 6b 主源 SHA 不符 → 自动换备用源并成功
    root2 = tempfile.mkdtemp(prefix="nvu_upd_root_")
    _orig_urls = M.update_download_urls
    M.update_download_urls = lambda info: [("主源", _BASE + "/bad.zip"), ("备用源", _BASE + "/good.zip")]
    try:
        res2 = M.prepare_update(
            {"version": "9.9.9", "source": "test", "zip_name": "NvUnlockTool-v9.9.9-win64.zip",
             "zip_url": _BASE + "/bad.zip", "sha256": good_sha}, root=root2)
    finally:
        M.update_download_urls = _orig_urls
    assert res2["ok"] and (Path(res2["stage"]) / "NvUnlockTool.exe").is_file()
    # 6c 全部源都校验失败 → 报错包含 “SHA-256 校验失败” 与两个源名
    root3 = tempfile.mkdtemp(prefix="nvu_upd_root_")
    M.update_download_urls = lambda info: [("主源", _BASE + "/bad.zip"), ("备用源", _BASE + "/nope.zip")]
    try:
        try:
            M.prepare_update({"version": "9.9.9", "source": "test", "zip_name": "x.zip",
                              "zip_url": _BASE + "/bad.zip", "sha256": good_sha}, root=root3)
            raise AssertionError("should fail")
        except RuntimeError as e:
            has(str(e), "下载更新包失败", "主源", "备用源", "SHA-256 校验失败", "HTTP 404", msg="all bad")
    finally:
        M.update_download_urls = _orig_urls

    # 6d 发布信息缺 SHA-256 → 拒绝自动更新并提示手动下载
    try:
        M.prepare_update({"version": "9.9.9", "source": "test", "zip_url": _BASE + "/good.zip", "sha256": ""},
                         root=tempfile.mkdtemp(prefix="nvu_upd_root_"))
        raise AssertionError("should fail")
    except ValueError as e:
        has(str(e), "缺少 SHA-256", "手动下载", msg="no sha")

    # 6e 取消事件在下载前置位 → UpdateCancelled
    ev = threading.Event()
    ev.set()
    try:
        M.prepare_update({"version": "9.9.9", "source": "test", "zip_url": _BASE + "/good.zip",
                          "sha256": good_sha}, root=tempfile.mkdtemp(prefix="nvu_upd_root_"), cancel=ev)
        raise AssertionError("should cancel")
    except M.UpdateCancelled:
        pass

    # 6f 下载大小与发布声明不符 → 视为失败（避免拿截断包）
    try:
        M.prepare_update({"version": "9.9.9", "source": "test", "zip_name": "x.zip",
                          "zip_url": _BASE + "/good.zip", "zip_size": len(good_bytes) + 10,
                          "sha256": good_sha}, root=tempfile.mkdtemp(prefix="nvu_upd_root_"))
        raise AssertionError("should fail on size")
    except RuntimeError as e:
        has(str(e), "下载大小不符", msg="size mismatch")

    # 6g 解压安全校验：.. 路径 / 其他顶层目录 / 空包 / 缺 exe
    def _expect_extract_err(zp, needle):
        d = tempfile.mkdtemp(prefix="nvu_ex_")
        try:
            M.extract_update_zip(zp, d)
            raise AssertionError("should reject: " + needle)
        except ValueError as e:
            has(str(e), needle, msg="extract " + needle)
        finally:
            shutil.rmtree(d, ignore_errors=True)

    _expect_extract_err(_make_release_zip(extra_bad="NvUnlockTool/../../evil.txt"), "非法路径")
    _expect_extract_err(_make_release_zip(extra_bad="Other/evil.txt"), "结构异常")
    _expect_extract_err(_make_release_zip(with_exe=False), "缺少 NvUnlockTool.exe")
    _empty = os.path.join(_SRV_ROOT, "empty.zip")
    with zipfile.ZipFile(_empty, "w"):
        pass
    _expect_extract_err(_empty, "更新包为空")
finally:
    _srv.shutdown()
    _srv.server_close()
    shutil.rmtree(_SRV_ROOT, ignore_errors=True)
print("6. download / sha256 / extract OK")

# ------------------------------------------- 7. 应用脚本与命令
td = tempfile.mkdtemp(prefix="nvu_upd_ps_")
try:
    wd = Path(td) / "NvUnlockTool_update_9.9.9"
    wd.mkdir(parents=True)
    sp = M.write_update_apply_script(wd)
    raw = sp.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf"), "脚本需 UTF-8 BOM（PowerShell 5.1 才会按 UTF-8 读取）"
    txt = raw.decode("utf-8-sig")
    has(txt, "param(", "$WaitPid", "$Src", "$Dst", "$Exe", "WaitForExit", "robocopy", "/E",
        "Start-Process", "Set-Content", '"OK " + $Ver', '"FAIL "', "update", "catch")
    assert "Remove-Item -LiteralPath $Src" in txt, "应用完应清理临时解压目录"

    cmd = M.build_update_apply_command(sp, str(wd / "NvUnlockTool"), "9.9.9",
                                       app_dir_path=Path(td) / "app", exe_path=Path(td) / "app" / "NvUnlockTool.exe",
                                       log_path=Path(td) / "update.log", result_path=Path(td) / "res.txt",
                                       wait_pid=4321, ps_exe="powershell.exe")
    assert cmd[0] == "powershell.exe" and "-ExecutionPolicy" in cmd and "Bypass" in cmd
    assert cmd[cmd.index("-File") + 1] == str(sp)
    assert cmd[cmd.index("-WaitPid") + 1] == "4321"
    assert cmd[cmd.index("-Src") + 1] == str(wd / "NvUnlockTool")
    assert cmd[cmd.index("-Dst") + 1] == str(Path(td) / "app")
    assert cmd[cmd.index("-Exe") + 1] == str(Path(td) / "app" / "NvUnlockTool.exe")
    assert cmd[cmd.index("-Ver") + 1] == "9.9.9"
    assert cmd[cmd.index("-Result") + 1] == str(Path(td) / "res.txt")
    assert cmd[cmd.index("-Log") + 1] == str(Path(td) / "update.log")
    # 默认参数：真实等待当前进程、程序目录与 data_dir
    c2 = M.build_update_apply_command(sp, "S", "9.9.9", ps_exe="powershell.exe")
    assert c2[c2.index("-WaitPid") + 1] == str(os.getpid())
    assert c2[c2.index("-Dst") + 1] == str(M.app_dir())
    assert c2[c2.index("-Ver") + 1] == "9.9.9"

    # 真实跑一次脚本：等 0 号进程（跳过等待）→ robocopy 覆盖旧目录 → 写 OK 结果 → 启动指定 exe
    old = Path(td) / "app" / "NvUnlockTool"
    (old / "nv-uefi-unlocker").mkdir(parents=True)
    (old / "NvUnlockTool.exe").write_bytes(b"old-exe")
    (old / "使用说明.txt").write_text("旧说明", encoding="utf-8")
    (old / "nv-uefi-unlocker" / "old-only.txt").write_text("keep", encoding="utf-8")
    stage = wd / "NvUnlockTool"
    (stage / "nv-uefi-unlocker" / "inputs").mkdir(parents=True)
    (stage / "NvUnlockTool.exe").write_bytes(b"new-exe-content")
    (stage / "使用说明.txt").write_text("新说明 中文", encoding="utf-8")
    (stage / "nv-uefi-unlocker" / "inputs" / "a.bin").write_bytes(b"x")
    resf = Path(td) / "update_result.txt"
    logf = Path(td) / "update.log"
    dummy_exe = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "hostname.exe")
    if os.path.isfile(dummy_exe) and os.name == "nt":
        M.launch_update_apply(stage, "9.9.9", wd, app_dir_path=old, exe_path=dummy_exe,
                              log_path=logf, result_path=resf, wait_pid=0, ps_exe="powershell.exe")
        t0 = time.time()
        while time.time() - t0 < 25 and not resf.is_file():
            time.sleep(0.2)
        time.sleep(0.8)
        assert resf.is_file(), "更新脚本未写出结果文件"
        assert M.consume_update_result(resf) == "OK 9.9.9"
        assert not resf.exists(), "consume_update_result 读取后应删除结果文件"
        assert (old / "NvUnlockTool.exe").read_bytes() == b"new-exe-content"
        assert (old / "使用说明.txt").read_text(encoding="utf-8") == "新说明 中文"
        assert (old / "nv-uefi-unlocker" / "inputs" / "a.bin").is_file()
        assert (old / "nv-uefi-unlocker" / "old-only.txt").is_file(), "覆盖更新不应删除目标目录里原有的其它文件"
        assert not stage.exists(), "应用完成后应清理临时解压目录"
        ltxt = logf.read_text(encoding="utf-8-sig")
        has(ltxt, "apply update v9.9.9 start", "copy ok", "new version started", msg="apply log")
    else:
        print("   (跳过真实脚本执行：非 Windows 或缺少 hostname.exe)")
finally:
    shutil.rmtree(td, ignore_errors=True)
print("7. apply script / command OK")

# ------------------------------------------- 8. 结果回读 / 临时目录清理 / frozen 判定
td = tempfile.mkdtemp(prefix="nvu_upd_res_")
try:
    rf = Path(td) / "update_result.txt"
    assert M.consume_update_result(rf) == ""
    rf.write_text("OK 1.4.0", encoding="utf-8-sig")
    assert M.consume_update_result(rf) == "OK 1.4.0"
    assert not rf.exists()
    rf.write_text("FAIL copy failed", encoding="utf-8")
    t = M.consume_update_result(rf)
    assert t == "FAIL copy failed" and t.upper().startswith("FAIL") and not rf.exists()

    upd1 = Path(td) / "NvUnlockTool_update_1.0.0"
    upd2 = Path(td) / "NvUnlockTool_update_old"
    (upd1 / "NvUnlockTool").mkdir(parents=True)
    (upd1 / "NvUnlockTool" / "x.bin").write_bytes(b"1")
    (upd2 / "NvUnlockTool").mkdir(parents=True)
    other = Path(td) / "unrelated_dir"
    other.mkdir()
    n = M.cleanup_old_updates(td)
    assert n == 2 and not upd1.exists() and not upd2.exists() and other.exists(), (n, upd1.exists(), upd2.exists())
finally:
    shutil.rmtree(td, ignore_errors=True)

assert M.update_supported() is False, "源码运行时应判定为不支持覆盖更新"
_orig_frozen = getattr(sys, "frozen", None)
try:
    sys.frozen = True
    assert M.update_supported() is True
finally:
    if _orig_frozen is None:
        del sys.frozen
    else:
        sys.frozen = _orig_frozen
print("8. result / cleanup / frozen OK")

# ------------------------------------------- 9. 源码静态断言（界面接线与发布约定）
_SRC = open(os.path.join(ROOT, "app", "NvUnlockTool.py"), encoding="utf-8").read()
for needle in [
    'APP_VER = "1.4.0"',
    'UPDATE_REPO_OWNER = "LLyukun"',
    'releases/latest',
    'def check_latest_release', 'def parse_update_release', 'def extract_update_sha256',
    'def update_download_urls', 'def prepare_update', 'def download_update_file',
    'def extract_update_zip', 'def launch_update_apply', 'def consume_update_result',
    'def md_to_plain', 'def cleanup_old_updates', 'class UpdateDialog', 'class UpdateCheckWorker',
    'class UpdateDownloadWorker',
    'QPushButton("检查更新")',
    'setObjectName("update")', 'setObjectName("updateHot")',
    'def open_update', 'def auto_check_update', 'def _on_auto_update_checked',
    'def _startup_tasks', 'QTimer.singleShot(1200, self._startup_tasks)',
    'NVTOOL_NO_UPDATE_CHECK', 'QPushButton#updateHot', 'QPushButton#update ',
    'QPushButton#updateGo', '更新包已下载并通过 SHA-256 校验',
    '已通过软件内更新升级到', '上次软件内更新未完成',
    'f"↑ 发现新版 v{ver}"', '发现新版本',
]:
    assert needle in _SRC, "缺少：" + needle
assert "shutil.copytree(UNLOCKER_DIR, build)" not in _SRC
print("9. static source checks OK")

# ------------------------------------------- 10. 界面状态机（离屏）
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402
app = QApplication.instance() or QApplication(sys.argv)
app.setStyleSheet(M.STYLE)
_orig_sup = M.update_supported
M.update_supported = lambda: True
try:
    dlg = M.UpdateDialog(None, current="1.3.10", auto_start=False)
    assert dlg.state == "idle"
    info = {
        "version": "1.4.1", "tag": "v1.4.1", "source": "gitee",
        "notes": "## v1.4.1\n- 修复若干问题\n- 新增功能",
        "zip_name": "NvUnlockTool-v1.4.1-win64.zip", "zip_url": "https://x", "zip_size": 67268754,
        "sha256": SHA, "has_update": True, "current": "1.3.10",
    }
    dlg._show_avail(info)
    assert dlg.state == "avail"
    has(dlg.lbl_title.text(), "发现新版本 v1.4.1")
    has(dlg.lbl_ver.text(), "v1.3.10", "v1.4.1", "Gitee")
    assert not dlg.txt_notes.isHidden() and "修复若干问题" in dlg.txt_notes.toPlainText()
    assert not dlg.btn_go.isHidden() and dlg.btn_go.isEnabled() and dlg.btn_go.text() == "立即更新"
    assert not dlg.btn_alt.isHidden() and dlg.btn_alt.text() == "稍后"
    has(dlg.lbl_stat.text(), "NvUnlockTool-v1.4.1-win64.zip", "SHA-256")

    # 下载完成（成功）→ 进入 applying；此处不真正调用脚本（拦掉 _apply 只验证状态与文案）
    _applied = {}
    dlg._apply = lambda res: _applied.update(res=res)
    dlg.state = "downloading"
    dlg._on_dl_progress(12 * 1048576, 64 * 1048576, "Gitee（码云）")
    assert "12.0 / 64.0 MB" in dlg.lbl_stat.text() and "Gitee" in dlg.lbl_stat.text(), dlg.lbl_stat.text()
    dlg._on_dl_done({"ok": False, "cancelled": True})
    assert dlg.state == "avail" and "已取消下载" in dlg.lbl_stat.text(), (dlg.state, dlg.lbl_stat.text())
    assert dlg.btn_go.text() == "立即更新" and not dlg.btn_go.isHidden()
    dlg._on_dl_done({"ok": False, "error": "网络中断"})
    assert dlg.state == "avail" and "网络中断" in dlg.lbl_stat.text() and dlg.btn_go.text() == "重试"
    dlg.state = "downloading"
    dlg._on_dl_done({"ok": True, "version": "1.4.1", "stage": "S", "work": "W"})
    assert dlg.state == "applying" and dlg.btn_go.isHidden() and dlg.btn_alt.isHidden()
    has(dlg.lbl_title.text(), "正在安装 v1.4.1")
    has(dlg.lbl_ver.text(), "SHA-256")
    assert _applied.get("res", {}).get("version") == "1.4.1"

    # 最新版 / 出错 / 不支持覆盖更新（源码运行）
    dlg2 = M.UpdateDialog(None, current="1.4.0", auto_start=False)
    dlg2._show_latest()
    assert dlg2.state == "latest" and "已是最新版本" in dlg2.lbl_title.text()
    assert dlg2.btn_go.isHidden() and dlg2.btn_alt.text() == "关闭" and dlg2.txt_notes.isHidden()
    dlg3 = M.UpdateDialog(None, current="1.4.0", auto_start=False)
    dlg3._show_error("检查更新失败", "无法连接更新服务器（Gitee：连接超时）")
    assert dlg3.state == "error" and dlg3.btn_go.text() == "重试" and not dlg3.btn_go.isHidden()
    assert "连接超时" in dlg3.lbl_stat.text()
    M.update_supported = lambda: False
    dlg4 = M.UpdateDialog(None, current="1.3.10", auto_start=False)
    dlg4._show_avail(info)
    assert dlg4.btn_go.text() == "立即更新" and not dlg4.btn_go.isEnabled(), "源码运行应禁用立即更新"
    has(dlg4.lbl_stat.text(), "源码方式运行", "git pull")
    # 主窗口忙碌时点立即更新 → 不启动下载线程，给出提示
    M.update_supported = lambda: True

    class _FakePar(QWidget):
        busy = True
    _fp = _FakePar()
    dlg5 = M.UpdateDialog(_fp, current="1.3.10", auto_start=False)
    dlg5._show_avail(info)
    dlg5.start_download()
    assert dlg5._dl_worker is None and "正在进行中" in dlg5.lbl_stat.text(), dlg5.lbl_stat.text()
    assert dlg5.btn_alt.isHidden() is False and dlg5.state == "avail"
    # applying 状态不可取消/关闭
    dlg5.state = "applying"
    dlg5.reject()
    assert dlg5.state == "applying", "applying 时不应关闭对话框"

    # ---- 强制停用（forced）模式
    M.update_supported = lambda: True
    fdlg = M.UpdateDialog(None, current="1.4.0", auto_start=False, forced=True)
    assert fdlg.forced is True and "停用" in fdlg.windowTitle()
    finfo = dict(info, version="1.5.0", tag="v1.5.0", zip_name="NvUnlockTool-v1.5.0-win64.zip")
    fdlg._show_avail(finfo)
    assert fdlg.state == "avail"
    has(fdlg.lbl_title.text(), "停用", "v1.5.0")
    has(fdlg.lbl_ver.text(), "v1.4.0", "已", "停用", "v1.5.0")
    assert fdlg.btn_go.text() == "立即更新到 v1.5.0", fdlg.btn_go.text()
    assert fdlg.btn_alt.text() == "退出程序", fdlg.btn_alt.text()
    has(fdlg.lbl_note.text(), "停用", "退出程序", "手动下载")
    # 不能通过关闭（X / Esc）绕过：reject 被忽略，不触发 finished
    _cl0 = []
    fdlg.finished.connect(lambda r: _cl0.append(r))
    fdlg.reject()
    assert not _cl0 and fdlg._allow_close is False and fdlg.state == "avail", _cl0
    # 下载失败 → 仍是强制模式（按钮为 退出程序 / 重试）
    fdlg.state = "downloading"
    fdlg._on_dl_done({"ok": False, "error": "网络中断"})
    assert fdlg.btn_alt.text() == "退出程序" and fdlg.btn_go.text() == "重试", (fdlg.btn_alt.text(), fdlg.btn_go.text())
    has(fdlg.lbl_stat.text(), "网络中断", "停用")
    # 取消下载 → 显示“已停用必须更新”，主按钮仍为“立即更新到 vX”
    fdlg.state = "downloading"
    fdlg._on_dl_done({"ok": False, "cancelled": True})
    has(fdlg.lbl_stat.text(), "已取消", "停用")
    assert fdlg.btn_go.text() == "立即更新到 v1.5.0" and fdlg.btn_alt.text() == "退出程序"
    # 检查失败 → 提示已停用 + 可点「退出程序」/「重试」
    fdlg._show_error("检查更新失败", "无法连接更新服务器（Gitee：连接超时）")
    assert fdlg.state == "error"
    has(fdlg.lbl_title.text(), "停用", "检查更新失败")
    has(fdlg.lbl_stat.text(), "停用", "连接超时", "手动下载")
    assert fdlg.btn_go.text() == "重试" and fdlg.btn_alt.text() == "退出程序"
    # 点「退出程序」→ 允许关闭
    _closed = []
    fdlg.accepted.connect(lambda: _closed.append("acc"))
    fdlg.finished.connect(lambda r: _closed.append(r))
    fdlg._on_alt()
    assert fdlg._allow_close is True and _closed, "退出程序应真正关闭窗口"
    # 非强制模式下 reject 仍可正常关闭
    ndlg = M.UpdateDialog(None, current="1.4.0", auto_start=False)
    ndlg._show_latest()
    ndlg.reject()
    assert ndlg._allow_close is False and ndlg.forced is False
    # _on_checked 收到 deprecated=True 时自动进入强制模式
    cdlg = M.UpdateDialog(None, current="1.4.0", auto_start=False)
    cdlg.state = "checking"
    cdlg._on_checked({"ok": True, "has_update": True, "current": "1.4.0", "deprecated": True,
                      "latest": dict(finfo, deprecated=True, has_update=True)})
    assert cdlg.forced is True and cdlg.state == "avail"
    assert cdlg.btn_alt.text() == "退出程序" and cdlg.btn_go.text() == "立即更新到 v1.5.0"
    # _on_checked 收到未停用的结果 → 保持普通更新模式
    cdlg2 = M.UpdateDialog(None, current="1.3.10", auto_start=False)
    cdlg2.state = "checking"
    cdlg2._on_checked({"ok": True, "has_update": True, "current": "1.3.10", "deprecated": False,
                       "latest": dict(info, deprecated=False, has_update=True)})
    assert cdlg2.forced is False and cdlg2.btn_alt.text() == "稍后" and cdlg2.btn_go.text() == "立即更新"
finally:
    M.update_supported = _orig_sup
print("10. dialog state machine OK")

print("ALL UPDATE TESTS PASSED")
