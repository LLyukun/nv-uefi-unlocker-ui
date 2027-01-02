# -*- coding: utf-8 -*-
"""多家族（GTX 16 / RTX 20 / RTX 30 / RTX 40）解析、结论、性能定位与部署参数测试。"""
import os
import sys
import types
import importlib.util

for name in ["PySide6", "PySide6.QtCore", "PySide6.QtGui", "PySide6.QtWidgets"]:
    sys.modules[name] = types.ModuleType(name)


class _Dummy:
    def __getattr__(self, k):
        return _Dummy()

    def __call__(self, *a, **k):
        return _Dummy()

    def __or__(self, o):
        return self

    def __ror__(self, o):
        return self


qtw = sys.modules["PySide6.QtWidgets"]
for n in ["QApplication", "QMainWindow", "QWidget", "QVBoxLayout", "QHBoxLayout", "QGridLayout", "QLabel",
          "QPushButton", "QPlainTextEdit", "QMessageBox", "QFrame", "QSizePolicy", "QScrollArea", "QDialog",
          "QDialogButtonBox", "QProgressBar", "QFileDialog"]:
    setattr(qtw, n, type(n, (), {"__init__": lambda self, *a, **k: None}))
qtc = sys.modules["PySide6.QtCore"]
for n in ["Qt", "QThread", "Signal", "QTimer", "QSize", "QObject"]:
    setattr(qtc, n, type(n, (), {"__init__": lambda self, *a, **k: None}))
qtg = sys.modules["PySide6.QtGui"]
for n in ["QFont", "QIcon", "QTextCursor", "QPixmap"]:
    setattr(qtg, n, type(n, (), {"__init__": lambda self, *a, **k: None}))

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(os.path.dirname(HERE), "app", "NvUnlockTool.py")
spec = importlib.util.spec_from_file_location("nvut", APP)
M = importlib.util.module_from_spec(spec)
spec.loader.exec_module(M)
sys.path.insert(0, HERE)
import families as F  # noqa: E402


def rows_for(die, off=(), gpc_disabled=(), rec=(), deff=(), unmapped_rows=()):
    """按 die 宽度生成 token 行；off/deff/rec 为 (gpc, tpc) 集合；gpc_disabled 为整行关闭的 gpc 集合。"""
    widths = F.DIE_LAYOUT[die]
    out = []
    for g, w in enumerate(widths):
        if g in gpc_disabled:
            out.append((["OFF"] * w, {"disabled": True}))
            continue
        toks = []
        for t in range(w):
            if (g, t) in deff:
                toks.append("DEF")
            elif (g, t) in rec:
                toks.append("REC")
            elif (g, t) in off:
                toks.append("OFF")
            else:
                toks.append("ON")
        if g in unmapped_rows:
            out.append((toks, {"unmapped": True}))
        else:
            out.append(toks)
    return out


def check(sample, **exp):
    d = M.parse_ssdiag(sample)
    d["perf"] = M.perf_position(d)
    return d


def assert_eq(actual, expect, label):
    assert actual == expect, f"{label}: got {actual!r}, want {expect!r}"


# ------------------------------------------------------------------ 1. RTX 3070 (GA104, 46/48 SM)
S_3070 = F.make_sample(
    gpu="NVIDIA GeForce RTX 3070", dev="2484", die="GA104", verdict="UNLOCKED", verdict_fam="ampere",
    rows=rows_for("GA104", off={(4, 0)}), gsp_line="EnableGpuFirmware unset (LEGACY mode)")
