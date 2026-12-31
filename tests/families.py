# -*- coding: utf-8 -*-
"""合成各显卡家族的 ssdiag 0.9.14 输出样例（字段/格式严格按上游 tools/ssdiag/main.rs）。

仅用于解析、结论与界面渲染测试：真实输出请在对应显卡机器上运行
`ssdiag-*.exe > ssdiag.txt` 获取。
"""

DIE_LAYOUT = {
    "TU102": [6] * 6, "TU104": [4] * 6, "TU106": [6] * 3, "TU116": [4] * 3, "TU117": [4] * 2,
    "GA102": [6] * 7, "GA103": [5] * 6, "GA104": [4] * 6, "GA106": [5] * 3, "GA107": [5] * 2,
    "AD102": [6] * 12, "AD103": [6, 6, 6, 4, 6, 6, 6], "AD104": [6] * 5, "AD106": [6] * 3, "AD107": [4] * 3,
}


def layout_desc(widths):
    if len(set(widths)) == 1:
        return f"{len(widths)} GPC x {widths[0]} TPC x 2 SM"
    return f"{len(widths)} GPC ({'/'.join(str(w) for w in widths)} TPC/GPC) x 2 SM"


def _cells(tokens):
    out = []
    for t in tokens:
        out.append({"ON": "[ ON]", "OFF": "[OFF]", "REC": "[REC]", "DEF": "[DEF]"}.get(t, "[?? ]"))
    return " ".join(out)


def rows_for(die, off=(), gpc_disabled=(), rec=(), deff=(), unmapped_rows=()):
    """按 die 宽度生成 token 行；off/deff/rec 为 (gpc, tpc) 集合；gpc_disabled 为整行关闭的 gpc 集合。"""
    widths = DIE_LAYOUT[die]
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


