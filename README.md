# NV 开核工具 · nv-uefi-unlocker-ui

> **GTX 16 / RTX 20 / RTX 30 / RTX 40 系显卡的免 U 盘核心检查 / 一键开核 / 开机自动解锁 / 一键还原图形界面**

[![Release](https://img.shields.io/badge/release-v1.4.1-brightgreen)](https://github.com/LLyukun/nv-uefi-unlocker-ui/releases/latest)
[![Platform](https://img.shields.io/badge/platform-Windows%2010%2F11%20x64-blue)](#-运行前提)
[![Python](https://img.shields.io/badge/python-3.10%2B-3776ab)](https://www.python.org/)
[![License](https://img.shields.io/badge/license-GPL--2.0-blue)](LICENSE)

![界面预览](docs/screenshot.png)

## ⚠️ 先看这里

- 本工具通过修改显卡驱动注册表、压缩磁盘分区、添加固件启动项来解锁非官方核心，属于**非官方硬件修改**，可能导致稳定性问题或影响保修，**风险自负**。
- 只建议在 **Windows 10 / 11 x64 + UEFI 启动 + GPT 磁盘** 的机器上使用，支持显卡：
  - **GTX 16 系**（Turing TU116 / TU117）
  - **RTX 20 系**（Turing TU102 / TU104 / TU106）
  - **RTX 30 系**（Ampere GA102 / GA103 / GA104 / GA106 / GA107，含笔记本与台式）
  - **RTX 40 系**（Ada AD102 / AD103 / AD104 / AD106 / AD107，含笔记本与台式）
  - 不支持：Pascal 及更早、GA100（A100 等）、RTX 50 系（Blackwell）；界面会提示「不在支持范围」且不做任何写入。
- 开核状态是**易失**的（断电/重启后失效），但程序会写入固件启动项并注册开机自检任务（一次性触发），**以后每次开机自动重新解锁**，所以你只需要操作一次。
- **各系列能力不同**：GTX 16 / RTX 20（Turing）可回收被屏蔽的 TPC **增加核心数**；RTX 30 / RTX 40 默认固件路线只解锁 **SS / Quadro 特性（Tensor 等性能路径）**，**不回收 TPC 核心**（核心数不变）。详见下方「[各系列能解锁什么](#-各系列能解锁什么)」。
- 请先完整阅读本说明，尤其是「[免 U 盘是什么原理](#-免-u-盘是怎么做到的)」和「[常见问题](#-常见问题)」。

---

## ✨ 它是什么

[nv-uefi-unlocker](https://github.com/physicsdolphin/nv-uefi-unlocker) 是优秀的开源 UEFI 预驱动解锁工具，传统用法需要制作 U 盘、进固件引导加载器手动操作。本项目是它的 **Windows 图形界面封装**，并补上了完整的一键闭环：

- **查核**：只读调用 `ssdiag` 读取熔丝 / 拓扑，按芯片真实布局画出 GPC × TPC 的 **ON / OFF / REC / DEF** 矩阵，直接告诉你「能不能开核」。OFF 分三态标注：Turing 健康 OFF 显示 `OFF·可开核`（琥珀色实线，开核会点亮）；RTX 30 / 40 的 `OFF·不可开核`（暗琥珀色虚线，出厂屏蔽、本家族不回收 TPC）；映射不可读行的 `OFF·不可开核`（灰蓝虚线）。
- **免 U 盘一键开核**：不用 U 盘、不用进 BIOS 手动选启动项。点一下「开始开核 →」，程序自动压缩空闲分区建 `NVUEFI` 分区、生成并写入**全家族解锁载荷**（GTX 16 / RTX 20 / 30 / 40 通用）、修改驱动注册表、添加 `NVUEFI-Unlocker` 固件启动项（惰性项，不抢默认启动位）并注册开机自检任务。
- **开机自动解锁**：以后每次开机，先由系统标记的一次性 `BootNext` 让固件进入解锁器，在版本画面 **5 秒倒计时**（按任意键可跳过）后自动执行解锁，然后自动进入 Windows。解锁器不再被置顶：即使某次链载失败，下一次启动也会直接进入 Windows，**不会无限重启**（v1.3.7）。
- **一键还原 / 回退**：删除固件启动项与开机自检任务、恢复显卡驱动注册表、清理解锁器文件，可同时删除 `NVUEFI` 分区并把空间还给原分区。
- **性能定位横幅**：按当前激活的 SM / CUDA 数在同架构参考卡中线性换算（Turing 每 SM 64 CUDA，Ampere / Ada 每 SM 128 CUDA），显示「目前显卡性能约等于 **RTX 3070 · 100% 状态**」，并给满血度、出厂收益对比与开核后的预计定位。
- **可视化与可追溯**：核心矩阵、解锁判定、驱动模式（GSP / Legacy / 驱动默认）、金丝雀状态、ReBAR、RTD3、流水线校验、GPU 实时状态一目了然；支持**复制报告**、**导出完整诊断报告**（含原始 ssdiag 输出）与**一键导出诊断包**（zip：报告 + 原始 `bcdedit` 输出 + 部署记录 + 磁盘卷 + `loader.log`）。
- **软件内更新（v1.4.0）**：启动后自动静默检查新版本，右侧「关注作者」卡片里的「检查更新」一键下载（Gitee 优先、GitHub 备用）→ 校验 SHA-256 → 解压覆盖 → 自动重启到新版本，不再需要手动下载 zip。最新 Release 说明写明 `最低支持版本` / `弃用版本` 时，旧版启动后会变红 `⛔ 已停用` 并强制更新（不能关闭继续用旧版）。
- **作者与关注（v1.4.1）**：标题旁「作者 LLyukun」徽章、任务栏标题 / 诊断报告 / 打赏弹窗均显示作者；主窗口右侧常驻「关注作者 LLyukun」卡片：抖音号二维码直接贴出（无需点击）、GitHub / Gitee 主页按钮、`联系作者`（弹出作者微信二维码）、`检查更新` 与高亮金色 `♥ 打赏作者` 按钮。
- **界面友好**：PySide6 深色主题、自适应窗口、无滚动条（最大 12 行 GPC 矩阵也自动压缩行高适配 1080p）、应用图标、日志可折叠；只用替换目录里的 `nv-uefi-unlocker` 文件夹即可跟进上游更新。

## 🧩 各系列能解锁什么

| 系列 | 架构 / 芯片 | SS / Quadro 特性 | TPC 核心回收（增加 SM / CUDA） |
| --- | --- | --- | --- |
| GTX 16 系 | Turing · TU116 / TU117 | 支持 | **支持**（`tpc_unlock = all-off`，GTX 16 使用 `v67-tu11x-four-plm.bin`） |
| RTX 20 系 | Turing · TU102 / TU104 / TU106 | 支持 | **支持**（`tpc_unlock = all-off`；整组关闭的 GPC 行同时写 `gpc_unlock = all-off`） |
| RTX 30 系 | Ampere · GA102 / 103 / 104 / 106 / 107 | 支持 | 默认固件路线不回收；GA102 拒绝 `all-off`，需实验性定制载荷，本工具不启用 |
| RTX 40 系 | Ada · AD102 / 103 / 104 / 106 / 107 | 支持 | 默认固件路线不回收；需系统内实验路线（`ssdiag --ovr-race`），不在默认流程内 |

> 结论：**GTX 16 / RTX 20** 既解锁特性也能「开核」增加核心数；**RTX 30 / RTX 40** 只解锁 SS / Quadro 特性（Tensor 等性能路径），核心数保持出厂值。界面结论、确认弹窗与报告都会如实写出这一点，不做夸大。

## 🧩 功能一览

| 模块 | 说明 |
| --- | --- |
| 一键查核 | 启动后自动只读诊断（约 30~90 秒），不写任何寄存器；随时可「重新检查」 |
| 核心矩阵 | 按芯片布局显示 3~12 个 GPC、每 GPC 4~6 TPC（AD103 为 6/6/6/4/6/6/6 混合宽度），逐格显示 ON / OFF·可开核 / OFF·不可开核 / REC / DEF / 整组 GPC 关闭，以及每行激活数与附注图例 |
| 性能定位 | 顶部横幅：约等于哪张卡、百分比、满血度、开核收益；随当前激活核心数动态变化，按架构分别换算 |
| 免 U 盘开核 | 自动建 512 MB FAT32 `NVUEFI` 分区 + `make-usbroot.ps1 -Family all` 生成全家族载荷 + 按家族改注册表 + 固件启动项 + 开机自检任务 |
| 开机自动 | `NVUEFI-Unlocker` 作为惰性项留在 `fwbootmgr` 启动顺序末尾；每次进入 Windows 后由开机自检任务写入一次性 `BootNext`（`bootsequence`），5 秒倒计时解锁后链回 Windows Boot Manager；失败只影响一次启动 |
| 重新部署 | 已满血 / 已解锁时可「重新部署（修复启动项）」，不改当前运行状态，重启后新部署生效 |
| 一键还原 | 删除启动项与开机自检任务、清除一次性 `BootNext`、恢复注册表（按 `state.json` 备份的原值）、清理文件；可选删除分区并回收空间 |
| 启动模式 | 窗口右上角小徽章直接显示本机启动模式：`UEFI` / `Legacy（传统）` / `UEFI（启动顺序不可读）` / `UEFI（固件读取失败）` / `未知`；悬停看探测详情与处理建议，运行日志与诊断报告同步记录 |
| 诊断报告 | 复制到剪贴板 / 导出到桌面 `NvUnlockTool_report_*.txt`（含原始输出，UTF-8 BOM）；「导出诊断包」生成 `NvUnlockTool_diag_*.zip`（报告、原始 `bcdedit` 输出、`state.json`、计划任务、主板/BIOS、磁盘卷、NVUEFI 文件清单与 `loader.log`） |
| 软件内更新 | 右侧「关注作者」卡片里的「检查更新」按钮（启动后自动静默检查一次，发现新版本时变蓝显示 `↑ 发现新版 v1.x.y`）；弹窗看更新说明 → 一键下载（Gitee 优先、GitHub 备用）→ 校验 SHA-256 → 解压 → 自动退出并由后台脚本覆盖程序目录、重启新版本；可取消下载；`NVTOOL_NO_UPDATE_CHECK=1` 可关闭自动检查 |
| 作者信息 | 窗口左上角标题旁蓝色徽章 `作者 LLyukun`；任务栏标题 `NV 开核工具 v1.4.1 · 作者 LLyukun`、诊断报告与诊断包抬头、打赏弹窗均显示作者 |
| 关注作者 | 右侧常驻「关注作者 LLyukun」卡片：抖音号二维码直接展示（抖音号：LLyukun，扫码关注，无需点击）；`GitHub 主页` / `Gitee 主页` 按钮用默认浏览器打开作者主页 |
| 联系作者 | 右侧卡片青蓝色 `联系作者` 按钮：点开弹出作者微信二维码弹窗（`assets/wechat_qr.png` 随 exe 打包），扫码添加作者微信 |
| 打赏作者 | 右侧卡片底部高亮金色按钮 `♥ 打赏作者`（亮黄→橙渐变、14px 粗体、浅黄描边，悬停提亮），点开是作者微信收款码小弹窗（金额随意、完全自愿，不影响任何功能） |
| 状态留存 | `C:\ProgramData\NvUnlockTool\state.json` 保存原注册表值与分区信息，重复部署不丢原值 |

## 💡 免 U 盘是怎么做到的

传统 nv-uefi-unlocker 需要 U 盘制作可引导的 EFI 目录，每次开机按快捷键从 U 盘启动。本工具把整套流程搬到了本机硬盘，**完全不需要 U 盘**：

1. **自动建分区**：程序内嵌 PowerShell 脚本，自动找一个空闲空间 ≥ 1 GB 的 NTFS 固定分区，从尾部压缩出 **512 MB FAT32 分区**（载荷仅约 70 MB），卷标 `NVUEFI`（如果已有可复用的 `NVUEFI` 分区则直接复用，不重复压缩）。
2. **生成并写入全家族载荷**：调用上游 `make-usbroot.ps1 -Family all -NoInstallPrompt -AutoRun 5 -ChainTarget windows`，一次生成 GTX 16 / RTX 20 / 30 / 40 四代资产（约 32 个文件、70 MB，含 `booter_load_*`、`fwimage_*`、`gsp_boot_*`、`v67-*-four-plm.bin`、`scrubber_ad10x.bin`、`sec2_bl_tu11x.bin` 等）。同一块 `NVUEFI` 分区可在任意一代显卡上使用，loader 会按当前显卡家族自动挑选资产。Release 包已在 `nv-uefi-unlocker\inputs\` 随附上游固定哈希的离线输入（NVIDIA 内核模块源码包 25 MB + `gsp_rm_boot_dbg.bin`），`make-usbroot` 校验 SHA-256 后直接使用，**部署全程无需联网**（约 20 秒生成完毕）；日志会实时流式输出生成进度。
3. **按家族微调 `tx.ini` 与注册表**：
   - **GTX 16 / RTX 20（Turing）**：`tx.ini` 追加 `tpc_unlock = all-off`（存在整组关闭的 GPC 行时再追加 `gpc_unlock = all-off`）；注册表写入 `EnableGpuFirmware=1`（GSP）、`EnableRuntimePowerManagement=0`（关闭 RTD3，防止掉锁/睡眠蓝屏）、`HiberbootEnabled=0`（关闭快速启动）。
   - **RTX 30 / RTX 40**：**不写** `tpc_unlock` / `gpc_unlock`，**不强制**改 `EnableGpuFirmware`（保持驱动默认），只关 RTD3 与快速启动。
   - 原始值全部保存在 `state.json`，方便还原。
4. **固件启动项（一次性触发，v1.3.7）**：用 `bcdedit` 创建指向 `NVUEFI` 分区的固件启动项 `NVUEFI-Unlocker`，但只作为**惰性项追加到 `fwbootmgr` 的 `displayorder` 末尾**（不再置顶）；同时注册开机自检计划任务 `NvUnlockTool-RearmBootNext`（SYSTEM，开机触发），它执行 `rearm_bootnext.cmd` 把**下一次**启动标记为一次性进入解锁器（`bcdedit /set {fwbootmgr} bootsequence <GUID>`，等价 `efibootmgr --bootnext`）。部署完成时也会立即写入一次 `BootNext`，让这次重启先跑解锁器。
5. **每次开机自动跑，且失败不会循环**：开机时固件因 `BootNext` 加载 `NVUEFI` 分区里的解锁器 → 屏幕显示版本画面并倒计时 5 秒（按任意键可中止）→ 自动执行解锁 → 自动链回 Windows Boot Manager 正常进系统。`BootNext` 被固件消费后自动清除：即使某次解锁器/链载失败导致复位或报错，**下一次启动也会直接按默认顺序进入 Windows Boot Manager**，最坏只丢一次解锁；进入 Windows 后自检任务再重新标记下一次。
   > 为什么不再置顶？旧版把 `NVUEFI-Unlocker` 放在启动顺序第 1 位，任何一次链载失败都会变成“开机→解锁器→失败→重启→解锁器”的死循环（多 ESP/残留旧 ESP 链错 `bootmgfw.efi`、MSI/AMI 的 `\BCD` 0xc0000034、事务后 GOP 重建阶段固件复位、winload 0xc000009a 等，详见 FAQ 14）。
6. **重启生效**：部署完成点「立即重启」后，进系统再打开本工具：
   - GTX 16 / RTX 20：应看到矩阵原本关闭的健康 TPC 变为绿色 ON（如 RTX 2070 SUPER：20 TPC / 40 SM → **24 TPC / 48 SM，3072 CUDA ≈ RTX 2080 SUPER 满血**；GTX 1660 SUPER：11/12 TPC → 12/12 TPC、22 → 24 SM）；
   - RTX 30 / RTX 40：矩阵与核心数不变，VERDICT 变为 `UNLOCKED`、SS 覆盖值生效，结论「已解锁 · 特性生效」。

> 为什么每次开机都要跑？因为解锁写的是易失寄存器/特性覆盖，断电或重启会恢复出厂状态；一次性 `BootNext` + 开机自检任务负责每次开机自动重放（等价上游的“每次引导重放”），所以使用上等同于「永久生效」，但断电不会损坏显卡，随时可用「还原」回到出厂。

## 📥 下载安装（推荐直接用 Release 完整包）

1. 打开 **[Releases · LLyukun/nv-uefi-unlocker-ui](https://github.com/LLyukun/nv-uefi-unlocker-ui/releases/latest)**。
2. 下载 `NvUnlockTool-v1.4.1-win64.zip`（约 67 MB，已包含编译好的 `NvUnlockTool.exe`、上游 `nv-uefi-unlocker` 全部文件及其 `inputs\` 离线输入，**开箱即用、无需 U 盘、部署无需联网**）。从 **v1.4.0** 起支持**软件内更新**：以后作者发布新版本，直接在软件右侧卡片点「检查更新」更新即可（v1.3.10 及更早版本没有此功能，需手动下载一次 v1.4.0 或更新版本）。
3. 解压后得到文件夹 `NvUnlockTool\`：
   ```text
   NvUnlockTool\
     ├─ NvUnlockTool.exe        ← 双击运行（会弹 UAC，点「是」）
     ├─ icon.png
     ├─ 使用说明.txt
     └─ nv-uefi-unlocker\       ← 上游解锁器（不要拆开，更新时整体替换这个文件夹即可）
        └─ inputs\              ← 离线输入（内核模块源码包 + gsp_rm_boot_dbg.bin）
   ```
4. 双击 `NvUnlockTool.exe`，UAC 选「是」。程序无数字签名，若出现 SmartScreen 提示，选择「更多信息 → 仍要运行」。

> 可更新性：程序本体的新版本从 v1.4.0 起支持**软件内更新**（右侧卡片「检查更新」，启动后自动静默检查一次）；上游 `nv-uefi-unlocker` 有更新时，也可把它解压覆盖到 `NvUnlockTool\nv-uefi-unlocker\`，无需等待本 UI 重新打包（除非 UI 本身更新）。

## 🚀 使用步骤

1. **自动查核**：打开程序后自动运行只读诊断（约 30~90 秒，首次加载探针驱动稍慢），不要关闭程序。
2. **看结论**：
   - 顶部横幅：当前性能定位（约等于哪张卡、多少 %、满血度）。
   - 核心矩阵：哪些 TPC 是 `ON` / `OFF` / `DEF` / `REC`，是否有整组 GPC 关闭。
   - 结论卡片：蓝色「可以开核」→ 可继续；绿色「已开核 · 满血 / 已解锁 · 特性生效」→ 已完成；红色「不在支持范围 / 无法读取」→ 按提示排查。
3. **点「开始开核 →」**：确认弹窗里会按你的显卡系列列出将执行的操作（Turing 会列出将回收的 TPC 位置；RTX 30 / 40 会明确提示只解锁 SS / Quadro 特性、核心数不变），点「是，开始开核」。
4. **等待约 1~3 分钟**：程序依次执行「准备分区 → 生成全家族载荷 → 写入分区 → 驱动注册表 → 固件启动项与一次性触发任务」，过程中不要关闭程序或断电（v1.3.4 起生成载荷阶段日志实时滚动输出，离线输入就绪后约 20 秒完成）。
5. **重启电脑**：部署完成后点「立即重启」。重启时屏幕会出现解锁器版本画面并倒计时 **5 秒**，**请不要按键**，让它自动执行；随后会自动进入 Windows。若这一次没能进入系统（卡住/报错/自动重启），长按电源键关机再开机即可：一次性触发已被消耗，下一次会直接进入 Windows，不会反复重启（v1.3.7）。
6. **验证**：进系统后再次打开本工具，查看矩阵与结论徽章；每个 GPC 的 TPC 状态一目了然。
7. **想回退**：点左下角「还原 / 回退」，按提示选择是否同时删除 `NVUEFI` 分区（会同时删除开机自检任务与一次性启动标记），重启后即恢复出厂状态。

> 提示：点击「展开 ▾」可查看完整运行日志；「复制报告」/「导出报告」会把结论、矩阵、明细、校验、日志（导出还含原始 ssdiag 输出）整理成文本；「导出诊断包」会额外打包原始 `bcdedit {fwbootmgr}` 输出、部署记录、磁盘卷与 `loader.log`，排查时直接把生成的 zip 发给作者即可。

## 🖥 运行前提

| 项目 | 要求 |
| --- | --- |
| 系统 | Windows 10 / 11 x64，**UEFI 启动 + GPT 磁盘**（Legacy/BIOS + MBR 不支持） |
| 显卡 | **GTX 16 系**（TU116/TU117）、**RTX 20 系**（TU102/TU104/TU106）、**RTX 30 系**（GA102/GA103/GA104/GA106/GA107）、**RTX 40 系**（AD102/AD103/AD104/AD106/AD107）；其他芯片提示「不在支持范围」且不做任何写入 |
| 驱动 | NVIDIA 官方驱动已正常安装（GTX 16 / RTX 20 需 GSP 模式，程序会写入 `EnableGpuFirmware=1`；RTX 30 / 40 保持驱动默认） |
| BIOS | **Secure Boot 必须关闭**（加载未签名解锁器需要；程序在开启时会弹窗拦截并引导去 BIOS 关闭）；关闭 Windows 快速启动（程序也会处理 `HiberbootEnabled=0`） |
| 磁盘 | 至少有一个 NTFS 固定分区剩余空间 ≥ 1 GB 且可压缩（会压缩出 512 MB 的 FAT32 `NVUEFI` 分区） |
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

本工具**不刷写 VBIOS**。GTX 16 / RTX 20 只回收被熔丝主动屏蔽且没有任何缺陷标记（DEF）的健康 TPC，带 `[DEF]` 缺陷位的核心不会被触碰；RTX 30 / RTX 40 默认流程只解锁 SS / Quadro 特性，不改核心数、不触碰被关闭的 TPC。但开核属于非官方硬件寄存器修改（改驱动注册表、磁盘分区、固件启动项），仍可能导致稳定性问题或影响保修，风险请自行评估；随时可用「还原」回退。
</details>

<details>
<summary><b>5. 压缩分区会丢数据吗？</b></summary>

程序只对 NTFS 分区尾部未使用的空间做压缩来新建 `NVUEFI`，不会格式化你的数据分区；`state.json` 会记录分区编号，还原时可选删除该分区并扩展回原分区。仍建议重要数据提前备份，并保证分区至少有 1 GB 空闲空间。

若提示 `创建 NVUEFI 分区失败（NOSPACE）`，报错里会列出各盘 `free=…GB`：把任意一个 NTFS 分区腾出 ≥ 1 GB 即可（清空回收站、临时文件、`powercfg /h off` 关闭休眠释放 `hiberfil.sys`）。工具只需要 512 MB 分区，不再像 v1.3.0 那样要求 6 GB。

若报错是 `no volumes with drive letters` 或 `volume enumeration failed`，说明该机器上 PowerShell 的存储模块（`Get-Volume` / `Get-Partition`）异常返回空，**不是磁盘没空间**。v1.3.2 起改用 WMI `Win32_LogicalDisk` 枚举卷，并自动退回系统自带 `diskpart` 完成压缩、新建、格式化与分配盘符，不依赖 PowerShell 存储模块。

若报错是 `C: NTFS free=0.00GB size=0.0GB`（某些笔记本上 WMI 的 `Size` / `FreeSpace` 读成 0），v1.3.3 起容量改由 `.NET DriveInfo` 优先并合并 `Win32_Volume`、`Win32_LogicalDisk`、`Get-PSDrive` 多路来源取最大有效值；即使全都读不到也会直接对 NTFS 卷与 C~L 盘符依次 `diskpart` 尝试压缩 512 MB → 新建 → 快速格式化 FAT32 → 分配盘符，并以「新盘符可写」作为成功判据；复用已有 `NVUEFI` 分区时还识别根目录含 `EFI\BOOT\BOOTX64.EFI` 的小 FAT32 卷。

**v1.3.7 起继续加固「临时启动分区（NVUEFI）建不出来」**：

- 候选门槛从「空闲 > 768 MB」放宽到「> 208 MB」，只剩几百 MB 的 NTFS 分区也会真正尝试；分区尺寸不再固定 512 MB，按 **512 → 448 → 384 → 320 → 256 → 192 MB** 阶梯自动降级（最小 192 MB，载荷约 70 MB）；Storage 方式先用 `Get-PartitionSupportedSize` 实算可压缩量再决定尺寸。
- 每个盘失败后清理半成品分区并把空间扩回原分区（不留垃圾、不重复尝试过期状态）；`diskpart` 新建后最多等 8 秒盘符挂载，必要时用 `Win32_Volume.AddMountPoint` 兜底；新卷盘符晚到还会再重试最多 6 秒。
- 复用范围扩大：卷标以 `NVUEFI` 开头的 FAT32 卷直接复用；卷标为 `NVUEFI` 但文件系统不是 FAT32（上次格式化中断的遗留卷）会就地重新格式化后复用。
- 失败按 DETAIL 关键字归类为可操作建议：BitLocker / MBR 已满 4 个主分区 / 没有空盘符 / 只读写保护 / VDS 服务异常 / 权限或被安全软件拦截 / 动态磁盘·存储池·RAID / 分区对齐·参数错误 / 空间不足；并附**手动兜底**步骤（磁盘管理压缩 512 MB → 新建 FAT32、卷标 `NVUEFI` → 回来点「重新部署（修复启动项）」即自动复用）。脚本总时长预算 240 秒（防止多候选耗尽外层超时），外层超时 10 分钟并转为中文提示。
- `make-usbroot.ps1` 生成载荷失败 / 超时也按最后输出给出排查建议（网络下载、权限拦截、驱动、磁盘空间、脚本策略）。
- 新增 `tests/test_partition.py`：脚本能力静态检查、PowerShell 语法解析（`Parser::ParseFile`）、失败归类断言、`DeployWorker` 第 1/2 步报错路径。

**v1.3.8 起修复「复制解锁器到 NVUEFI 分区时 `No space left on device`（Errno 28）」**：

- **不再误复用 ESP / 其它启动盘**：带盘符的 EFI 系统分区（ESP，通常仅 100~300 MB）或别的 UEFI 启动盘根目录也有 `\EFI\BOOT\BOOTX64.EFI`，旧版只凭这个文件就把它们当 NVUEFI 卷复用，写 ~70 MB 载荷时直接写满。现在复用要求「卷标 `NVUEFI` 或卷上有本工具标记 `tx.ini` / `nvuu-stick.json`」且**不是 ESP**（`Get-Partition` 的 `Type=System` / GPT 类型 GUID `c12a7328-…` / `Win32_DiskPartition.Type` 任一命中即排除）；新建卷也会用 `Test-PartReady` 验证卷标必须为 `NVUEFI` 才写入，盘符分配失败时不会误写别的卷。
- **复用后在复制新载荷前自动清理**：`clean_stick_dir` 先删掉本工具自己写过的旧载荷（`EFI` 目录、`*.bin`、`tx.ini`、`gsp-gate.txt`、`nvuu-stick.json` 等，其它文件不动），腾出空间；放在第 4 步复制前一刻才清，第 2/3 步生成载荷失败不会提前破坏旧部署；PS 端同时回报 `VOL_MB` / `FREE_MB`。
- **旧的小分区自动替换**：复用的 `NVUEFI` 卷容量 `< 192 MB`（旧版遗留的小卷）时，先自动删除该卷（`PS_REMOVE_PARTITION`，会扩回前一分区），再新建 512 MB 分区；失败给出「磁盘管理 → 删除卷 → 重新部署」的手动步骤。
- **复制前空间预检 + 写满中文报错**：按 usbroot 实际字节数（+6 MB 余量）对比 `shutil.disk_usage`，不足时直接提示「分区空间不足（NO SPACE）」并区分「卷本身太小 / 剩余不足」给出处理步骤；复制途中 `OSError` errno 28 / winerror 112 也转成中文（含写到第几个文件），不再是裸 `[Errno 28]`。
- 新增 `tests/test_partition.py` 第 6 节：ESP 保护/清理/容量字段静态断言、小卷自动删卷替换的调用序列、复制前空间拦截、途中写满报错断言。
</details>

<details>
<summary><b>6. 提示「未找到 nv-uefi-unlocker 文件夹」或组件不完整？</b></summary>

`nv-uefi-unlocker` 文件夹必须与 `NvUnlockTool.exe` 放在同一目录下，且包含 `ssdiag-x86_64-windows-*.exe` 与 `make-usbroot.ps1`。不要单独把 exe 拷走；请直接使用 Release 完整压缩包。
</details>

<details>
<summary><b>7. 支持 RTX 30 / 40 系或 GTX 16 系吗？</b></summary>

v1.3.0 起支持全部四个系列。差异在于：**GTX 16 / RTX 20（Turing）** 可回收被屏蔽的健康 TPC 来增加核心数，并解锁 SS / Quadro 特性；**RTX 30（Ampere）/ RTX 40（Ada）** 默认固件路线只解锁 SS / Quadro 特性，不回收 TPC 核心（GA102 需实验性定制载荷，Ada 需系统内 `ssdiag --ovr-race` 生态路线，均不在本工具默认流程内）。程序会按你的显卡芯片自动选择对应家族参数。
</details>

<details>
<summary><b>8. 一键还原后没变化？</b></summary>

还原修改的是启动项、注册表与磁盘文件，**需要重启**后才生效；重启后驱动回到出厂模式（未解锁）。
</details>

<details>
<summary><b>9. 部署记录存在哪？会收集我的数据吗？</b></summary>

- 所有数据都在本机：`C:\ProgramData\NvUnlockTool\state.json`（原注册表值、分区信息、家族参数）。
- 本工具**不上传任何数据**。仅两处会联网：①「检查更新 / 软件内更新」访问 Gitee / GitHub 的公开 Release 接口（启动后自动静默检查一次，可用环境变量 `NVTOOL_NO_UPDATE_CHECK=1` 关闭）并下载更新包，不发送本机任何信息；② 旧版或 `inputs` 被删时 `make-usbroot` 需联网下载 NVIDIA 内核模块源码包（Release 包已随附离线输入，正常部署全程不联网）。只有你主动点击「复制报告」「导出报告」或「导出诊断包」时才会在本地生成文本 / zip（诊断包含显卡与主板型号、Windows 版本、磁盘卷与启动配置输出，不含密码，仅在你发给作者时才离开本机）。
</details>

<details>
<summary><b>10. 唯一显卡直连显示器，解锁时黑屏/闪烁正常吗？</b></summary>

正常。解锁过程中屏幕可能黑屏/闪烁数秒，请勿断电；等待自动进入 Windows 即可。
</details>

<details>
<summary><b>11. 部署完成、重启后仍显示「未开核」？（v1.3.5 起自动诊断）</b></summary>

重新打开本程序（会自动检查一次，或点「重新检查」），程序会读取 UEFI 固件启动顺序与一次性触发状态（`NVUEFI-Unlocker` 位置、开机自检任务 `NvUnlockTool-RearmBootNext` 是否就绪）以及 `NVUEFI` 分区根目录的 `loader.log`（解锁器每次开机覆盖写入），在结论卡片下方给出 ⚠ 提示，并在运行日志打印「开机解锁诊断」（导出报告含 `[开机解锁诊断]` 段）：

- **NVUEFI 分区上没有 `loader.log`** → 重启时解锁器根本没有被执行（显卡上没有任何写入）。确认重启时是否出现 5 秒倒计时画面；若提示开机自检任务缺失/被禁用，点「开始开核 →」/「重新部署（修复启动项）」重建启动项、重装任务并重新标记一次性触发；并检查 Secure Boot 已关闭、BIOS 启动顺序未被厂商快捷启动跳过。
- **`loader.log` 判定解锁未作用到本卡 / 跳过本卡 / 倒计时被按键中止** → 解锁器执行了但没生效。重启时不要在倒计时内按键；若提示跳过本卡，请重新部署（重新生成全家族载荷）；把 `X:\loader.log` 发给作者可进一步分析。
- **`loader.log` 判定 `unlock=true`，但进入 Windows 后仍未生效** → 解锁成功但进系统后被平台复位/掉电清掉（睡眠、快速启动、驱动重载、独显省电等）。请用「关机再开机 / 重启」冷启动，不要用睡眠。
- `loader.log` 早于部署时间，说明部署后的那次重启并没有运行解锁器（按第一条处理）。
- **v1.3.7 起还会判断 `loader.log` 是不是本次开机写的**：之前那次开机跑过解锁器、本次开机没跑（例如重启太快，开机约 15 秒后才执行的自检任务还没重新写好下一次 `BootNext`）会单独提示；刚部署还没重启时会提示「已部署，尚未重启」。
- **固件不执行一次性 `BootNext`**：启动项与自检任务都正常、但部署后解锁器从未运行 → 提示一键改用**兼容模式**（把 `NVUEFI-Unlocker` 放回启动顺序第 1 位，每次开机先运行解锁器再进入 Windows；状态栏标注「兼容模式（一次性 BootNext 未生效，置顶启动）」）。点「开始开核 →」/「重新部署（修复启动项）」时自动切换并保持兼容模式，不会切回不生效的 `BootNext`。
- **固件启动顺序读取失败（v1.3.9）**：`bcdedit /enum {fwbootmgr}` 返回成功但读不到 `displayorder` → 结论卡片直接写「固件启动顺序读取失败（未解析到 displayorder）」，指向第三方引导接管（rEFInd / OpenCore / Clover / GRUB）、主板锁定启动顺序（Boot Order Lock）、Fast Boot、BIOS 重置或固件变量异常，并提示点「导出诊断包」；不再一律归咎于 Secure Boot。部署前也会直接中止并给出上述排查步骤。注：v1.3.10 修复了 `displayorder` 里 Windows Boot Manager 显示为别名 `{bootmgr}` 时被误判成「为空」的问题。
- **只解锁了 SS / Quadro、TPC 没点亮**：`VERDICT=UNLOCKED` 但健康 TPC 仍关闭时，结论卡片会写「部分生效」，说明 `tpc_unlock` 阶段没在这张卡上生效，可重新部署重写载荷并把 `loader.log` 发给作者。

> RTX 2050 Laptop（GA107）等机型实测：首次重启若未出现解锁器画面会显示未开核，重启出现 5 秒倒计时画面后即 `UNLOCKED`（8/10 TPC = 16/20 SM）。
</details>

<details>
<summary><b>12. 已开核（UNLOCKED）但矩阵里还有 OFF 格，是不是没开全？（v1.3.9 起统一为 可开核 / 不可开核）</b></summary>

不是。矩阵的 ON / OFF 读的是硬件熔丝层「这个 TPC 物理上是否使能」，`UNLOCKED` 判定的是 SS / Quadro 特性覆盖（FEAT 覆盖）是否生效，两者不是同一层。OFF 分三态，文案在 v1.3.9 起统一为「可开核 / 不可开核」：

| 显示 | 样式 | 适用 | 含义 |
| --- | --- | --- | --- |
| `OFF·可开核` | 琥珀色实线 | GTX 16 / RTX 20（Turing） | 被熔丝关闭但健康，开核由 `tpc_unlock = all-off` 点亮（整组 GPC 行另加 `gpc_unlock = all-off`） |
| `OFF·不可开核` | 暗琥珀色虚线 | RTX 30 / 40（Ampere / Ada，含 RTX 2050 等 GA107） | 出厂熔丝屏蔽，默认固件路线不回收 TPC，核心数保持出厂规格 |
| `OFF·不可开核` | 灰蓝虚线 | DEF/CP 映射不可读的行 | 无法判定是否健康，同样归为不可开核 |

- 例：GTX 1660 SUPER（TU116）满 die 24 SM 中屏蔽 1 个 TPC（GPC2.TPC0）→ 11/12 TPC = 22/24 SM，标注 `OFF·可开核`，开核后 12/12 = 24 SM（约 +9%）；
- 例：RTX 2050 Laptop（GA107）满 die 20 SM 中屏蔽 2 个 TPC（GPC0.TPC0、GPC1.TPC0）→ 8/10 TPC = 16/20 SM = 2048 CUDA，标注 `OFF·不可开核`，开核后 `UNLOCKED`（横幅「满血度 80%」为 16/20，「100% 状态」是相对同为 2048 CUDA 的 RTX 3050 Laptop 的性能定位）。

矩阵右上角附注会按状态显示「OFF·可开核＝开核后点亮」或「OFF·不可开核＝出厂屏蔽 / 映射不可读」；鼠标悬停可看具体原因（被熔丝关闭 · 可开核 / 出厂熔丝屏蔽 · 不可开核 / 整组 GPC 关闭 / DEF/CP 映射不可读 · 不可开核）。
</details>

<details>
<summary><b>13. 日志停在「[2/5] 生成解锁载荷」很久不动？（v1.3.4 已修复）</b></summary>

上游 `make-usbroot.ps1` 生成载荷必须有 NVIDIA 内核模块源码包（25 MB，来自 download.nvidia.com），无缓存时需联网下载、国内网络耗时可达数分钟以上；旧版把 PowerShell 输出整体缓冲到结束才显示，看起来像卡死。v1.3.4 起 Release 包在 `nv-uefi-unlocker\inputs\` 随附两个固定哈希的离线输入（源码包与 `gsp_rm_boot_dbg.bin`），脚本校验 SHA-256 后直接使用（日志显示 `SHA-256 verified (cached)`），部署全程不联网；日志改为流式输出 `make-usbroot` 每一行（`│` 前缀），超时 15 分钟并附最后几行输出。
</details>

<details>
<summary><b>14. 开核后无限重启、进不去系统？（v1.3.7 已从机制上修复）</b></summary>

**原因**：v1.3.6 及更早版本把 `NVUEFI-Unlocker` 固件启动项**置顶**——每次开机都先运行解锁器，再由它链式加载 Windows Boot Manager（`bootmgfw.efi`）。解锁状态是易失的、每次开机确实要重放，但“常驻置顶”会把任何一次链载失败放大成死循环。上游已知的链载失败形态：

- 机器有多块硬盘 / 多个 ESP（或重装残留旧 ESP）→ 链到错误的 `bootmgfw.efi`（`\BCD` 0xc000000f / 0xc0000225 / 0xc0000034，进恢复界面或直接重启；上游 #128 / #142 / #204）；
- 部分主板（如 MSI/AMI 笔记本）链载 `bootmgfw` 时 `\BCD` 0xc0000034（上游 #208）；
- 解锁事务后固件在 GOP 重建阶段复位/挂死（上游 #52 / #35 / #61）；
- 某些主板内存映射描述符接近 winload 的 1024 条上限（`0xc000009a`，无恢复界面直接重启；上游 #146）。

**v1.3.7 的修复**：改为「一次性触发（`BootNext`）+ 开机自检任务」。`NVUEFI-Unlocker` 只作为惰性项留在启动顺序末尾；每次进入 Windows 后由计划任务 `NvUnlockTool-RearmBootNext`（SYSTEM，开机触发）执行 `rearm_bootnext.cmd`，把下一次启动标记为一次性进入解锁器（`bcdedit /set {fwbootmgr} bootsequence <GUID>`）。固件消费 `BootNext` 后会自动清除它——即使那一次解锁器/链载失败导致复位，下一次启动也会直接按默认顺序进入 Windows Boot Manager。**最坏只丢一次解锁，不会无限重启。**

**已经被旧版本困住的急救办法**（任选其一）：
1. 长按电源键关机；开机时连续按固件启动菜单键（常见 `F12` / `F11` / `F10` / `F9` / `ESC`，部分品牌 `F8` 或 Novo 小孔），在菜单里选 **Windows Boot Manager** 直接进系统；之后用新版工具点「重新部署（修复启动项）」或先「还原」。
2. 进 BIOS/UEFI 设置，把 **Windows Boot Manager** 调到启动顺序第一位（或删除 `NVUEFI-Unlocker` 启动项），保存后即可进系统；再按上面步骤升级。
3. 进系统后打开旧版工具点「还原 / 回退」删除置顶启动项；重启后用新版重新部署。

**升级迁移**：从 v1.3.6 及以前升级到 v1.3.7 后，程序若检测到旧版置顶部署，会在状态栏与结论卡片提示；点一次「重新部署（修复启动项）」即可迁移为一次性触发（不改当前已解锁状态）。
</details>

<details>
<summary><b>15. 开核后重启，界面仍显示「可以开核」？（v1.3.7 自动定位并自愈）</b></summary>

先点一次「重新检查」。程序对比 `loader.log` 写入时间与本次开机时间、固件启动顺序和开机自检任务，直接给出属于哪一类：

- **本次开机解锁器没有运行**（`loader.log` 不存在或仍是上一次开机的记录）：
  - 本机固件不执行一次性 `BootNext`（启动项、自检任务都正常但解锁器从未运行）→ 点「开始开核 →」或「重新部署（修复启动项）」，程序自动改用**兼容模式**（`NVUEFI-Unlocker` 置顶，每次开机先运行解锁器再进入 Windows），重启即生效；
  - 只是重启太快（自检任务在开机约 15 秒后才写好下一次 `BootNext`）→ 进入桌面等 15 秒以上再重启一次；
  - 自检任务缺失/被禁用、启动项被固件清理或掉出启动顺序、Secure Boot 仍开启 → 按提示重新部署或关闭安全启动；
  - **固件启动顺序读取失败**（`{fwbootmgr}` 读不到 `displayorder`，v1.3.9）→ 指向第三方引导接管 / 主板锁定启动顺序 / Fast Boot / BIOS 重置 / 固件变量异常；部署前直接中止并给出排查步骤（不再静默降级并假报成功），兼容模式置顶后还会回读校验是否真的排在第 1 位；并提示点「导出诊断包」把 zip 发给作者。
- **解锁器运行了但进 Windows 后状态掉了**（`loader.log` 为本次开机写入且 `unlock=true`）→ 用「关机再开机」冷启动，不要睡眠。
- **已部署但还没重启** → 提示「已部署，尚未重启」。
- **SS / Quadro 已解锁（`VERDICT=UNLOCKED`）但 TPC 没点亮**（Turing）→ 结论卡片写明「部分生效」，可重新部署重写载荷后再试，并把 `NVUEFI` 分区的 `loader.log` 发给作者。
</details>

<details>
<summary><b>16. 开核时弹窗报「[WinError 2] 系统找不到指定的文件。」（FileNotFoundError）？</b></summary>

**含义**：程序要调用的 Windows 系统工具（Windows PowerShell / bcdedit / shutdown 等）启动失败。常见于安全软件拦截子进程、`powershell.exe` 被隔离或删除，或系统被精简/改动过（PATH 中缺少 `powershell.exe` 时裸名启动就会报 `[WinError 2]`）。

**v1.3.8 起的处理**：系统工具一律改用绝对路径调用（`%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe`、`System32\bcdedit.exe`、`shutdown.exe`、`schtasks.exe`，脚本内 `diskpart.exe` 同理），不再依赖 PATH；仍找不到时会给出中文说明（「无法启动 PowerShell（…）」/「无法运行 bcdedit.exe（…）」）和处理步骤，不再是裸的 `WinError 2`。

**你可以做的**：① 在安全软件（电脑管家 / 360 / 火绒等）里放行本程序及其子进程；② 确认 `C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe` 存在（被隔离就恢复）；③ 重启电脑后再试；仍失败请把完整报错发给作者。
</details>

<details>
<summary><b>17. 怎么一次把排查资料发给作者？（v1.3.9 起「导出诊断包」）</b></summary>

点运行日志右上角的「导出诊断包」，选择保存位置（默认桌面 `NvUnlockTool_diag_日期_时间.zip`），把整个 zip 原样发给作者即可。包内：`00_README.txt`、`01_report.txt`（完整诊断报告）、`02_bcdedit_fwbootmgr.txt`（固件启动顺序 + BootNext 原始输出）、`03_bcdedit_firmware.txt`、`04_bcdedit_bootmgr.txt`、`05_state.json`、`06_rearm_bootnext.cmd`、`07_schtasks.txt`、`08_hardware.txt`（主板 / BIOS / 系统 / PEFirmwareType）、`09_disks.txt`、`10_nvuefi_listing.txt`、`11_loader.log`。单项采集失败不影响整包（失败原因写在对应文件里）；包内不含密码。
</details>

<details>
<summary><b>18. 软件内更新怎么用？（v1.4.0 起）</b></summary>

点右侧「关注作者」卡片里的「检查更新」（启动后也会自动静默检查一次，发现新版会变成蓝色 `↑ 发现新版 v1.x.y`）→ 弹窗看版本与更新说明 → 点「立即更新」：下载更新包（约 64 MB，Gitee 优先、失败自动切 GitHub 备用源）→ 校验 SHA-256（不符拒装）→ 解压到临时目录 → 程序自动退出，后台脚本等进程退出后 `robocopy` 覆盖程序目录并重新启动新版本（约 10 秒）。更新只覆盖 `NvUnlockTool.exe`、`使用说明.txt`、`nv-uefi-unlocker\`，不删除程序目录里其它文件，也不动开核部署、`state.json` 与报告；过程记录在 `C:\ProgramData\NvUnlockTool\update.log`。正在检查核心 / 开核 / 还原时不能开始更新；下载中可取消。想关闭启动自动检查：设环境变量 `NVTOOL_NO_UPDATE_CHECK=1`。**v1.3.10 及更早版本没有此功能，需手动下载一次 v1.4.0 或更新版本**，之后作者发布新版本即可在软件内直接更新。

发布约定（作者）：Release 附件名须为 `NvUnlockTool-v{版本}-win64.zip`（zip 顶层目录 `NvUnlockTool\`），且 Release 说明正文必须包含 `SHA-256：<64 位十六进制>`——软件内更新靠它校验并展示（GitHub 附件自带的 `digest` 仅作补充）。

**强制停用旧版本（可选，改 Release 说明即生效，无需发新版）**：在最新 Release 说明里写下面任一行，旧客户端启动后会自动进入强制更新模式（红色 `⛔ 已停用` 徽章 + 不可关闭的更新窗口，只能「立即更新」或「退出程序」，必须更新后才能继续使用）：

- `最低支持版本：1.5.0`（或 `MIN_VERSION: 1.5.0`）——低于它的版本全部停用；
- `弃用版本：1.4.0, 1.4.1`（或 `DEPRECATED: ...`）——点名停用某些具体版本。

规则只对“存在更新版本可装”的客户端生效（没有新版本可装时不会把最新版自己锁死）；最低支持版本若写得高于最新版本号，按最新版本封顶。⚠ 该机制只对 **v1.4.0 及以后**（内置了更新检查的版本）有效：v1.3.10 及更早版本完全不联网，无论服务端怎么写都不会收到通知，只能靠删除/替换旧 Release 附件与 README 引导用户手动换新版。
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

### 运行解析测试（可选）

```powershell
python tests\test_families.py   # 多家族解析 / 结论 / 性能定位 / OFF 三态标注 / 部署参数测试（自带合成样例，无需显卡）
python tests\test_diag.py       # 开机解锁诊断（loader.log 解析、固件启动顺序、提示文案测试，无需显卡）
python tests\test_parse.py      # 用本机真实 ssdiag 输出（ssdiag_elevated.txt）回归，文件不存在时自动跳过
python tests\test_diag_bundle.py # 排查增强：置顶回读校验 / 固件顺序不可读提示 / 诊断包 zip / 界面导出方法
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
> 打包产物 `dist\NvUnlockTool.exe` 单文件运行；发布时把它放到 `NvUnlockTool\` 目录，旁边放 `icon.png`、`使用说明.txt` 与 `nv-uefi-unlocker\`，压缩成 zip 即可作为 Release 附件（附件名 `NvUnlockTool-v{版本}-win64.zip`，zip 顶层为 `NvUnlockTool\`）。**发布说明正文必须保留 `SHA-256：<64 位十六进制>` 一行**——v1.4.0 起的软件内更新靠它校验更新包完整性与展示哈希。

## 📁 项目结构

```text
nv-uefi-unlocker-ui/
├─ app/
│  ├─ NvUnlockTool.py        # 主程序（单文件 PySide6 GUI + 查核/部署/还原逻辑，多家族解析）
│  └─ assets/
│     ├─ icon.ico            # 应用图标（多尺寸，打包进 exe）
│     ├─ donate_qr.png       # 打赏收款码（打赏弹窗）
│     ├─ douyin_qr.png       # 抖音号二维码（右侧「关注作者」卡片直接展示）
│     └─ wechat_qr.png       # 作者微信二维码（「联系作者」弹窗）
├─ docs/
│  ├─ screenshot.png         # 界面预览（README 用）
│  ├─ icon.png               # 图标源图
│  └─ 使用说明.txt           # 随 Release 包分发的详细使用说明
├─ tests/
│  ├─ families.py            # 合成各家族 ssdiag 样例（GTX 16 / RTX 20 / 30 / 40）
│  ├─ test_author.py         # 作者信息 / 关注作者侧栏（抖音二维码、主页按钮）/ 联系作者弹窗测试
│  ├─ test_families.py       # 多家族解析 / 结论 / 性能定位 / OFF 三态标注 / 部署参数测试
│  ├─ test_diag.py           # 开机解锁诊断测试（loader.log / 固件启动顺序 / 提示文案）
│  ├─ test_bootnext.py       # 一次性触发测试（BootNext 脚本 / {fwbootmgr} 解析 / 自检任务 / 旧部署判定）
│  ├─ test_reboot_still_can.py # 重启后仍可开核：本次开机判定 / 兼容模式回退 / 部分生效提示
│  ├─ test_partition.py      # 建立 NVUEFI 临时启动分区：尺寸阶梯 / 卷复用 / 失败归类 / 部署报错
│  ├─ test_uefi.py           # 固件启动环境探测（UEFI/启动顺序不可读/Legacy/读取失败/未知）与启动模式徽章测试
│  ├─ test_diag_bundle.py    # 排查增强（置顶回读校验 / 提示文案 / 导出诊断包 zip / 界面导出方法）
│  ├─ test_update.py         # 软件内更新（版本比较 / Release 解析 / 双平台回退 / 本地 HTTP 下载+SHA-256+解压 / 应用脚本 / 弹窗状态机）
│  ├─ preview_families.py / preview_donate.py / preview_contact.py / preview_update.py  # 离屏界面预览（多家族场景 / 打赏弹窗 / 联系作者弹窗 / 更新弹窗，输出到 tests/）
│  └─ test_parse.py          # 真实 ssdiag 输出回归（缺少样例文件时跳过）
├─ LICENSE                   # GPL-2.0
├─ README.md
├─ requirements.txt
└─ .gitignore
```

## 🗂 版本记录

- **v1.4.1**
  - **作者信息**：主窗口左上角标题「NV 开核工具」右侧新增蓝色徽章 `作者 LLyukun`（悬停提示作者与 GitHub / Gitee 账号）；窗口标题栏 `NV 开核工具 v1.4.1 · 作者 LLyukun`；诊断报告与诊断包抬头新增 `· 作者 LLyukun`；打赏弹窗「感谢支持」下方新增 `作者：LLyukun`。
  - **右侧常驻「关注作者 LLyukun」卡片**（不遮挡主内容、不增加窗口高度，15 个界面场景仍 `RESULT: OK`，最紧的 RTX 4090 仍 1280×1039）：
    - 抖音号二维码直接贴出（`assets/douyin_qr.png`，由作者提供的抖音二维码裁成 552×552 圆角透明），标注 `抖音号：LLyukun` 与扫码提示，**无需先点按钮**；
    - `GitHub 主页` / `Gitee 主页` 按钮：默认浏览器打开 `https://github.com/LLyukun`、`https://gitee.com/LLyukun`（打不开时弹窗给出可复制地址）；
    - `联系作者` 按钮（青蓝渐变）：点击弹出「联系作者」微信二维码弹窗（`assets/wechat_qr.png`，由作者提供的微信二维码裁出 642×642 圆角白底），可扫码添加作者微信；
    - `检查更新` 按钮从页脚移入卡片（启动自动检查、发现新版变蓝、强制停用变红的逻辑与 v1.4.0 完全一致）；
    - `♥ 打赏作者` 按钮从页脚移到卡片底部并改为更大更亮的高亮样式（亮黄→橙渐变、14px 粗体、浅黄描边、悬停提亮）；页脚只保留提示文字。
  - 新增素材 `app/assets/douyin_qr.png`、`app/assets/wechat_qr.png` 并随 exe 打包；新增 `tests/test_author.py`、`tests/preview_contact.py`；纯界面与素材改动，开核 / 还原 / 软件内更新逻辑与 v1.4.0 完全相同。
- **v1.4.0**
  - **新增软件内更新**：右下角新增「检查更新」按钮（金色打赏按钮左侧，同一行、不撑高窗口）；启动约 1.2 秒后自动静默检查一次新版本，发现新版时按钮变为蓝色渐变 `↑ 发现新版 v1.x.y` 并在运行日志提示；点击打开「软件更新」弹窗。
  - **检查更新**：Gitee API `releases/latest` 优先（国内直连快），失败自动回退 GitHub API；按数字比较版本号（`1.4.0 > 1.3.10`，不按字符串）；解析 Release 说明里的 `SHA-256`（GitHub 附件 `digest` 兜底）、win64 附件名与大小；无 SHA-256 的发布信息拒绝自动安装并提示手动下载。
  - **下载与校验**：`立即更新` 后流式下载（约 64 MB，进度按 MB 与来源显示；主源失败/校验不符自动换另一平台同名附件；可取消），完成后比对 SHA-256；再安全解压（只允许 `NvUnlockTool/` 顶层、禁止 `..` 与绝对路径、必须含 `NvUnlockTool.exe`）到临时目录。
  - **应用更新并重启**：生成 PowerShell 脚本（UTF-8 BOM）后台启动：等待当前进程退出 → `robocopy /E` 覆盖程序目录（不删除目录里其它文件）→ 写 `update_result.txt` → 启动新版本；下次启动在日志显示「已通过软件内更新升级到 v…」或「上次软件内更新未完成：…」并弹窗提示。过程写入 `C:\ProgramData\NvUnlockTool\update.log`；启动时自动清理残留临时目录。
  - 正在检查核心 / 开核 / 还原时禁止开始更新；源码运行（非打包 exe）禁用「立即更新」并提示 `git pull`；环境变量 `NVTOOL_NO_UPDATE_CHECK=1` 可关闭启动自动检查。
  - **强制停用旧版本**：最新 Release 说明里写 `最低支持版本：x.y.z` 或 `弃用版本：…` 即可生效（改说明即可，无需发新版）；被停用的旧程序启动后按钮变红 `⛔ v当前版本 已停用，点此更新`、自动弹出不可关闭的更新窗口（只能「立即更新」或「退出程序」，X / Esc 无效）；规则只对存在更新版本的客户端生效，最低支持版本按最新版本封顶。⚠ v1.3.10 及更早版本不联网，收不到此通知。
  - 新增 `tests/test_update.py`（版本比较、Release 解析、双平台回退、强制停用规则与弹窗强制模式、本地 HTTP 真实下载 + SHA-256 + 解压安全、应用脚本实测、结果回读、弹窗状态机）与 `tests/preview_update.py`（含强制停用态截图 `preview_update_forced.png`）；`preview_families` 15 场景仍全部 `RESULT: OK`（rtx4090_can 仍为 1280×1039）。
  - 注意：v1.3.10 及更早版本没有此功能，需要手动下载一次 v1.4.0；之后发布新版本（附件 `NvUnlockTool-v{版本}-win64.zip`，说明含 `SHA-256：…`）用户即可在软件内直接更新。
- **v1.3.10**
  - **修复 v1.3.9 误报「开核失败：displayorder 为空（uefi-no-order）」**：`bcdedit /enum {fwbootmgr}` 的 `displayorder` 里 Windows Boot Manager 常显示为别名 `{bootmgr}`（不是 36 位 GUID；只装 Windows 的机器常见只有 `displayorder {bootmgr}`）。v1.3.9 的 `parse_fwbootmgr` 只认 GUID，整行不匹配 → `order=[]` → 被误判为「displayorder 为空」并中止开核，而固件启动顺序其实完全正常。
  - 修复：`parse_fwbootmgr` 同时识别 `{bootmgr}` 等 `{…}` 别名，别名与 GUID 混排或续行夹着别名时都会继续读完后续项；`fw_entries` 识别 `/enum firmware` 里的 `{bootmgr}` 项以取得描述（Windows Boot Manager）；`fw_boot_order` 的 `first` / `order` / `our_pos` 与 `verify_legacy_head` 的置顶回读校验按含别名的完整列表计算。真正的空 `displayorder`（第三方引导接管 / 主板锁定启动顺序等）仍按 v1.3.9 的提示中止。
  - `tests/test_uefi.py` 新增 `{bootmgr}` 首项、仅别名一项、别名与 GUID 混排、`fw_entries` 描述映射、含别名的置顶回读位置用例。
  - **修复「准备解锁器工作目录失败（`[WinError 3]` 系统找不到指定的路径）」**：`nv-uefi-unlocker\inputs` 下若存在预解压出的 `NVIDIA-kernel-module-source-…` 源码树（层级极深），旧版整目录 `copytree` 会在超过 260 字符处失败。现在 `_copy_unlocker_tree` 对 `inputs` 只复制文件、跳过子目录与旧的 `usbroot`（`make-usbroot.ps1` 只从 `.tar.xz` 自行解包）；源/目标复制与旧工作目录清理（`_rmtree_safe`）均带 `\\?\` 长路径前缀，非 `inputs` 的深路径文件也能正常复制，上次失败残留的深层 `work\build` 也能清干净。测试见 `tests/test_partition.py` 第 7 节。
- **v1.3.9**
  - **固件启动顺序校验（不再假成功）**：`firmware_probe` 不再只看输出里出现 `{fwbootmgr}` 字样，必须真正解析出非空 `displayorder` 才放行部署；读不到时分类为 `uefi-no-order`，部署前直接中止并说明原因与排查步骤（第三方引导接管 / 主板锁定启动顺序 / Fast Boot / BIOS 重置 / 安全软件拦截），不再静默降级成兼容模式后报告“部署完成”。
  - **兼容模式（置顶）回读校验**：`/addfirst` 后回读 `{fwbootmgr}`（`verify_legacy_head`），必须确认 `NVUEFI-Unlocker` 真在第 1 位；读不到、找不到或被其它启动项顶到后面都中止部署并给出处理步骤；一次性触发路径回读失败也会在日志明确告警。
  - **保留 `bcdedit` 原始输出**：`fw_boot_order` 读取失败时把原始输出带进错误信息与 `raw` 字段（日志 / 报告 / 诊断包均可查）。
  - **结论卡片与日志不再一律归咎 Secure Boot**：固件启动顺序读不出来时明确提示“固件启动顺序读取失败（未解析到 displayorder）”，状态栏同步告警并提示导出诊断包；仅当启动项确认排在第 1 位时才提示检查 Secure Boot。
  - **新增「导出诊断包」**：一键生成 `NvUnlockTool_diag_*.zip`，含完整报告、原始 `bcdedit` 输出（`{fwbootmgr}` / `firmware` / `{bootmgr}`）、`state.json`、`rearm_bootnext.cmd`、开机自检任务状态、主板/BIOS/系统/`PEFirmwareType`、磁盘与分区卷、NVUEFI 文件清单与 `loader.log`；单项采集失败不影响整包生成。
  - **核心矩阵 OFF 文案统一**：Turing 健康 OFF 由 `OFF·可回收` 改为 `OFF·可开核`；出厂屏蔽与映射不可读的 OFF 统一显示 `OFF·不可开核`（悬停说明仍区分具体原因）；文本报告中的矩阵也按家族正确映射 OFF 子状态。
  - **打赏入口更醒目**：右下角「打赏作者」由灰色小字链接改为金色渐变圆角按钮（实心 `♥`、粗体、悬停提亮），更容易被发现；打赏弹窗不变。
  - 新增 `tests/test_diag_bundle.py`（回读校验、提示文案、诊断包内容与界面导出方法）、`tests/test_uefi.py` 增补 `uefi-no-order` 与原始输出保留用例；FAQ 11/12/15 与新增 FAQ 17 同步更新。
- **v1.3.8**
  - **修复「复制解锁器文件到 X: 时 `No space left on device`（Errno 28）」**：① 复用旧分区不再误认带盘符的 ESP（EFI 系统分区）或其它 UEFI 启动盘——必须带本工具标记（`tx.ini` / `nvuu-stick.json`）且不是 ESP（GPT 类型 / `Type=System`）；新建卷也验证卷标为 `NVUEFI` 才写入；② 复用后在复制新载荷前自动清理本工具旧载荷（`EFI` 目录、`*.bin`、`tx.ini` 等，不动其它文件；第 2/3 步失败不会提前清空旧部署）；③ 旧 `NVUEFI` 卷 `< 192 MB` 时自动删除并新建 512 MB 分区替换；④ 复制前按载荷实际大小预检剩余空间，不足/写满时给出中文处理步骤（含「磁盘管理 → 删除卷 → 重新部署」），不再是裸 `Errno 28`。
  - **修复「开核时弹窗报 `[WinError 2] 系统找不到指定的文件`」**：`powershell.exe` / `bcdedit.exe` / `shutdown.exe` / `schtasks.exe` / `diskpart.exe` 一律改用系统绝对路径（`%SystemRoot%\System32\…`），不依赖 PATH；找不到时转为中文提示（「无法启动 PowerShell…」「无法运行 bcdedit.exe…」），`DeployWorker` 兜底把 `FileNotFoundError` 也转成可读说明；`copytree` 解锁器工作目录失败、工作目录不存在、`set_bootnext` 异常均有中文提示/兼容回退。
  - 新增 FAQ 16 与 `tests/test_partition.py` 第 6 节（ESP 保护、清理/容量字段、小卷自动替换调用序列、复制前空间拦截、途中写满报错、找不到 PowerShell/bcdedit 的中文提示）。
- **v1.3.7**
  - **修复“开核后无限重启、进不去系统”**：根因是旧版把 `NVUEFI-Unlocker` 固件启动项置顶，每次开机先跑解锁器再由它链载 `bootmgfw.efi`；一旦链载失败（多 ESP/残留 ESP、MSI/AMI `\BCD` 0xc0000034、事务后 GOP 重建复位、winload 0xc000009a 等）就循环重启。
  - 新机制：**一次性触发（UEFI `BootNext`）+ 开机自检任务**。`NVUEFI-Unlocker` 作为惰性项追加到启动顺序末尾；每次进入 Windows 后由计划任务 `NvUnlockTool-RearmBootNext`（SYSTEM，开机触发）执行 `C:\ProgramData\NvUnlockTool\rearm_bootnext.cmd`，写入 `bcdedit /set {fwbootmgr} bootsequence <GUID>` 标记下一次启动。固件消费后自动清除 `BootNext`：即使某次解锁器/链载失败，下一次也会直接进入 Windows Boot Manager——最坏只丢一次解锁，不再无限重启。固件不支持 `BootNext` 时自动退回旧置顶方式并在日志警告。
  - 诊断升级：识别一次性触发/旧版置顶状态，显示开机自检任务是否就绪（缺失/被禁用时提示重新部署）；旧部署会在状态栏与结论卡片提示“请重新部署升级（防启动循环）”；诊断文案不再要求置顶。
  - 启动项丢失诊断与自愈：按部署记录的 GUID 识别固件启动项（描述被固件改写也能认出），区分「仍在固件中但掉出启动顺序」与「已被固件删除/丢失」，状态栏、结论卡片与诊断报告分开提示；部署后回读校验启动项与 `BootNext`；开机自检任务在 `BootNext` 写不进去（启动项被移出顺序）时自动追加回顺序末尾再重试。
  - **启动环境探测细分**：`bcdedit` 读不到 `{fwbootmgr}` 时不再一律报“未检测到 UEFI 启动管理器”，改为结合注册表 `PEFirmwareType`（1=Legacy/BIOS、2=UEFI）区分「Legacy/BIOS 启动」「UEFI 启动但 `bcdedit` 读取失败」「无法判断」，分别给出可操作步骤（Legacy 含 `mbr2gpt` 转 GPT 指引；UEFI 但读取失败含 `bcdedit /enum {fwbootmgr}` 排查）；运行日志与诊断报告头新增「固件启动：…」一行。
  - **界面新增**：右上角「启动模式」徽章（后台探测，直接显示 UEFI / Legacy（传统）/ UEFI（固件读取失败）/ 未知，悬停看详情与建议，日志同步记录）；右下角低调的「♡ 打赏作者」文字链接，点开显示作者微信收款码小弹窗（`assets/donate_qr.png` 已随 exe 打包）。
  - **打赏弹窗按钮修正**：「关闭」按钮单独设置内边距（全局 `QPushButton#ghost` 的 11px 上下 padding 与 32px 固定高度冲突会把文字上下裁掉），高度 34px、最小宽 96px；`tests/preview_donate.py` 增加按钮文字像素上下留白断言。
  - 还原增强：一并删除开机自检任务、触发脚本与一次性 `BootNext`；按旧 `fw_entry_guid` 兜底删除残留启动项。
  - 新增 `tests/test_bootnext.py`，预览新增旧部署迁移提示场景（1080p 仍无滚动条）；使用说明与 README 新增 FAQ（无限重启成因、新机制与旧版急救步骤）。
  - **修复“开核重启后仍显示可以开核”**：新增本次开机判定（`loader.log` 写入时间 vs 系统开机时间），区分「本次开机没跑解锁器」「跑过但进系统后掉锁」「只解锁 SS 而 TPC 未点亮」；刚部署未重启时提示「已部署，尚未重启」。
  - **固件不执行 `BootNext` 时自动改用兼容模式**：一次性触发部署后启动项与自检任务都正常、但解锁器从未运行 → 重新部署时自动把 `NVUEFI-Unlocker` 置顶（`boot_mode=legacy-head`、`boot_mode_reason=oneshot-missed`）；状态栏/结论/日志/诊断报告均标注兼容模式；已处兼容模式时再次重新部署保持兼容模式；部署确认框与完成页会说明当前使用的是哪种触发方式。
  - **部分生效提示**：`VERDICT=UNLOCKED` 但 Turing 健康 TPC 仍关闭时输出「部分生效」说明（`tpc_unlock` 未在该卡生效）；新增 `tests/test_reboot_still_can.py` 与 3 个预览场景（BootNext 未触发 / 部分生效 / 兼容模式完成页，1080p 无滚动条）；新增 FAQ 15。
  - **修复「建立临时安装盘（NVUEFI 临时启动分区）建不出来」**：候选门槛由空闲 `> 768 MB` 放宽到 `> 208 MB`；分区尺寸改为 512 → 448 → 384 → 320 → 256 → 192 MB 阶梯降级，Storage 方式用 `Get-PartitionSupportedSize` 实算可压缩量；失败清理半成品并扩回原分区；`diskpart` 后轮询盘符最多 8 秒并可挂载兜底；卷标 `NVUEFI` 但非 FAT32 的遗留卷就地重新格式化后复用；失败按 `DETAIL` 归类（BitLocker / MBR / 盘符 / 只读 / VDS / 权限 / 动态盘 / 参数 / 空间）给出处理建议与手动兜底步骤，脚本 240 秒预算、外层 10 分钟超时给中文提示；`make-usbroot` 失败/超时也按输出给出建议；新增 `tests/test_partition.py`。
- **v1.3.6**
  - **核心矩阵 OFF 三态显示**（只改显示与文案，判定逻辑不变）：Turing（GTX 16 / RTX 20）的熔丝 OFF 格显示 `OFF·可回收`（琥珀色实线，开核由 `tpc_unlock = all-off` 点亮）；非 Turing 家族（RTX 30 / 40，Ampere / Ada）显示 `OFF·出厂`（暗琥珀色虚线，出厂屏蔽、本家族不回收 TPC）；DEF/CP 映射不可读行的 OFF 单独显示 `OFF·未判`（灰蓝虚线）。
  - tooltip 细化：`被熔丝关闭 · 健康可回收（开核后由 tpc_unlock 点亮）`、`出厂熔丝屏蔽（本家族不回收 TPC）`、整组 GPC 关闭行分别注明 `gpc_unlock = all-off 两段式` / `出厂屏蔽`。
  - 矩阵右上角附注按状态显示「OFF·可回收＝开核后点亮」或「OFF·出厂＝出厂屏蔽，不回收 TPC」；非 Turing 结论文案补「（出厂屏蔽）」。
  - 使用说明新增 FAQ 0b（GTX 1660 SUPER 22→24 SM 与 RTX 2050 16/20 SM 示例），新增 RTX 2050 / GTX 1660 SUPER 标注回归测试与预览样例。
- **v1.3.5**
  - **开机解锁诊断**：每次「检查」后自动读取 `NVUEFI` 分区根目录的 `loader.log`（解锁器每次开机覆盖写入，含资产家族、HANDOFF-OUT 解锁判定、跳过/中止信息）与 UEFI 固件启动顺序（`NVUEFI-Unlocker` 是否第一位），并比较 `loader.log` 时间与部署时间。
  - 未解锁时在结论卡片追加 ⚠ 提示，区分三种情况：解锁器没被执行（没有 `loader.log`）、执行了但本卡未生效/被跳过/倒计时被按键中止、EFI 解锁成功但进 Windows 后被平台复位清除；运行日志打印「固件启动顺序 / 开机解锁日志」诊断行，导出报告新增 `[开机解锁诊断]` 段。
- **v1.3.4**
  - **修复部署「生成载荷」阶段长时间无反应**：`make-usbroot.ps1` 生成载荷需要 NVIDIA 内核模块源码包（25 MB，来自 download.nvidia.com），旧版把 PowerShell 输出整体缓冲到结束才显示，期间界面停在 `[2/5]` 看起来像卡死。
  - Release 包随附离线输入 `nv-uefi-unlocker\inputs\`（内核模块源码包 25 MB + Turing 用的 128 KB `gsp_rm_boot_dbg.bin`），脚本按内置 SHA-256 校验后直接使用，部署全程不联网（实测 19.3 秒生成 32 个文件 / 69 MB 全家族载荷）。
  - 部署改为流式读取 PowerShell 输出，日志实时显示 `make-usbroot` 每一行（`│` 前缀）；载荷生成超时 15 分钟，超时/失败给出最后几行输出。
- **v1.3.3**
  - **修复 `free=0.00GB size=0.0GB` 导致分区创建被跳过**：部分机器上 WMI `Win32_LogicalDisk` 的 `Size` / `FreeSpace` 返回空值（读成 0），脚本误判「所有盘都没空间」从未真正尝试建分区。
  - 容量/剩余空间改由 `.NET DriveInfo` 优先并合并 `Win32_Volume`、`Win32_LogicalDisk`（CIM/WMI）、`Get-PSDrive` 多路来源取最大有效值；即使全读不到也直接对 NTFS 卷与 C~L 盘符依次 `diskpart` 尝试压缩 512 MB → 新建 → 快速格式化 FAT32 → 分配盘符；成功以「盘符可写」为准。
  - 复用已有 `NVUEFI` 分区时，除卷标外还识别根目录已有 `EFI\BOOT\BOOTX64.EFI` 的小 FAT32 分区；失败明细带上各来源与 `diskpart` 输出片段。
- **v1.3.2**
  - **修复 `no volumes with drive letters` / `volume enumeration failed`**：根因是部分机器上 Windows PowerShell 存储模块（`Get-Volume`）返回空，与磁盘空间无关。分区脚本改用 WMI `Win32_LogicalDisk` 枚举卷，并在存储 cmdlet 不可用时自动退回系统自带 `diskpart` 完成压缩 / 新建 FAT32 / 格式化 / 分配盘符，失败时自动回滚；还原删分区也增加了 `diskpart` 按盘符删除并扩回原分区的兜底。
  - 已部署 v1.3.0 / v1.3.1 的用户无需重新部署；仅在报错的那台机器上换用新 exe 即可。
- **v1.3.1**
  - **修复小磁盘 `NOSPACE`**：`NVUEFI` 分区从 2.5 GB 缩小为 512 MB（载荷仅约 70 MB），所需空闲空间从 ≥ 6 GB 降到 ≥ 1 GB；创建失败时在报错中列出各分区实际剩余空间，并在失败回滚时清理半成品分区、把空间扩回原分区。
  - **安全启动防护**：检测到 Secure Boot 开启时弹窗警告并默认引导去 BIOS 关闭（可显式选择「仍要部署」），部署完成卡片与重启确认弹窗再次提醒。
  - 补充 `NOSPACE`、Secure Boot、RTX 2050（Ampere GA107）等说明与常见问题。
- **v1.3.0**
  - 新增 **GTX 16 系（TU116/TU117）、RTX 30 系（GA102/103/104/106/107）、RTX 40 系（AD102/103/104/106/107）** 支持，共 15 个 die。
  - 家族自动识别与差异处理：Turing 写 `tpc_unlock = all-off` 与 GSP 前置，整组关闭 GPC 行追加 `gpc_unlock = all-off`，GTX 16 使用 `v67-tu11x-four-plm.bin`；RTX 30 / 40 仅解锁 SS / Quadro 特性，不强制 GSP、不写 `tpc_unlock`。
  - 部署统一 `-Family all` 生成全家族载荷（32 文件 / 约 70 MB），同一 `NVUEFI` 分区四代通用。
  - 解析适配 ssdiag 0.9.14 四家族输出：家族行、die 拓扑表（含 AD103 混合宽度）、整组 GPC 关闭行、DEF/CP 未映射行、`[DEF]`/`[REC]` 保护、`[PASS] TPC scan` 与 `EN_SW_OVERRIDE` / FEAT 回退解析。
  - 性能定位按架构区分每 SM CUDA 数（Turing 64 / Ampere·Ada 128）与各自参考卡列表；RTX 30 / 40 因核心数不变不显示开核收益。
  - 界面适配 12 行 GPC 矩阵（自动压缩行高与间距，1080p 无滚动条），混合宽度 die 不存在的 TPC 列留空，整组关闭 / 未映射单元格提示更准确。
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