d = check(S_3070)
assert_eq(d["die"], "GA104", "3070 die")
assert_eq(d["family"], "ga102", "3070 family")
assert_eq(d["series"], "RTX 30", "3070 series")
assert_eq(d["arch"], "ampere", "3070 arch")
assert_eq((d["full_tpc"], d["full_sm"], d["active_tpc"], d["active_sm"]), (24, 48, 23, 46), "3070 counts")
assert_eq((d["off"], d["gpc_off"], d["def"], d["rec"]), (1, 0, 0, 0), "3070 cuts")
assert_eq(d["off_pos"], ["GPC4.TPC0"], "3070 off_pos")
assert_eq((d["unlocked"], d["verdict_state"]), (True, "UNLOCKED"), "3070 verdict")
assert_eq((d["ss0"], d["ss1"], d["feat_plm"], d["en_sw"]), ("0x88888888", "0x00000008", "0xffffffff", "0x00000001"), "3070 regs")
assert_eq(d["verify"].get("tpc"), "PASS", "3070 verify tpc")
assert_eq(d["verify"].get("ss"), "PASS", "3070 verify ss")
assert_eq(d["gsp_mode"], "UNSET", "3070 gsp unset")
assert_eq(d["layout"], "6 GPC × 4 TPC × 2 SM", "3070 layout")
assert_eq(d["matrix"][4]["cells"], ["OFF", "ON", "ON", "ON"], "3070 GPC4 cells")
assert_eq(d["matrix"][4]["active"], 3, "3070 GPC4 active")
k = M.classify(d)
assert_eq(k[0], "done", "3070 classify kind")
assert_eq(k[1], "已解锁 · 特性生效（23/24 TPC = 46/48 SM）", "3070 classify title")
assert "RTX 30 系默认固件路线不回收 TPC 核心，核心数保持 23/24 TPC = 46/48 SM" in k[2], "3070 classify note"
p = d["perf"]
assert_eq((p["cuda"], p["equiv"], p["pct"], p["delta"]), (5888, "RTX 3070", 100, None), "3070 perf")
assert_eq((p["cuda_per_sm"], p["arch_cn"], p["is_tpc_unlock"] if "is_tpc_unlock" in p else p["tpc_unlock"], p["gain_equiv"]),
          (128, "Ampere", False, ""), "3070 perf meta")

# ------------------------------------------------------------------ 2. RTX 3060 12GB 出厂（GA106，28/30 SM，1 DEF）
S_3060 = F.make_sample(
    gpu="NVIDIA GeForce RTX 3060", dev="2504", fam_line="ga10x (Ampere GA103/104/106/107)", die="GA106",
    verdict="NOT_UNLOCKED", verdict_fam="ampere", unlocked=False, ss0="0x00000000", ss1="0x00000000",
    en_sw="0x00000000", rows=rows_for("GA106", deff={(0, 3)}), turing_check=False)
d = check(S_3060)
assert_eq((d["die"], d["family"], d["full_tpc"], d["full_sm"], d["active_tpc"], d["active_sm"]), ("GA106", "ga102", 15, 30, 14, 28), "3060 counts")
assert_eq((d["off"], d["def"], d["gpc_off"]), (0, 1, 0), "3060 cuts")
assert_eq(d["matrix"][0]["cells"], ["ON", "ON", "ON", "DEF", "ON"], "3060 GPC0 cells")
assert_eq((d["unlocked"], d["verdict_state"]), (False, "NOT_UNLOCKED"), "3060 verdict")
assert_eq(d["verify"].get("tpc"), "FAIL", "3060 verify tpc")
k = M.classify(d)
assert_eq(k[0], "can", "3060 classify kind")
assert_eq(k[1], "可以开核 —— 解锁 SS / Quadro 特性（RTX 30 Ampere）", "3060 classify title")
assert "不回收 TPC 核心" in k[2], "3060 classify note"
assert "核心数保持 14/15 TPC = 28/30 SM" in k[2], "3060 classify note counts"
p = d["perf"]
assert_eq((p["cuda"], p["equiv"], p["pct"], p["delta"], p["gain_equiv"]), (3584, "RTX 3060", 100, None, ""), "3060 perf")
assert_eq(p["filled"], 93, "3060 filled")

# ------------------------------------------------------------------ 3. RTX 4090（AD102，128/144 SM，整 GPC 关闭）
S_4090 = F.make_sample(
    gpu="NVIDIA GeForce RTX 4090", dev="2684", fam_line="ad10x (Ada)", die="AD102",
    verdict="UNLOCKED", verdict_fam="ada", rows=rows_for("AD102", off={(1, 0), (2, 0)}, gpc_disabled={0}))
d = check(S_4090)
assert_eq((d["die"], d["family"], d["series"], d["arch"]), ("AD102", "ad102", "RTX 40", "ada"), "4090 meta")
assert_eq((d["full_tpc"], d["full_sm"], d["active_tpc"], d["active_sm"]), (72, 144, 64, 128), "4090 counts")
assert_eq((d["off"], d["gpc_off"], d["off_pos"], d["gpc_off_pos"]), (2, 6, ["GPC1.TPC0", "GPC2.TPC0"],
                                                                    [f"GPC0.TPC{i}" for i in range(6)]), "4090 cuts")