def make_sample(gpu="NVIDIA GeForce RTX 3070", dev="2484", fam_line="ga10x (Ampere GA103/104/106/107)",
                die="GA104", rows=None, verdict="UNLOCKED", verdict_fam="ampere", unlocked=True,
                ss0="0x88888888", ss1="0x00000008", plm="0xffffffff", en_sw="0x00000001",
                driver="32.0.16.2147 (621.47), dated 11-28-2026", turing_check=False,
                gsp_line="", extra_notes=""):
    """rows: [ [tokens...] 或 (tokens, flags) ]，flags 可为 {"disabled": True, "unmapped": True}。"""
    widths = DIE_LAYOUT[die]
    maxw = max(widths)
    rows = rows or [[("OFF" if i == 0 and g < 2 else "ON") for i in range(widths[g])] for g in range(len(widths))]
    mat = []
    total_on = 0
    n_off = n_gpc = n_rec = n_def = n_unk = 0
    for gi, raw in enumerate(rows):
        flags = {}
        if isinstance(raw, tuple):
            raw, flags = raw
        cells = _cells(raw)
        on = sum(1 for t in raw if t == "ON")
        total_on += on
        pad = "      " * (maxw - len(raw))
        if flags.get("disabled"):
            suffix = "  0 TPC / 0 SM (GPC disabled)"
            n_gpc += len(raw)
        elif flags.get("unmapped"):
            suffix = f"  {on} TPC / {on * 2} SM  [DEF/CP map n/a]"
            n_unk += len(raw) - on
        else:
            suffix = f"  {on} TPC / {on * 2} SM"
            for t in raw:
                if t == "OFF":
                    n_off += 1
                elif t == "REC":
                    n_rec += 1
                elif t == "DEF":
                    n_def += 1
        mat.append(f"  GPC{gi:<2} {cells}{pad}{suffix}")
        # upstream: GPC{gpc:<2} + space -> "GPC0  [...]" (two spaces before first cell)
    full_tpc = sum(widths)
    full_sm = full_tpc * 2
    act_sm = total_on * 2
    L = []
    L.append("===== ssdiag inventory v0.9.14 (read-only; no admin, no driver) =====")
    L.append("OS:      Windows 11 24H2 build 26100.1000")
    L.append(f"GPU 1: {gpu}")
    L.append(f"GPU 1 PCI: 10de:{dev} SUBSYS 00001458 BDF 01:00.0")
    L.append(f"GPU 1 family: {fam_line} - IN-SCOPE (unlock transaction family)")
    L.append("GPU 1 VBIOS: 94.04.3a.40.8a (nvapi)")
    dline = f"GPU 1 driver: {driver}"
    if gsp_line:
        dline += "; " + gsp_line
    L.append(dline)
    L.append("GPU 1 RTD3: EnableRuntimePowerManagement = 0 (suppressed) - the driver will not park this card")
    L.append("Secure Boot = OFF")
    L.append("")
    L.append(f"  DIE topology: {die} = {layout_desc(widths)} (source=die table)")
    L.append("")
    L.append("  [PASS] ReBAR: BAR1 base=0x90000000 aperture=256 MiB")
    if turing_check:
        L.append("--- turing one-shot pipeline check (read-only) ---")
        L.append(f"  [PASS] SS: FEAT_PLM={plm} SS0={ss0} SS1={ss1} READOUT=0x00000000")
        L.append("  [PASS] PLM gates (7/8 OPEN, 1 UNREADABLE, 0 CLOSED):")
        L.append(f"  TPC die: {die} (PMC_BOOT_0=0x...; {layout_desc(widths)} = {full_tpc} TPC / {full_sm} SM full die)")
        L.append(f"  [{'PASS' if unlocked else 'FAIL'}] TPC reverse shadow: active_tpcs={total_on} active_sms={act_sm} (EN_SW_OVERRIDE={en_sw}; {die} full-die baseline {full_sm} SM)")
    else:
        L.append("--- ampere/ada/hopper one-shot GPC/TPC check (read-only) ---")
        L.append(f"  [{'PASS' if unlocked else 'FAIL'}] SS: FEAT_PLM={plm} SS0={ss0} SS1={ss1} READOUT_1=0x00000000")
        L.append(f"  FUSE state: EN_SW_OVERRIDE(0x820040)={en_sw} OPT_FEATURE_FUSES_OVERRIDE_DISABLE(0x8203f0)=0x00000000 FUSECTRL=0x000000f0 FUSEADDR=0x00000000")
        L.append("--- tpc (per-GPC floorsweep; die-aware; STATUS bit n = TPC n of that GPC fused OFF; read-only) ---")
        L.append(f"  TPC die: {die} (PMC_BOOT_0=0x...; {layout_desc(widths)} = {full_tpc} TPC / {full_sm} SM full die)")
        L.append("      STATUS=[0x00000030] OPT=[0x00000000] CTRL=[0x00000000] STAT_GPC=0x00000000")
        L.append("      DEFECTIVE=[0x00000000] DISABLE_CP=[0x00000000]")
        L.append("      RECONF=[0x00000000] OVR=[0x00000000]")
        L.append("      OPT_GPC_DISABLE=0x00000000 (bit per GPC)  OPT_GPC_DEFECTIVE=0x00000000 (bit per GPC)")
    L.extend(mat)
    L.append(f"  total: {total_on}/{full_tpc} TPC active = {act_sm}/{full_sm} SM ({die}: {layout_desc(widths)}; 1 TPC = 2 SM)")
    L.append(f"  cuts: {n_off} fuse/OFF (yellow), {n_rec} RECONF (orange), {n_def} protected defect DEF"
             + (f", {n_gpc} TPC in GPC-disabled rows" if n_gpc else "")
             + (f", {n_unk} OFF in DEF/CP-unmapped GPCs" if n_unk else ""))
    if not turing_check:
        L.append(f"  [{'PASS' if unlocked else 'FAIL'}] TPC scan: active={total_on}/{full_tpc} TPC = {act_sm}/{full_sm} SM ({die}; {layout_desc(widths)})")
        L.append(f"  experimentability: {n_off} OFF candidate(s) [{n_off} fuse/OFF yellow, {n_rec} RECONF orange], {n_def} DEF protected, {n_gpc} TPC in GPC-disabled rows, {n_unk} DEF/CP-unmapped")
    L.append(f"VERDICT [{verdict_fam}]: {verdict}")
    L.append("CANARY: intact + SS live - no reset, nothing rewrote the state after handoff")
    if extra_notes:
        L.append(extra_notes)
    return "\n".join(L) + "\n"
