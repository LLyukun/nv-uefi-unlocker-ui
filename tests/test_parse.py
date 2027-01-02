# -*- coding: utf-8 -*-
import sys, types, json, importlib.util, os

# stub PySide6 so we can import the app module without Qt
for name in ["PySide6", "PySide6.QtCore", "PySide6.QtGui", "PySide6.QtWidgets"]:
    m = types.ModuleType(name)
    sys.modules[name] = m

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
for n in ["QApplication","QMainWindow","QWidget","QVBoxLayout","QHBoxLayout","QGridLayout","QLabel","QPushButton",
          "QPlainTextEdit","QMessageBox","QFrame","QSizePolicy","QScrollArea","QDialog","QDialogButtonBox",
          "QProgressBar","QFileDialog"]:
    setattr(qtw, n, type(n, (), {"__init__": lambda self, *a, **k: None}))
qtc = sys.modules["PySide6.QtCore"]
for n in ["Qt","QThread","Signal","QTimer","QSize","QObject"]:
    setattr(qtc, n, type(n, (), {"__init__": lambda self, *a, **k: None}))
qtg = sys.modules["PySide6.QtGui"]
for n in ["QFont","QIcon","QTextCursor","QPixmap"]:
    setattr(qtg, n, type(n, (), {"__init__": lambda self, *a, **k: None}))

here = os.path.dirname(os.path.abspath(__file__))
app_path = os.path.join(os.path.dirname(here), "app", "NvUnlockTool.py")
spec = importlib.util.spec_from_file_location("nvut", app_path)
nvut = importlib.util.module_from_spec(spec)
spec.loader.exec_module(nvut)

sample = os.path.join(os.path.dirname(here), "ssdiag_elevated.txt")
if not os.path.isfile(sample):
    sample = os.path.join(os.getcwd(), "ssdiag_elevated.txt")
if not os.path.isfile(sample):
    print("skip: ssdiag_elevated.txt not present in this checkout; run test_families.py instead")
    raise SystemExit(0)
txt = open(sample, encoding="utf-8").read()
d = nvut.parse_ssdiag(txt)
for k in ["gpu_name","gpu_id","dev","die","gpc_n","tpc_n","full_tpc","active_tpc","active_sm","full_sm","off","def","rec",
          "off_pos","verdict_raw","verdict_state","unlocked","ss0","ss1","feat_plm","plm_open","plm_total","plm_unread","plm_closed",
          "en_sw","reverse_pass","canary","rebar_ok","secure_boot","gsp_mode","driver","vbios","rtd3","driver_failed"]:
    print(f"{k:16}: {d.get(k)!r}")
print("matrix:")
for r in d["matrix"]:
    print("  ", r)
print("classify:", nvut.classify(d)[:3])

# also test pre-unlock sample parsing by mutating text: simulate old output
old = txt.replace("VERDICT [turing]: UNLOCKED (override values live)", "VERDICT [turing]: NOT_UNLOCKED (FEAT_PLM closed)")
old = old.replace("[PASS] TPC reverse shadow: active_tpcs=24 active_sms=48 (EN_SW_OVERRIDE=0x00000001", "[FAIL] TPC reverse shadow: active_tpcs=20 active_sms=40 (EN_SW_OVERRIDE=0x00000000")
old = old.replace("total: 24/24 TPC active = 48/48 SM", "total: 20/24 TPC active = 40/48 SM")
old = old.replace("  GPC0  [ ON] [ ON] [ ON] [ ON]   4 TPC / 8 SM", "  GPC0  [OFF] [ ON] [ ON] [ ON]   3 TPC / 6 SM")
old = old.replace("  GPC1  [ ON] [ ON] [ ON] [ ON]   4 TPC / 8 SM", "  GPC1  [OFF] [ ON] [ ON] [ ON]   3 TPC / 6 SM")
old = old.replace("  GPC2  [ ON] [ ON] [ ON] [ ON]   4 TPC / 8 SM", "  GPC2  [OFF] [ ON] [ ON] [ ON]   3 TPC / 6 SM")
old = old.replace("  GPC3  [ ON] [ ON] [ ON] [ ON]   4 TPC / 8 SM", "  GPC3  [OFF] [ ON] [ ON] [ ON]   3 TPC / 6 SM")
d2 = nvut.parse_ssdiag(old)
print("--- simulated pre-unlock ---")
print({k: d2.get(k) for k in ["active_tpc","full_tpc","active_sm","full_sm","off","def","off_pos","verdict_state","unlocked","reverse_pass","en_sw","canary"]})
print("classify:", nvut.classify(d2)[:3])