assert_eq(len(d["matrix"]), 12, "4090 rows")
assert_eq(d["matrix"][0]["gpc_disabled"], True, "4090 GPC0 disabled")
assert_eq(d["matrix"][0]["active"], 0, "4090 GPC0 active")
assert_eq(d["layout"], "12 GPC × 6 TPC × 2 SM", "4090 layout")
k = M.classify(d)
assert_eq(k[0], "done", "4090 classify kind")
assert_eq(k[1], "已解锁 · 特性生效（64/72 TPC = 128/144 SM）", "4090 classify title")
assert "不回收 TPC 核心" in k[2] and "8 个关闭的 TPC" in k[2], "4090 classify note"
p = d["perf"]
assert_eq((p["cuda"], p["equiv"], p["pct"], p["delta"], p["gain_equiv"], p["cuda_per_sm"]),
          (16384, "RTX 4090", 100, None, "", 128), "4090 perf")

# ------------------------------------------------------------------ 4. RTX 4080（AD103 混合宽度 6/6/6/4/6/6/6，76/80 SM）
S_4080 = F.make_sample(
    gpu="NVIDIA GeForce RTX 4080", dev="2704", fam_line="ad10x (Ada)", die="AD103",
    verdict="UNLOCKED", verdict_fam="ada", rows=rows_for("AD103", off={(0, 0), (1, 0)}))
d = check(S_4080)
assert_eq((d["die"], d["family"], d["full_tpc"], d["full_sm"], d["active_tpc"], d["active_sm"]), ("AD103", "ad102", 40, 80, 38, 76), "4080 counts")
assert_eq(d["off_pos"], ["GPC0.TPC0", "GPC1.TPC0"], "4080 off_pos")
assert_eq(d["layout"], "7 GPC（6/6/6/4/6/6/6 TPC/GPC）× 2 SM", "4080 layout")
assert_eq(len(d["matrix"][3]["cells"]), 4, "4080 GPC3 width")
assert_eq(d["matrix"][3]["active"], 4, "4080 GPC3 active")
k = M.classify(d)
assert_eq((k[0], k[1]), ("done", "已解锁 · 特性生效（38/40 TPC = 76/80 SM）"), "4080 classify")
p = d["perf"]
assert_eq((p["cuda"], p["equiv"], p["pct"], p["delta"]), (9728, "RTX 4080", 100, None), "4080 perf")

# ------------------------------------------------------------------ 5. RTX 4070 Ti SUPER 出厂（AD103，整 GPC3 关闭，66/80 SM）
S_4070TIS = F.make_sample(
    gpu="NVIDIA GeForce RTX 4070 Ti SUPER", dev="2705", fam_line="ad10x (Ada)", die="AD103",
    verdict="NOT_UNLOCKED", verdict_fam="ada", unlocked=False, ss0="0x00000000", ss1="0x00000000",
    en_sw="0x00000000", rows=rows_for("AD103", off={(0, 0), (1, 0), (6, 0)}, gpc_disabled={3}))
d = check(S_4070TIS)
assert_eq((d["full_tpc"], d["full_sm"], d["active_tpc"], d["active_sm"]), (40, 80, 33, 66), "4070TiS counts")
assert_eq((d["off"], d["gpc_off"], d["off_pos"]), (3, 4, ["GPC0.TPC0", "GPC1.TPC0", "GPC6.TPC0"]), "4070TiS cuts")
assert_eq(d["matrix"][3]["gpc_disabled"], True, "4070TiS GPC3 disabled")
assert_eq(d["matrix"][3]["active"], 0, "4070TiS GPC3 active")
assert_eq(d["matrix"][3]["sm"], 0, "4070TiS GPC3 sm")
k = M.classify(d)
assert_eq(k[0], "can", "4070TiS classify kind")
assert_eq(k[1], "可以开核 —— 解锁 SS / Quadro 特性（RTX 40 Ada）", "4070TiS classify title")
assert "7 个关闭的 TPC" in k[2] and "核心数保持 33/40 TPC = 66/80 SM" in k[2], "4070TiS classify note"
assert "不回收" in k[2], "4070TiS classify no-reclaim"
assert "TPC" not in k[1], "4070TiS title no tpc claim"
p = d["perf"]
assert_eq((p["cuda"], p["equiv"], p["pct"], p["delta"], p["filled"]), (8448, "RTX 4070 Ti SUPER", 100, None, 82), "4070TiS perf")

