# NV 开核工具 · nv-uefi-unlocker-ui

> **RTX 20 系（Turing）显卡的免 U 盘核心检查 / 一键开核 / 开机自动解锁 / 一键还原图形界面**

[![Release](https://img.shields.io/badge/release-v1.2.1-brightgreen)](https://github.com/LLyukun/nv-uefi-unlocker-ui/releases/latest)
[![Platform](https://img.shields.io/badge/platform-Windows%2010%2F11%20x64-blue)](#-运行前提)
[![Python](https://img.shields.io/badge/python-3.10%2B-3776ab)](https://www.python.org/)
[![License](https://img.shields.io/badge/license-GPL--2.0-blue)](LICENSE)

![界面预览](docs/screenshot.png)

## ⚠️ 先看这里

- 本工具通过修改显卡驱动注册表、压缩磁盘分区、添加固件启动项来解锁非官方核心，属于**非官方硬件修改**，可能导致稳定性问题或影响保修，**风险自负**。
- 只建议在 **Windows 10 / 11 x64 + UEFI 启动 + GPT 磁盘 + NVIDIA RTX 20 系显卡** 的机器上使用。
- 开核状态是**易失**的（断电/重启后失效），但程序会写入固件启动项，**以后每次开机自动重新解锁**，所以你只需要操作一次。
- 请先完整阅读本说明，尤其是「[免 U 盘是什么原理](#-免-u-盘是怎么做到的)」和「[常见问题](#-常见问题)」。

---

## ✨ 它是什么

[nv-uefi-unlocker](https://github.com/physicsdolphin/nv-uefi-unlocker) 是优秀的开源 UEFI 预驱动解锁工具，传统用法需要制作 U 盘、进固件引导加载器手动操作。本项目是它的 **Windows 图形界面封装**，并补上了完整的一键闭环：

- **查核**：只读调用 `ssdiag` 读取熔丝 / 拓扑，画出每个 GPC × TPC 的 **ON / OFF / DEF / REC** 矩阵，直接告诉你「能不能开核」。
- **免 U 盘一键开核**：不用 U 盘、不用进 BIOS 手动选启动项。点一下「开始开核 →」，程序自动压缩空闲分区建 `NVUEFI` 分区、生成并写入解锁载荷、修改驱动注册表、添加并置顶 `NVUEFI-Unlocker` 固件启动项。
- **开机自动解锁**：以后每次开机，固件引导器会在版本画面 **5 秒倒计时**（按任意键可跳过）后自动执行解锁，然后自动进入 Windows。
- **一键还原 / 回退**：删除固件启动项、恢复显卡驱动注册表、清理解锁器文件，可同时删除 `NVUEFI` 分区并把空间还给原分区。
- **性能定位横幅**：按当前激活的 SM / CUDA 数在同架构 Turing 显卡中线性换算，显示「目前显卡性能约等于 **RTX 2080 SUPER · 100% 状态**」，并给满血度、出厂收益对比与开核后的预计定位。
- **可视化与可追溯**：核心矩阵、PLM 门、解锁判定、驱动模式（GSP / Legacy）、金丝雀状态、ReBAR、RTD3、流水线校验、GPU 实时状态一目了然；支持**复制报告**和**导出完整诊断报告**（含原始 ssdiag 输出）。
- **界面友好**：PySide6 深色主题、自适应窗口、无滚动条、应用图标、日志可折叠；只用替换目录里的 `nv-uefi-unlocker` 文件夹即可跟进上游更新。

## 🧩 功能一览

| 模块 | 说明 |
| --- | --- |
| 一键查核 | 启动后自动只读诊断（约 30~90 秒），不写任何寄存器；随时可「重新检查」 |
| 核心矩阵 | 6 个 GPC × 4 个 TPC（TU102 为 6 个 TPC），逐格显示 ON / OFF / DEF / REC 与每行激活数 |
| 性能定位 | 顶部横幅：约等于哪张卡、百分比、满血度、开核收益；随当前激活核心数动态变化 |
| 免 U 盘开核 | 自动建 2.5 GB FAT32 `NVUEFI` 分区 + `make-usbroot.ps1` 生成载荷（含 `tpc_unlock=all-off`）+ 注册表 + 固件启动项 |
| 开机自动 | `NVUEFI-Unlocker` 启动项置顶于 `fwbootmgr`，5 秒倒计时自动执行后链回 Windows Boot Manager |
| 重新部署 | 已满血时可「重新部署（修复启动项）」，不改当前运行状态，重启后新部署生效 |
| 一键还原 | 删除启动项、恢复注册表、清理文件；可选删除分区并回收空间 |
| 诊断报告 | 复制到剪贴板 / 导出到桌面 `NvUnlockTool_report_*.txt`（含原始输出，UTF-8 BOM） |
| 状态留存 | `C:\ProgramData\NvUnlockTool\state.json` 保存原注册表值与分区信息，重复部署不丢原值 |

## 💡 免 U 盘是怎么做到的

传统 nv-uefi-unlocker 需要 U 盘制作可引导的 EFI 目录，每次开机按快捷键从 U 盘启动。本工具把整套流程搬到了本机硬盘，**完全不需要 U 盘**：

1. **自动建分区**：程序内嵌 PowerShell / diskpart 脚本，自动找一个空闲空间 ≥ 6 GB 的 NTFS 固定分区，从尾部压缩出 **2.5 GB FAT32 分区**，卷标 `NVUEFI`（如果已有可复用的 `NVUEFI` 分区则直接复用，不重复压缩）。
2. **生成并写入载荷**：调用上游 `make-usbroot.ps1 -Family tu10x -NoInstallPrompt -AutoRun 5 -ChainTarget windows`，把 EFI 引导文件、解锁载荷 `v67-tu10x-four-plm.bin` 与 `tx.ini` 写入 `NVUEFI` 分区；`tx.ini` 会写入 `i_know_what_i_am_doing`、`chain_target=\EFI\Microsoft\Boot\bootmgfw.efi` 与 `tpc_unlock = all-off`。
3. **驱动侧准备**：写入 `EnableGpuFirmware=1`（GSP）、`EnableRuntimePowerManagement=0`（关闭 RTD3，防止掉锁/睡眠蓝屏）、`HiberbootEnabled=0`（关闭快速启动）；原始值保存在 `state.json`，方便还原。
4. **固件启动项**：用 `bcdedit` 创建指向 `NVUEFI` 分区的固件启动项 `NVUEFI-Unlocker`，并置顶到 `fwbootmgr` 的 `displayorder`。
5. **每次开机自动跑**：开机时 UEFI 固件直接加载 `NVUEFI` 分区里的解锁器 → 屏幕显示版本画面并倒计时 5 秒（按任意键可中止）→ 自动解锁 TPC 与 SS/Quadro 特性 → 自动链回 Windows Boot Manager 正常进系统。
6. **重启生效**：部署完成点「立即重启」后，进系统再打开本工具，应看到矩阵全绿（如 RTX 2070 SUPER：20 TPC / 40 SM → **24 TPC / 48 SM，3072 CUDA ≈ RTX 2080 SUPER 满血**）。

> 为什么每次开机都要跑？因为解锁写的是易失寄存器/特性覆盖，断电或重启会恢复出厂状态；固件启动项负责每次开机自动重放，所以使用上等同于「永久生效」，但断电不会损坏显卡，随时可用「还原」回到出厂。

## 📥 下载安装（推荐直接用 Release 完整包）

1. 打开 **[Releases · LLyukun/nv-uefi-unlocker-ui](https://github.com/LLyukun/nv-uefi-unlocker-ui/releases/latest)**。
2. 下载 `NvUnlockTool-v1.2.1-win64.zip`（约 40 MB，已包含编译好的 `NvUnlockTool.exe` 与上游 `nv-uefi-unlocker` 全部文件，**开箱即用、无需 U 盘**）。
3. 解压后得到文件夹 `NvUnlockTool\`：
   ```text
   NvUnlockTool\
     ├─ NvUnlockTool.exe        ← 双击运行（会弹 UAC，点「是」）
     ├─ icon.png
     ├─ 使用说明.txt
     └─ nv-uefi-unlocker\       ← 上游解锁器（不要拆开，更新时整体替换这个文件夹即可）
   ```
4. 双击 `NvUnlockTool.exe`，UAC 选「是」。程序无数字签名，若出现 SmartScreen 提示，选择「更多信息 → 仍要运行」。

> 可更新性：以后上游 `nv-uefi-unlocker` 发布新版本时，只需把它解压覆盖到 `NvUnlockTool\nv-uefi-unlocker\`，无需等待本 UI 重新打包（除非 UI 本身更新）。

## 🚀 使用步骤

1. **自动查核**：打开程序后自动运行只读诊断（约 30~90 秒，首次加载探针驱动稍慢），不要关闭程序。
2. **看结论**：
   - 顶部横幅：当前性能定位（约等于哪张卡、多少 %、满血度）。
   - 核心矩阵：哪些 TPC 是 `ON` / `OFF` / `DEF`。
   - 结论卡片：绿色「可以开核」→ 可继续；「已开核 · 满血」→ 已完成；红色「不可开核」→ 按提示排查。
3. **点「开始开核 →」**：确认弹窗里会列出将回收的核心数量与所有更改，点「是，开始开核」。
4. **等待 2~5 分钟**：程序依次执行「准备分区 → 生成载荷 → 写入分区 → 驱动注册表 → 固件启动项」，过程中不要关闭程序或断电。
5. **重启电脑**：部署完成后点「立即重启」。重启时屏幕会出现解锁器版本画面并倒计时 **5 秒**，**请不要按键**，让它自动执行；随后会自动进入 Windows。
6. **验证**：进系统后再次打开本工具，应显示满血；每个 GPC 的 TPC 状态一目了然。
7. **想回退**：点左下角「还原 / 回退」，按提示选择是否同时删除 `NVUEFI` 分区，重启后即恢复出厂状态。

> 提示：点击「展开 ▾」可查看完整运行日志；「复制报告」/「导出报告」会把结论、矩阵、明细、校验、日志（导出还含原始 ssdiag 输出）整理成文本，便于排查问题或反馈 Issue。

## 🖥 运行前提

| 项目 | 要求 |
| --- | --- |
| 系统 | Windows 10 / 11 x64，**UEFI 启动 + GPT 磁盘**（Legacy/BIOS + MBR 不支持） |
| 显卡 | NVIDIA **RTX 20 系**（Turing TU102 / TU104 / TU106）；本 UI 当前仅支持该系列，其他芯片会提示「不在支持范围」且不做任何写入 |
| 驱动 | NVIDIA 官方驱动已正常安装；建议开启 GSP 固件模式（程序会写入 `EnableGpuFirmware=1`） |
| BIOS | **Secure Boot 建议关闭**（加载解锁器需要）；关闭 Windows 快速启动（程序也会处理 `HiberbootEnabled=0`） |
| 磁盘 | 至少有一个 NTFS 固定分区剩余空间 ≥ 6 GB（会压缩出 2.5 GB 的 FAT32 `NVUEFI` 分区） |
| 权限 | 必须以**管理员身份**运行（exe 已内嵌 `requireAdministrator` manifest，自动弹 UAC） |
| 安全软件 | 查核/开核前请**临时退出**腾讯电脑管家、360、ACE 反作弊、`QQPCRTP` 等内核拦截类软件，否则 `ssdiag` 的临时驱动会被拦截并报「驱动加载失败」 |

## ❓ 常见问题

<details>
<summary><b>1. 报「驱动加载失败 / StartService failed win32 31」或「OpenSCManager failed win32 5」</b></summary>

- `win32 5`：没有以管理员身份运行，右键 exe →「以管理员身份运行」。
- `win32 31`：安全软件拦截了 `ssdiag` 的临时内核驱动（`pmxdrv.sys`）。退出电脑管家 / 360 / ACE / `QQPCRTP` / `TAOKernelDriver` / `QQSysMonX64` / `qmbsec` 等（包括托盘右下角），然后点「重新检查」；仍失败就重启一次再试。
</details>

<details>
<summary><b>2. 开核后还能用睡眠（S3）吗？</b></summary>

不建议。TPC 拓扑改变后 S3 睡眠有概率触发 `0x133` 蓝屏。请使用关机、重启或休眠；即使意外蓝屏或断电也没关系，重新开机固件会自动再次解锁。
</details>

<details>
<summary><b>3. 为什么每次开机都有 5 秒版本画面？能跳过吗？</b></summary>

那是解锁器在固件阶段自动执行。按任意键可以中止本次解锁并直接进系统；不按键则 5 秒后自动完成并链回 Windows。不要用「关机再开机」代替「重启」来验证部署，按提示点「立即重启」即可。
</details>

<details>
<summary><b>4. 会不会刷坏 VBIOS / 损坏显卡？</b></summary>

本工具**不刷写 VBIOS**，只回收被熔丝主动屏蔽且没有任何缺陷标记（DEF）的健康 TPC；带 `[DEF]` 缺陷位的核心不会被触碰。但开核属于非官方硬件寄存器修改（改驱动注册表、磁盘分区、固件启动项），仍可能导致稳定性问题或影响保修，风险请自行评估；随时可用「还原」回退。
</details>

<details>
<summary><b>5. 压缩分区会丢数据吗？</b></summary>

程序只对 NTFS 分区尾部未使用的空间做压缩来新建 `NVUEFI`，不会格式化你的数据分区；`state.json` 会记录分区编号，还原时可选删除该分区并扩展回原分区。仍建议重要数据提前备份，并保证分区至少有 6 GB 空闲空间。
</details>

<details>
<summary><b>6. 提示「未找到 nv-uefi-unlocker 文件夹」或组件不完整？</b></summary>

`nv-uefi-unlocker` 文件夹必须与 `NvUnlockTool.exe` 放在同一目录下，且包含 `ssdiag-x86_64-windows-*.exe` 与 `make-usbroot.ps1`。不要单独把 exe 拷走；请直接使用 Release 完整压缩包。
</details>

<details>
<summary><b>7. 支持 RTX 30 / 40 系或 GTX 16 系吗？</b></summary>

当前 UI 只针对 Turing RTX 20 系实现了解锁判定与载荷选择（`-Family tu10x`），其他芯片会明确提示「不在支持范围」且不写入。上游 nv-uefi-unlocker 有更广支持，可关注其后续适配。
</details>

<details>
<summary><b>8. 一键还原后没变化？</b></summary>

还原修改的是启动项、注册表与磁盘文件，**需要重启**后才生效；重启后驱动回到出厂模式（如 40 SM / 未解锁）。
</details>

<details>
<summary><b>9. 部署记录存在哪？会收集我的数据吗？</b></summary>

- 所有数据都在本机：`C:\ProgramData\NvUnlockTool\state.json`（原注册表值、分区信息）。
- 本工具**不联网、不上传任何数据**；只有你主动点击「复制报告」或「导出报告」时才会生成本地文本。
</details>

<details>
<summary><b>10. 唯一显卡直连显示器，解锁时黑屏/闪烁正常吗？</b></summary>

正常。解锁过程中屏幕可能黑屏/闪烁数秒，请勿断电；等待自动进入 Windows 即可。
</details>

## 🛠 从源码运行与构建

### 环境

- Windows 10 / 11 x64
- Python 3.10+（开发环境为 Python 3.13）
- 依赖见 [`requirements.txt`](requirements.txt)：`PySide6-Essentials`、`Pillow`、`pyinstaller`

### 准备上游解锁器

本仓库**只包含 UI 源码**，不包含 `nv-uefi-unlocker` 二进制文件。请从上游仓库获取（或直接解压 Release 完整包里的 `nv-uefi-unlocker` 文件夹）：

- 上游项目：<https://github.com/physicsdolphin/nv-uefi-unlocker>

从源码直接运行时，程序会在 `app/` 同级找 `nv-uefi-unlocker`，因此请把它放到：

```text
app\
  NvUnlockTool.py
  assets\icon.ico
  nv-uefi-unlocker\      ← 放这里（从 Release 包或上游获取）
```

> 想放到别处也可以：运行时 `app_dir()` 以脚本所在目录为基准，所以放在 `app/nv-uefi-unlocker` 即可。

### 运行源码

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt

# 需要管理员权限：右键「Windows PowerShell」→ 以管理员身份运行，然后切到项目目录
.\.venv\Scripts\python.exe app\NvUnlockTool.py
```

### 打包 exe

```powershell
.\.venv\Scripts\pyinstaller.exe -F -w --noconfirm --uac-admin `
  --icon "$PWD\app\assets\icon.ico" `
  --add-data "$PWD\app\assets\icon.ico;assets" `
  --name NvUnlockTool `
  app\NvUnlockTool.py
```

> `--add-data` 请用**绝对路径**，相对路径在不同 PyInstaller 版本下可能解析失败。  
> 打包产物 `dist\NvUnlockTool.exe` 单文件运行；发布时把它放到 `NvUnlockTool\` 目录，旁边放 `icon.png`、`使用说明.txt` 与 `nv-uefi-unlocker\`，压缩成 zip 即可作为 Release 附件。

## 📁 项目结构

```text
nv-uefi-unlocker-ui/
├─ app/
│  ├─ NvUnlockTool.py        # 主程序（单文件 PySide6 GUI + 查核/部署/还原逻辑）
│  └─ assets/
│     └─ icon.ico            # 应用图标（多尺寸，打包进 exe）
├─ docs/
│  ├─ screenshot.png         # 界面预览（README 用）
│  ├─ icon.png               # 图标源图
│  └─ 使用说明.txt           # 随 Release 包分发的详细使用说明
├─ LICENSE                   # GPL-2.0
├─ README.md
├─ requirements.txt
└─ .gitignore
```

## 🗂 版本记录

- **v1.2.1**
  - 界面无滚动条优化：去掉横向滚动区域，默认 1280 宽并随屏幕可用区域自适应；窗口高度随内容自动贴合。
  - 长文本（性能说明、部署状态、明细值、页脚路径等）自动换行，控件不再被右侧截断。
  - 日志展开后同样完整可见；版本号与使用说明同步更新。
- **v1.2.0**
  - 新增开核后「目前显卡性能约等于 XXX 显卡 xx% 状态」顶部横幅（动态按激活核心数计算，并给出收益对比/开核预估）。
  - 新增应用图标（多尺寸 ICO）、诊断报告复制/导出（含原始 ssdiag 输出）、流水线校验、部署状态展示、日志折叠与实时 GPU 状态。
  - 修复重复部署覆盖原始注册表值、`--add-data` 资源路径等问题。

## 🙏 致谢与许可

- 核心解锁能力来自上游开源项目 **[physicsdolphin/nv-uefi-unlocker](https://github.com/physicsdolphin/nv-uefi-unlocker)**（GPL-2.0）。Release 完整包中的 `nv-uefi-unlocker/` 文件保持原样，并保留其 `LICENSE` 与 `SHA256SUMS.txt`。
- 本仓库的 UI 封装代码同样采用 **[GNU General Public License v2.0](LICENSE)** 开源。
- 本项目与 NVIDIA 无任何关联；GeForce、RTX 等商标归 NVIDIA Corporation 所有。

## ⚖️ 免责声明

本项目仅供**学习、研究与个人使用**。解锁显卡屏蔽核心属于非官方硬件/固件修改，可能违反硬件厂商的使用条款、影响保修，并可能带来系统不稳定、睡眠蓝屏、数据或硬件风险；使用本工具即表示你已了解并**自行承担全部风险**。作者不对任何直接或间接损失负责。如果你不确定风险，请不要使用。