# ------------------------------------------------------------------ 6. RTX 4060（AD107 3×4，24/24 SM 满 die 未解锁 → 只解锁特性）
S_4060 = F.make_sample(
    gpu="NVIDIA GeForce RTX 4060", dev="2882", fam_line="ad10x (Ada)", die="AD107",
    verdict="NOT_UNLOCKED", verdict_fam="ada", unlocked=False, ss0="0x00000000", ss1="0x00000000",
    en_sw="0x00000000", rows=rows_for("AD107"))
d = check(S_4060)
assert_eq((d["die"], d["family"], d["full_tpc"], d["full_sm"], d["active_tpc"], d["active_sm"]), ("AD107", "ad102", 12, 24, 12, 24), "4060 counts")
assert_eq((d["off"], d["gpc_off"], d["def"]), (0, 0, 0), "4060 cuts")
k = M.classify(d)
assert_eq((k[0], k[1]), ("can", "可以开核 —— 解锁 SS / Quadro 特性（RTX 40 Ada）"), "4060 classify")
assert "核心数保持 12/12 TPC = 24/24 SM" not in k[2], "4060 no tpc note"
p = d["perf"]
assert_eq((p["cuda"], p["equiv"], p["gain_equiv"]), (3072, "RTX 4060", ""), "4060 perf")
assert_eq(d["layout"], "3 GPC × 4 TPC × 2 SM", "4060 layout")

# ------------------------------------------------------------------ 7. GTX 1660 SUPER（TU116，22/24 SM，Turing 可回收 1 个 TPC）
S_1660S = F.make_sample(
    gpu="NVIDIA GeForce GTX 1660 SUPER", dev="21c4", fam_line="tu11x (Turing TU116/117)", die="TU116",
    verdict="NOT_UNLOCKED (TU11x fuse-shadow checklist incomplete; FEAT SS0/SS1 are not the verdict)",
    verdict_fam="turing", unlocked=False, ss0="0x00000000", ss1="0x00000000", en_sw="0x00000000",
    rows=rows_for("TU116", off={(2, 0)}), turing_check=True)
d = check(S_1660S)
assert_eq((d["die"], d["family"], d["series"], d["arch"]), ("TU116", "tu11x", "GTX 16", "turing"), "1660S meta")
assert_eq((d["full_tpc"], d["full_sm"], d["active_tpc"], d["active_sm"]), (12, 24, 11, 22), "1660S counts")
assert_eq((d["off"], d["off_pos"], d["gpc_off"]), (1, ["GPC2.TPC0"], 0), "1660S cuts")
assert_eq((d["unlocked"], d["verdict_state"]), (False, "NOT_UNLOCKED"), "1660S verdict")
assert_eq(d["verify"].get("tpc"), "FAIL", "1660S verify tpc")
k = M.classify(d)
assert_eq(k[0], "can", "1660S classify kind")
assert_eq(k[1], "可以开核 —— 可回收 1 个 TPC（+2 SM）", "1660S classify title")
assert "GPC2.TPC0" in k[2] and "11/12 TPC = 22/24 SM" in k[2], "1660S classify detail"
p = d["perf"]
assert_eq((p["cuda"], p["equiv"], p["pct"], p["delta"]), (1408, "GTX 1660 SUPER", 100, None), "1660S perf")
assert_eq((p["gain_equiv"], p["gain_pct"]), ("GTX 1660 Ti", 9), "1660S gain")
assert_eq(p["cuda_per_sm"], 64, "1660S cuda per sm")

# 同款 GTX 1660 SUPER 已解锁但仍有 1 个 TPC 未回收 → 仍提示可补开
S_1660S_UNL = F.make_sample(
    gpu="NVIDIA GeForce GTX 1660 SUPER", dev="21c4", fam_line="tu11x (Turing TU116/117)", die="TU116",
    verdict="UNLOCKED (TU11x fuse-shadow state live; FEAT SS0/SS1 are not the carrier; effective SM rate needs a benchmark)",
    verdict_fam="turing", rows=rows_for("TU116", off={(2, 0)}), turing_check=True)
d = check(S_1660S_UNL)
k = M.classify(d)
assert_eq((k[0], k[1]), ("can", "已解锁特性，仍有 1 个 TPC 可回收"), "1660S unlocked-but-cut")

# ------------------------------------------------------------------ 8. GTX 1660 Ti（TU116 满 die 已解锁）
S_1660TI = F.make_sample(
    gpu="NVIDIA GeForce GTX 1660 Ti", dev="2182", fam_line="tu11x (Turing TU116/117)", die="TU116",
    verdict="UNLOCKED (TU11x fuse-shadow state live; FEAT SS0/SS1 are not the carrier; effective SM rate needs a benchmark)",
    verdict_fam="turing", rows=rows_for("TU116"), turing_check=True)
d = check(S_1660TI)
k = M.classify(d)
assert_eq((k[0], k[1]), ("done", "已开核 · 满血（12/12 TPC = 24/24 SM）"), "1660Ti classify")
p = d["perf"]
assert_eq((p["cuda"], p["equiv"], p["pct"], p["delta"]), (1536, "GTX 1660 Ti", 100, None), "1660Ti perf")

# ------------------------------------------------------------------ 9. GTX 1650（TU117 2×4，14/16 SM）
S_1650 = F.make_sample(
    gpu="NVIDIA GeForce GTX 1650", dev="1f82", fam_line="tu11x (Turing TU116/117)", die="TU117",
    verdict="NOT_UNLOCKED (TU11x fuse-shadow checklist incomplete; FEAT SS0/SS1 are not the verdict)",
    verdict_fam="turing", unlocked=False, ss0="0x00000000", ss1="0x00000000", en_sw="0x00000000",
    rows=rows_for("TU117", off={(1, 0)}), turing_check=True)
d = check(S_1650)
assert_eq((d["die"], d["family"], d["full_tpc"], d["active_tpc"], d["active_sm"]), ("TU117", "tu11x", 8, 7, 14), "1650 counts")
k = M.classify(d)
assert_eq((k[0], k[1]), ("can", "可以开核 —— 可回收 1 个 TPC（+2 SM）"), "1650 classify")
p = d["perf"]
assert_eq((p["cuda"], p["equiv"], p["pct"], p["delta"], p["gain_equiv"], p["gain_pct"]), (896, "GTX 1650", 100, None, "GTX 1650 SUPER", 14), "1650 perf")

# ------------------------------------------------------------------ 10. RTX 2080 Ti 大 die（TU102，36 TPC / 72 SM）
S_2080TI = F.make_sample(
    gpu="NVIDIA GeForce RTX 2080 Ti", dev="1e04", fam_line="tu10x (Turing)", die="TU102",
    verdict="NOT_UNLOCKED", verdict_fam="turing", unlocked=False, ss0="0x00000000", ss1="0x00000000",
    en_sw="0x00000000", rows=rows_for("TU102", off={(5, 0), (5, 1), (5, 2), (5, 3)}), turing_check=True)
d = check(S_2080TI)
assert_eq((d["full_tpc"], d["full_sm"], d["active_tpc"], d["active_sm"], d["off"]), (36, 72, 32, 64, 4), "2080Ti counts")
k = M.classify(d)
assert_eq((k[0], k[1]), ("can", "可以开核 —— 可回收 4 个 TPC（+8 SM）"), "2080Ti classify")
p = d["perf"]
# 64 SM × 64 = 4096 CUDA：取不小于它的最小参考卡 RTX 2080 Ti（4352）→ 94%，比出厂 4352 少 6%
assert_eq((p["cuda"], p["equiv"], p["pct"], p["delta"], p["gain_equiv"]), (4096, "RTX 2080 Ti", 94, -6, "TITAN RTX"), "2080Ti perf")

# 整 GPC 行（Turing）→ gpc_off 计入可回收，并提示 gpc_unlock 两段式
S_TU_GPC = F.make_sample(
    gpu="NVIDIA GeForce RTX 2070", dev="1f02", fam_line="tu10x (Turing)", die="TU106",
    verdict="NOT_UNLOCKED", verdict_fam="turing", unlocked=False, ss0="0x00000000", ss1="0x00000000",
    en_sw="0x00000000", rows=rows_for("TU106", gpc_disabled={2}), turing_check=True)
d = check(S_TU_GPC)
assert_eq((d["gpc_off"], d["gpc_off_pos"], d["off"]), (6, [f"GPC2.TPC{i}" for i in range(6)], 0), "TU GPC off")
k = M.classify(d)
assert_eq(k[0], "can", "TU GPC classify kind")
assert "6 个 TPC" in k[1] and "gpc_unlock = all-off" in k[2], "TU GPC classify detail"

# 未映射行（DEF/CP map n/a）不计入健康 OFF
S_UNMAPPED = F.make_sample(
    gpu="NVIDIA GeForce RTX 3080", dev="2206", fam_line="ga102 (Ampere)", die="GA102",
    verdict="NOT_UNLOCKED", verdict_fam="ampere", unlocked=False, ss0="0x00000000", ss1="0x00000000",
    en_sw="0x00000000", rows=rows_for("GA102", off={(6, 0), (1, 0)}, unmapped_rows={1}))
d = check(S_UNMAPPED)
assert_eq((d["off"], d["gpc_off"], d["unknown_off"]), (1, 0, 1), "unmapped rows")
assert_eq(d["off_pos"], ["GPC6.TPC0"], "unmapped off_pos")
assert_eq((d["full_tpc"], d["active_tpc"]), (42, 40), "3080 counts")
assert_eq(d["matrix"][1]["unmapped"], True, "3080 GPC1 unmapped flag")
k = M.classify(d)
assert "1 个关闭的 TPC" in k[2], "3080 note counts only healthy off"

# ------------------------------------------------------------------ 11. 不支持的家族
for name, dev, die, famline in [
    ("NVIDIA A100", "20b0", "GA100", "outside the tu10x/ga10x/ad10x families"),
    ("NVIDIA GeForce RTX 5090", "2b85", "GB202", "outside the tu10x/ga10x/ad10x families"),
    ("NVIDIA GeForce GTX 1080 Ti", "1b06", "GP102", "outside the tu10x/ga10x/ad10x families"),
]:
    widths = [8] * 8 if die != "GP102" else [6] * 6
    s = (f"GPU 1: {name}\nGPU 1 PCI: 10de:{dev} SUBSYS 0\nGPU 1 family: {famline} - OUT-OF-SCOPE\n"
         f"  DIE topology: {die} = {len(widths)} GPC x {widths[0]} TPC x 2 SM (source=die table)\n"
         + "\n".join(f"  GPC{g}  " + " ".join("[ ON]" for _ in range(widths[g])) + f"   {widths[g]} TPC / {widths[g] * 2} SM" for g in range(len(widths))) + "\n"
         + f"  total: {len(widths) * widths[0]}/{len(widths) * widths[0]} TPC active = {len(widths) * widths[0] * 2}/{len(widths) * widths[0] * 2} SM\n")
    d = M.parse_ssdiag(s)
    k = M.classify(d)
    assert_eq(k[0], "no", f"{name} classify kind")
    assert "不在支持范围" in k[1], f"{name} classify title"
    p = M.perf_position(d)
    assert p.get("ok") is False and "不在支持范围" in p.get("why", ""), f"{name} perf why"

# ------------------------------------------------------------------ 12. 家族工具函数
for die, g, full_t in [("TU102", 6, 36), ("TU104", 6, 24), ("TU106", 3, 18), ("TU116", 3, 12), ("TU117", 2, 8),
                       ("GA102", 7, 42), ("GA103", 6, 30), ("GA104", 6, 24), ("GA106", 3, 15), ("GA107", 2, 10),
                       ("AD102", 12, 72), ("AD103", 7, 40), ("AD104", 5, 30), ("AD106", 3, 18), ("AD107", 3, 12)]:
    sp = M.die_spec(die)
    assert sp is not None, die
    assert_eq((sp["gpc"], sp["full_tpc"], sp["full_sm"]), (g, full_t, full_t * 2), f"die_spec {die}")
    assert_eq(M.die_spec(die.lower())["full_tpc"], full_t, f"die_spec lower {die}")
assert_eq(M.die_spec("GA100"), None, "GA100 unsupported")
assert_eq(M.die_spec("GB202"), None, "GB202 unsupported")

for dv, fam in [("1e84", "tu10x"), ("1f06", "tu10x"), ("1e04", "tu10x"),
                ("1f81", "tu11x"), ("1f82", "tu11x"), ("21c4", "tu11x"), ("21d1", "tu11x"),
                ("2182", "tu11x"), ("21a0", "tu11x"),
                ("2200", "ga102"), ("223f", "ga102"), ("2206", "ga102"), ("2400", "ga102"), ("2484", "ga102"),
                ("25a2", "ga102"), ("25ff", "ga102"),
                ("2600", "ad102"), ("2684", "ad102"), ("2704", "ad102"), ("2882", "ad102"), ("28ff", "ad102"),
                ("20b0", ""), ("2b85", ""), ("1b06", ""), ("1e00", ""), ("2300", "")]:
    assert_eq(M.dev_family(dv), fam, f"dev_family {dv}")

# 多卡机器：all_devs / families 都能收集（按出现顺序去重）
S_MULTI2 = ("GPU 1 PCI: 10de:1e84\nGPU 2 PCI: 10de:2484\n"
            "GPU 1: NVIDIA GeForce RTX 2070 SUPER\nGPU 2: NVIDIA GeForce RTX 3070\n")
d = M.parse_ssdiag(S_MULTI2)
assert_eq(d["all_devs"], ["1e84", "2484"], "multi all_devs")
assert_eq(d["families"], ["tu10x", "ga102"], "multi families")

# ------------------------------------------------------------------ 13. 部署参数（家族差异）
w = M.DeployWorker("2484", tpc_unlock=False, family="ga102")
assert_eq((w.gsp, w.tpc_unlock, w.gpc_unlock), (False, False, False), "deploy ga102")
w = M.DeployWorker("2684", tpc_unlock=False, family="ad102")
assert_eq((w.gsp, w.tpc_unlock, w.gpc_unlock), (False, False, False), "deploy ad102")
w = M.DeployWorker("1e84", tpc_unlock=True, family="tu10x")
assert_eq((w.gsp, w.tpc_unlock, w.gpc_unlock), (True, True, False), "deploy tu10x")
w = M.DeployWorker("21c4", tpc_unlock=True, gpc_unlock=True, family="tu11x", families=["tu11x"])
assert_eq((w.gsp, w.tpc_unlock, w.gpc_unlock, w.families), (True, True, True, ["tu11x"]), "deploy tu11x")

# 注册表/配置源码级检查：非 Turing 不写 tpc_unlock/gpc_unlock，且 make-usbroot 始终 -Family all
src = open(APP, encoding="utf-8").read()
assert '"-Family", "all"' in src and "tpc_unlock = all-off" in src and "gpc_unlock = all-off" in src
assert "self.gsp = self.family in (\"tu10x\", \"tu11x\")" in src
assert "if self.gpc_unlock and" in src and "if self.tpc_unlock and" in src

# ------------------------------------------------------------------ 14. 矩阵 OFF 标注（非 Turing 家族 = 出厂屏蔽，不回收）
d = M.parse_ssdiag(S_3070)          # GA104（ga102），GPC4.TPC0 被熔丝关闭
row = d["matrix"][4]
shown, tip = M.matrix_cell_view(d, row, 0, "OFF")
assert_eq(shown, "OFF_FIX", "3070 OFF shown")
assert "出厂熔丝屏蔽" in tip and "不可开核" in tip and "RTX 30" in tip and "不回收 TPC" in tip, f"3070 OFF tip: {tip}"
assert_eq(M.CELL_TEXT["OFF_FIX"], "OFF·不可开核", "OFF_FIX text")
assert "dashed" in M.CELL_STYLES["OFF_FIX"], "OFF_FIX style dashed"
shown, tip = M.matrix_cell_view(d, row, 1, "ON")
assert_eq((shown, tip), ("ON", "GPC4.TPC1 · 已启用 · 2 SM"), "3070 ON unchanged")

d = M.parse_ssdiag(S_4090)          # AD102，整组 GPC0 关闭（Ada）
row = d["matrix"][0]
assert_eq(row["gpc_disabled"], True, "4090 GPC0 disabled flag")
shown, tip = M.matrix_cell_view(d, row, 0, "OFF")
assert_eq(shown, "OFF_FIX", "4090 gpc_disabled shown")
assert "整组 GPC 关闭" in tip and "不可开核" in tip and "出厂屏蔽" in tip, f"4090 gpc_disabled tip: {tip}"

d = M.parse_ssdiag(S_2080TI)        # Turing：OFF 标注为“可开核”，不改标为出厂屏蔽
row = d["matrix"][5]
shown, tip = M.matrix_cell_view(d, row, 0, "OFF")
assert_eq(shown, "OFF", "2080Ti OFF shown")
assert "可开核（开核后" in tip and "不可开核" not in tip and "出厂" not in tip, f"2080Ti OFF tip: {tip}"

d = M.parse_ssdiag(S_1660S)         # GTX 1660 SUPER（TU116）：OFF 标注为可开核、开核点亮
row = d["matrix"][2]
shown, tip = M.matrix_cell_view(d, row, 0, "OFF")
assert_eq(shown, "OFF", "1660S OFF shown")
assert "可开核（开核后" in tip and "tpc_unlock" in tip and "不可开核" not in tip and "出厂" not in tip, f"1660S OFF tip: {tip}"
assert_eq(M.CELL_TEXT["OFF"], "OFF·可开核", "OFF text")
assert "dashed" not in M.CELL_STYLES["OFF"], "OFF style solid"
k = M.classify(d)
assert_eq(k[0], "can", "1660S classify kind")
assert "可回收 1 个 TPC" in k[1] and "开核后预计达到 12 TPC / 24 SM" in k[2], "1660S classify reclaim"

d = M.parse_ssdiag(S_TU_GPC)        # Turing 整 GPC 行：保持原提示并说明可回收
row = d["matrix"][2]
shown, tip = M.matrix_cell_view(d, row, 0, "OFF")
assert_eq((shown, tip), ("OFF", "GPC2.TPC0 · 整组 GPC 关闭（GPC disabled） · 可开核（gpc_unlock = all-off 两段式）"),
          "TU GPC shown/tip")

d = M.parse_ssdiag(S_UNMAPPED)      # 未映射行：单列 OFF_UNK（映射不可读），统一归为不可开核
row = d["matrix"][1]
shown, tip = M.matrix_cell_view(d, row, 0, "OFF")
assert_eq(shown, "OFF_UNK", "unmapped shown")
assert "映射不可读" in tip and "不可开核" in tip and "出厂" not in tip, f"unmapped tip: {tip}"
assert_eq(M.CELL_TEXT["OFF_UNK"], "OFF·不可开核", "OFF_UNK text")

# 非 Turing 的 DEF 仍为 DEF；Turing 的 [REC]/[DEF] 不受影响
shown, tip = M.matrix_cell_view(d, row, 1, "DEF")
assert_eq(shown, "DEF", "DEF unchanged")

# ------------------------------------------------------------------ 15. RTX 2050 Laptop（GA107，实机成功样例：16/20 SM，TPC0 出厂屏蔽）
S_2050 = F.make_sample(
    gpu="NVIDIA GeForce RTX 2050", dev="25ad", fam_line="ga102 (Ampere)", die="GA107",
    verdict="UNLOCKED", verdict_fam="ampere", rows=rows_for("GA107", off={(0, 0), (1, 0)}))
d = check(S_2050)
assert_eq((d["family"], d["full_tpc"], d["full_sm"], d["active_tpc"], d["active_sm"]), ("ga102", 10, 20, 8, 16), "2050 counts")
assert_eq((d["off"], d["gpc_off"], d["def"]), (2, 0, 0), "2050 cuts")
k = M.classify(d)
assert_eq((k[0], k[1]), ("done", "已解锁 · 特性生效（8/10 TPC = 16/20 SM）"), "2050 classify title")
assert "2 个关闭的 TPC（出厂屏蔽）" in k[2] and "RTX 30 系默认固件路线不回收 TPC 核心" in k[2], "2050 classify note"
p = d["perf"]
assert_eq((p["equiv"], p["pct"], p["filled"], p["cuda"]), ("RTX 3050 Laptop", 100, 80, 2048), "2050 perf")
for g in (0, 1):
    shown, tip = M.matrix_cell_view(d, d["matrix"][g], 0, d["matrix"][g]["cells"][0])
    assert_eq(shown, "OFF_FIX", f"2050 GPC{g}.TPC0 shown")
    assert "出厂熔丝屏蔽" in tip, f"2050 GPC{g}.TPC0 tip: {tip}"

print("ALL FAMILY TESTS PASSED")
