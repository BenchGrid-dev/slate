<p align="center">
  <a href="https://slate.benchgrid.dev"><img src="distro/desktop/icons/slate.svg" width="96" alt="SlateOS"></a>
</p>

<h1 align="center">SlateOS</h1>

<p align="center">
  <strong>为人与 AI Agent 共同工作而构建的 Linux 桌面。</strong><br>
  说出任务，延续工作，掌握控制权。
</p>

<p align="center">
  <a href="https://github.com/BenchGrid-dev/slate/releases/latest"><img src="https://img.shields.io/github/v/release/BenchGrid-dev/slate?label=release" alt="最新版本"></a>
  <a href="https://github.com/BenchGrid-dev/slate/actions/workflows/ci.yml"><img src="https://github.com/BenchGrid-dev/slate/actions/workflows/ci.yml/badge.svg" alt="Rust CI"></a>
  <a href="#项目状态"><img src="https://img.shields.io/badge/status-pre--alpha-orange" alt="状态：pre-alpha"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-GPL--3.0--or--later-blue" alt="许可证：GPL-3.0-or-later"></a>
</p>

<p align="center">
  <a href="#快速开始">快速开始</a> ·
  <a href="#界面一览">截图</a> ·
  <a href="docs/architecture.md">架构</a> ·
  <a href="docs/roadmap.md">路线图</a> ·
  <a href="CONTRIBUTING.md">参与贡献</a> ·
  <a href="README.md">English</a>
</p>

<p align="center">
  <img src="docs/images/desktop.webp" alt="Agent 工作时的 SlateOS 桌面：写着笔记的文本编辑器、跟随任务进度的 Slate 提示框，以及一个镜像 Agent 自己屏幕的窗口，它正在那块屏幕上的 LibreOffice Writer 里输入清单">
</p>

<p align="center">
  <sub>你让它列一份行李清单：Agent 在自己的屏幕上打开 LibreOffice Writer，用自己的键盘和指针输入，你的编辑器仍然归你用。<br>右侧的窗口是 Agent 屏幕的镜像，角落里的提示框显示它正在做什么。</sub>
</p>

---

**SlateOS 是基于 NixOS 构建的开源、Agent 原生 Linux 桌面。** 它将自然语言交互、后台应用操作和任务级控制整合进同一套系统，让 Agent 能够在你使用的环境中，跨越终端、桌面应用和系统配置完成工作。

核心理念很简单：**Agent 应当在桌面上拥有自己的工作位置。** Slate 为它提供独立的 Wayland 输入席位，连接命令行与应用程序，并提供审批、审计和文件恢复机制。你选择 Agent 后端，Slate 提供它工作的系统环境。

本仓库同时包含 Slate 运行时与 SlateOS 桌面配置。你可以先体验对话式 shell，也可以部署完整桌面。

> **项目状态：** Pre-alpha · 当前版本 **0.3.6**。核心流程已在开发环境中端到端跑通，硬件与应用兼容性仍在扩展；live 镜像可通过图形安装器安装 SlateOS，已在虚拟机（x86_64 与 aarch64）中测试，真机上目前只在一台 PC 上装成过。当前能力边界见[项目状态](#项目状态)。

## 界面一览

<table>
  <tr>
    <td width="50%"><img src="docs/images/agent-screen.webp" alt="Agent 自己的屏幕：LibreOffice Writer 里正在输入行李清单"></td>
    <td width="50%"><img src="docs/images/ask-page.webp" alt="Slate 提示框回答关于 Firefox 中当前网页的问题"></td>
  </tr>
  <tr>
    <td><strong>Agent 自己的屏幕</strong>，与上图同一时刻：它是当前会话的第二块输出，你不必去看。AI 工作区是它的镜像，说一句“给我看看”，窗口就会移到你的屏幕上。</td>
    <td><strong>按 Super+S，就眼前的内容提问。</strong>请求会连同你正在看的窗口一起交给 Agent，所以总结这个网页只用了一轮、3.5 秒。</td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/images/approval.webp" alt="Slate 提示框中的审批卡片：命令、原因，以及 Allow、Always this task、Deny 三个按钮"></td>
    <td width="50%"><img src="docs/images/undo.webp" alt="终端中的 slash：一个把文件按类型归入文件夹的任务，之后新建的一个文件，随后是 /undo 列出的计划和询问；后建的文件保留"></td>
  </tr>
  <tr>
    <td><strong>撤销不回来的操作，先问你。</strong>卡片上写明命令和原因（这里是删除快照范围之外的文件），可以选择允许、本任务内始终允许或拒绝。</td>
    <td><strong>终端里的一个任务，以及退回去的路。</strong><code>slash</code> 在同一处接受自然语言请求和 shell 命令；<code>/undo</code> 列出任务改动了什么，询问后从 btrfs 快照中恢复；任务之后新建的内容（这里是 <code>todo.txt</code>）保留。</td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/images/installer.webp" alt="SlateOS 安装器，第 3 步（共 5 步）：连接你的 Agent"></td>
    <td width="50%"><img src="docs/images/settings.webp" alt="设置的 AI 页：Safeguards 一节，以及锁屏时 Agent 可以做什么"></td>
  </tr>
  <tr>
    <td><strong>镜像启动后就是桌面，从桌面里安装。</strong>安装器的第三步连接 Agent：Claude 订阅、ChatGPT 订阅，或你自己的 API key。</td>
    <td><strong>安全相关的设置需要你的密码。</strong>是否跳过审批、Codex 的沙箱、锁屏后 Agent 可以做什么，都是系统级设置，Agent 自己改不了。</td>
  </tr>
</table>

截图来自开发环境中的 SlateOS 0.3，安装器一图来自虚拟机中的 0.3.0 镜像；只做了裁剪，没有添加任何内容。界面目前只有英文。

## 为什么是 SlateOS

### 共享桌面，独立输入

Agent 通过独立的 Wayland seat 获得自己的指针、键盘和焦点，并且有自己的后台屏幕：为任务打开的窗口放在一块你看不见的第二块输出上，直到你要求查看；与你当前操作相关的任务则在你的屏幕上进行。在兼容应用中，它可以继续操作，而你在另一个窗口里正常输入。按窗口截图和输入前的焦点验证，让它能够检查操作结果。

对于必须使用用户席位的应用，Slate 提供显式的回退路径：顶栏显示 **controlling**，按 **Esc** 即可收回控制权。应用支持情况与不同后端的审批差异见[下文](#项目状态)。

### 你选择的 Agent，系统级的集成

Slate 启动官方 **Claude Code** 或 **Codex** CLI，通过其无头运行接口和可用扩展点集成。使用订阅时，认证与模型访问由所选后端负责。你也可以接入**自己的 API 密钥**，支持 OpenAI 和 Anthropic 两种格式（接口地址、密钥、模型名）：此时 Claude Code 连接的是本机上的一个网关，由网关保管密钥并访问你的服务，审批、审计和撤销照常工作。安装器和首次登录时会询问使用哪种方式，之后可在「设置 → AI」中修改。SlateOS 的镜像不包含这两个 CLI：每台电脑在安装时自行下载，也可以之后在「设置 → AI」中下载。详见[连接 agent](docs/agent-connection.md)。

### 同时理解意图与命令的 shell

`slash` 在同一个界面中接收自然语言任务、内置指令和普通 shell 命令。bash 或 zsh 仍然可用，手动命令的输出也会成为下一轮 Agent 的上下文。桌面输入框通过 `slash --serve` 使用同一套运行时；在输入框里以 `!` 开头的一行会打开一个终端来执行这条命令。

### 与任务执行配套的控制机制

`slated` 提供任务记录、可配置的审批分级、持久记忆，以及基于 btrfs 的文件恢复。OS Skills 描述常见系统任务的可靠执行方式，优先使用 CLI、D-Bus 和配置文件，再考虑 GUI 操作。当前的控制能力因后端而异，详见[执行与恢复](#执行与恢复)。

## 使用方式

按 **Super+s** 打开桌面输入框，或在终端中启动 `slash`。你可以这样描述任务：

```text
当前目录里什么最占磁盘空间？
用 Firefox 打开 Downloads 里的报告。
把 Firefox 和终端并排放置。
把音量设为 30%。
```

在终端中，通过输入形式区分操作：

| 输入 | 行为 |
| --- | --- |
| 普通文本 | 将任务发送给当前 Agent。 |
| `!git status` | 在底层 shell 中执行命令，并保留输出作为上下文。 |
| `/help` | 查看 shell 指令。 |
| `/agent codex` | 切换至 Codex 后端；`/agent claude` 切回 Claude Code。 |
| `/model` | 查看或切换后端模型。 |
| `/audit` | 查看 `slated` 的近期审计记录。 |
| `/undo --preview` | 显示将撤销哪个任务，以及会恢复、删除或保留的每个文件。 |
| `/undo` | 显示同一份计划并询问，确认后执行。 |

桌面输入框实时显示任务进展，将受支持的审批请求呈现为按钮，并在不抢占键盘焦点的情况下展示结果。「设置」（**Super+,**）提供显示、声音、网络、记忆和 Agent 偏好配置。

## 快速开始

| 你手头有 | 从这里开始 |
| --- | --- |
| 一台 Apple Silicon 的 Mac，或带 KVM 的 Linux，外加十分钟 | [虚拟机](#在虚拟机里体验-slateos)：系统已经装好，只需要连接 Agent。 |
| 一台可以交给 SlateOS 的虚拟机或 PC | [镜像](#从镜像安装-slateos)：启动后就是桌面，从桌面里安装。 |
| 一套 NixOS 系统 | [flake 模块](#在-nixos-系统上启用-slateos)。 |
| Linux 或 macOS，以及 Rust 工具链 | [只体验 shell，从源码构建](#从源码体验-shell)。 |

### 在虚拟机里体验 SlateOS

每个 release 还附带一份装在虚拟磁盘上的 SlateOS：启动就是桌面。它由该 release 自己的安装器从镜像装出来，和正常安装得到的系统一致，只有三处为体验做了调整：开机自动登录；不带可再发行固件（虚拟机里没有需要固件的硬件）；还没有 Agent 程序。

| 你的电脑 | 下载 | 用什么启动 |
| --- | --- | --- |
| Apple Silicon 的 Mac | `slateos-0.3.6-aarch64-utm.zip` | [UTM](https://mac.getutm.app/) 4 或更新版本 |
| 带 KVM 的 Linux PC（x86_64） | `slateos-0.3.6-x86_64.qcow2` | QEMU，或使用 UEFI 固件的 virt-manager |

在终端里执行一行命令，就会从最新的 release 下载适合这台电脑的版本并校验；在 Mac 上还会直接用 UTM 打开：

```sh
curl -fsSL https://raw.githubusercontent.com/BenchGrid-dev/slate/main/distro/release/get-vm.sh | sh
```

也可以手动：

1. 下载文件和对应的 `.sha256`。如果 release 里是两部分（`.part1`、`.part2`，因为 release 的单个文件不能超过 2 GiB），先合并，方法和下面的镜像相同：

   ```sh
   cat slateos-0.3.6-aarch64-utm.zip.part1 slateos-0.3.6-aarch64-utm.zip.part2 > slateos-0.3.6-aarch64-utm.zip
   shasum -a 256 -c slateos-0.3.6-aarch64-utm.zip.sha256    # Linux：sha256sum -c
   ```

2. Mac 上打开 zip（访达会解压），双击 `SlateOS.utm`，UTM 会把它加进列表，点播放键启动。Linux 上用 UEFI 固件和 virtio 显示启动这个磁盘，例如：

   ```sh
   qemu-system-x86_64 -enable-kvm -machine q35 -cpu host -smp 4 -m 4G \
     -bios /usr/share/ovmf/OVMF.fd -vga none -device virtio-vga -display gtk \
     -device qemu-xhci -device usb-tablet -nic user,model=virtio-net-pci \
     -drive file=slateos-0.3.6-x86_64.qcow2,if=virtio
   ```

   （固件路径因发行版而异，来自 `ovmf` 或 `edk2-ovmf` 包。）virt-manager 中选择导入已有磁盘镜像，启动前在 Overview 的 Firmware 里选 UEFI。

启动后，桌面以用户 `slate` 登录，密码是 `slate`：锁屏、`sudo` 和下载 Agent 程序时会用到。在终端里用 `passwd` 修改。欢迎界面会询问 Agent 如何连接模型（Claude 订阅、ChatGPT 订阅或 API key），并下载对应的程序。

虚拟机有 4 GB 内存，可在 UTM 的设置里调大（Firefox 和 Agent 同时运行时 6 GB 更从容），磁盘随使用增长，最大 64 GB。虚拟机和安装好的系统一样会自动更新（[软件更新](docs/software-update.md)）。时钟跟随所在地：虚拟机联网后按 IP 地址自动设置时区，所以用 VPN 时时区会跟着 VPN 走（设置的 Date & Time 里可以关掉，或选一个时区）。0.3.5 的虚拟机显示 UTC，更新后仍是 UTC，在那里打开 Set automatically 即可。

### 从镜像安装 SlateOS

每个 [release](https://github.com/BenchGrid-dev/slate/releases/latest) 都附带 `x86_64`（大多数 PC）和 `aarch64`（ARM，以及 Apple Silicon 上的虚拟机）两种 live 镜像。

1. 下载镜像的两个部分和对应的 `.sha256`，合并后校验（release 的单个文件不能超过 2 GiB，所以分成两部分）：

   ```sh
   cat slateos-0.3.6-x86_64-linux.iso.part1 slateos-0.3.6-x86_64-linux.iso.part2 > slateos-0.3.6-x86_64-linux.iso
   sha256sum -c slateos-0.3.6-x86_64-linux.iso.sha256    # macOS：shasum -a 256 -c
   ```

   Windows 上：`copy /b slateos-0.3.6-x86_64-linux.iso.part1+slateos-0.3.6-x86_64-linux.iso.part2 slateos-0.3.6-x86_64-linux.iso`。ARM 版把 `x86_64` 换成 `aarch64` 即可。
2. 把镜像挂到虚拟机的光驱上，或写入 4 GB 以上的 U 盘。虚拟机需以 UEFI 方式启动，磁盘不小于 20 GB；发布前的测试使用 4 核、6 GB 内存和 32 GB 磁盘。
3. 从镜像启动。桌面出现后会给出 **Try SlateOS** 和 **Install SlateOS** 两个选择；安装之前，电脑上的任何内容都不会被改动。
4. 安装器的第一步是联网：列出附近的 Wi-Fi，输入密码即可加入；插网线或用手机 USB 共享网络也可以。随后依次询问磁盘、账户、Agent 如何连接模型、应用集合以及是否加密磁盘。镜像不含任何 Agent 程序，安装过程会下载 Claude Code 和 Codex。没有网络时仍可安装，但只有最小应用集合，并且在首次联网启动之前没有 Agent。

安装前请了解：

- SlateOS 处于 pre-alpha 阶段。它在虚拟机中安装和启动过（x86_64 使用 QEMU/KVM，ARM 使用 QEMU），真机上目前只在一台 PC（Intel 处理器和 Intel 无线网卡的 Dell 笔记本）上装成过；在那台机器上用 0.3.1 的第一次尝试暴露的问题，已在 0.3.3 修复；这台机器之后也通过在线更新升级过一次。**仍然建议先在虚拟机里体验。**
- 安装器会占用并清空你选择的整块磁盘，不支持与其他系统并存。清空之前它会先检查这台电脑能否装成：是否以 UEFI 方式启动，硬件所需的软件能否从网络取得或已在镜像中。
- 电脑需以 UEFI 方式启动，并关闭 Secure Boot。TPM 不必关闭：SlateOS 不使用它，加密磁盘在每次开机时询问口令。
- 驱动来自 NixOS 26.05 及可再分发固件：Intel 和 AMD 的显卡、常见的 Wi-Fi 与蓝牙芯片预期可用。NVIDIA 显卡使用开源驱动（nouveau），SlateOS 尚未在其上测试；需要非自由驱动的 Wi-Fi 芯片（部分 Broadcom）没有驱动。
- Agent 需要 Claude 订阅、ChatGPT 订阅，或你自己的模型 API key。

装好的系统会自行更新：发现新版本后，在当前系统旁边构建它，先试启动一次，失败则退回原版本。见[软件更新](docs/software-update.md)。

### 在 NixOS 系统上启用 SlateOS

在已有的 NixOS 机器或虚拟机上，完整桌面以 **flake 模块**的形式提供，包含 `x86_64-linux` 与 `aarch64-linux` 软件包输出。

在系统现有的 `flake.nix` 中添加 Slate 输入：

```nix
inputs.slate.url = "github:BenchGrid-dev/slate";
```

将 `slate` 加入 `outputs` 参数，并在现有 `nixosSystem` 配置的 `modules` 列表中添加以下内容，保留原有硬件与系统模块：

```nix
slate.nixosModules.default
{
  services.slate = {
    enable = true;
    desktop.enable = true;
    loginShellUsers = [ "alice" ]; # 替换为已有用户名。
  };
}
```

按原有 NixOS 流程重新构建系统，然后登录 sway 会话。这会启用 SlateOS 桌面配置，安装运行时与默认的 Claude Code 后端（它是非自由软件包：需要在配置中允许，或自行设置 `services.slate.agents`），启动用户服务，并将指定用户的登录 shell 设为 `slash`。在「设置 → AI」中登录后端，即可按 **Super+s** 开始使用。

该模块会在每次登录和每次升级后，为 Claude Code 链接随附的 OS Skills（`slate-skills` 用户服务），并根据当前机器的工具和发行版选择适用的 Skills。不使用该模块时，可在 `slash` 中手动安装：

```text
!slate skills install
```

面向 Codex 的自动 Skill 安装尚未实现。

完整模块选项、Agent 安装、快照根目录和系统配置路径见 [NixOS 部署指南](distro/README.md)。

### 从源码体验 shell

体验对话界面需要 Linux 或 macOS、稳定版 Rust 工具链、C 工具链与链接器，以及已安装、已登录且位于 `PATH` 中的 Claude Code 或 Codex CLI。

```sh
git clone https://github.com/BenchGrid-dev/slate.git
cd slate
cargo build --workspace
./target/debug/slash
```

默认后端为 Claude Code。如果使用 Codex，在第一个任务前输入 `/agent codex`。输入 `/help` 查看功能，输入 `/exit` 退出。

这种方式不会修改登录 shell 或桌面配置。配套的 `slated` 可用时，`slash` 会启动它。桌面控制需要兼容的 Linux Wayland 会话；文件恢复需要[下文](#执行与恢复)所述的 btrfs 配置。

后端选项与 shell 行为见 [slash 参考文档](crates/slash/README.md)。在安装了 Nix 的 Linux 系统上，`nix develop` 可进入仓库提供的开发环境，`nix build` 可构建运行时软件包。

## 系统架构

Slate 将用户界面、Agent 后端、执行策略与桌面控制拆分为相互协作的进程：

```text
Terminal                         Desktop prompt
   │                                   │
   └────────── slash / slash --serve ───┘
                         │
                Claude Code or Codex
                         │
              Backend integration points
                  ╱               ╲
      slate hooks / MCP       slate-desktop MCP
               │                      │
            slated             Wayland agent seat
      Policy · audit · undo    Capture · input · windows
               │                      │
        User-owned btrfs          sway / wlroots

          NixOS module · desktop profile · OS Skills
```

`slash` 也直接与 `slated` 通信，用于管理任务生命周期、记忆与审批界面。终端和桌面复用同一套运行时及守护进程服务，但各自建立独立的对话会话。基于 hook 的策略集成目前已在 Claude Code 后端实现。

| 组件 | 职责 |
| --- | --- |
| [`slash`](crates/slash) | 对话式 shell、后端适配、事件展示，以及供桌面客户端使用的 JSON-lines 接口。 |
| [`slated`](crates/slated) | 用户级守护进程，负责策略、审批、任务记录、审计日志、快照与记忆。 |
| [`slate`](crates/slate) | 管理 CLI、Agent hooks、MCP 工具与 OS Skills 安装。 |
| [`slate-desktop`](crates/slate-desktop) | Wayland 席位管理、窗口截图、输入、窗口管理与桌面 MCP 工具。 |
| [`slate-proto`](crates/slate-proto) | 本地进程通信共享的协议类型。 |
| [`slate-update`](crates/slate-update) | `slateos-update`：发现新版本，在运行中的系统旁构建它，并先试启动一次。 |
| [`skills/base`](skills/base) | 十三类任务指南：音量、亮度、显示、窗口与应用、网络、服务、系统配置、撤销、办公文档、邮件与日历、PDF、媒体播放、文本编辑。 |
| [`distro`](distro) | NixOS 模块、sway 配置、顶栏、启动器、通知、应用套件，以及 Python/GTK4 编写的输入框和设置应用。 |

运行时使用 **Rust** 编写。本地服务通过 Unix socket 通信，面向 Agent 的工具使用 **MCP**。设计依据与未决问题见[架构文档](docs/architecture.md)和[架构决策记录](docs/decisions/README.md)。

## 执行与恢复

当 Claude Code 与 `slated` 连接时，工具调用按策略分为三级：

| 级别 | 默认行为 |
| --- | --- |
| **Observe · 观察** | 以读取为主的操作直接执行，无需审批。 |
| **Reversible · 可逆** | 尝试创建任务快照，然后允许执行。 |
| **Confirm · 确认** | 执行前请求审批，已获批准或显式跳过审批的情况除外。 |

规则可在 `~/.config/slate/policy.toml` 中自定义；未知工具默认归为 Confirm。工具检查和执行结果通过 Agent 的 hooks 记录：Claude Code 的 hooks 在每次运行时传入，Codex 的 hooks 安装在系统级（`/etc/codex/hooks.json`，由 SlateOS 写入）。Codex 另外默认运行在它自己的沙箱里（不能联网、不能获得 root，只能写入当前目录之下）；可以在 设置 → AI 里关闭。

**Undo 恢复的是已记录任务范围内的本地文件。** 它依赖用户拥有的 btrfs 子卷及成功创建的快照，默认根目录为用户主目录，也可通过 `SLATE_SNAPSHOT_ROOT` 指定。它不能撤回远程操作、消息或任意应用状态。改动文件的任务在第一次改动前拍一张快照，结束时再拍一张，撤销只退回两者之间的变化：之后你新建或编辑的内容保持不变；任务改过、之后又被改动的文件保持原样，并在计划中列出。任务运行期间你在同一目录里做的改动算作任务的改动。`/undo` 会说明是哪个任务、列出每个路径，并在执行前询问。

快照不可用时，任务仍可执行。目前的策略层不构成隔离边界；独立 Agent 身份和更强的沙箱隔离仍在路线图中。`/auto on` 会显式跳过当前会话中的 Slate 审批提示。

实现细节见[策略参考](docs/policy.md)和[快照设计](docs/decisions/0006-privilege-free-snapshots.md)。

## 项目状态

当前开发基线为 **NixOS 26.05 + sway 1.12**。仓库包含单元测试与真实桌面环境下的端到端测试；自动化 CI 执行 Rust 格式检查、Clippy、构建和单元测试，并对两种架构的镜像求值；发布次版本前，还会在虚拟机中安装 x86_64 镜像、启动安装结果并对其执行一次系统更新。桌面与 Agent 集成测试需要配置好的机器，单独运行。

| 领域 | 当前已实现 | 下一步 |
| --- | --- | --- |
| Agent 交互 | Claude Code 与 Codex 适配；Claude 订阅或自己的 API 密钥（OpenAI 或 Anthropic 格式）；终端和桌面输入框；运行中的 shell 内会话续接。 | 跨输入框会话的对话历史。 |
| 桌面控制 | 独立 Agent 席位及其后台屏幕、无障碍树元素与动作（AT-SPI2）、按窗口截图、Unicode 输入、焦点验证、窗口排列及用户席位回退。 | 独立可见光标、合成器席位过滤和更多应用覆盖（Qt）。 |
| 任务控制 | Claude Code 与 Codex 的审批和工具审计、任务记录、记忆、btrfs 快照、限定范围的撤销，以及经用户授权的 root（sudo 与 polkit 通过桌面对话框向用户索要密码）。 | Agent 身份隔离。 |
| 发行版 | NixOS 模块、桌面配置、应用套件、设置应用、SlateOS 系统命令，以及 live/安装镜像（随每个 [release](https://github.com/BenchGrid-dev/slate/releases/latest) 提供下载，也可 `nix build .#iso`），带图形安装器和 `slateos-install`；安装和首次登录时配置 agent 并提供教程；系统更新支持试启动和回退，并从二进制缓存获取。 | 真机镜像测试。 |

**应用兼容性是当前工作的重点。** 在 Agent 席位先于应用创建的条件下，foot、Firefox、GTK3（Thunar）和 GTK4/libadwaita 应用已通过验证。Electron 与 Chromium 应用只绑定一个席位：由 Agent 在后台打开时绑定 Agent 席位，否则绑定用户席位，此时可使用元素动作或回退至用户席位。Flatpak 应用的表现取决于其工具包。没有无障碍树的应用（如微信）通过截图和指针操作。Qt 尚未测试。当前桌面集成面向 sway 及其所需的 Wayland 协议，不能直接替换为 GNOME、KDE 或 X11。

接下来的里程碑围绕兼容性、执行边界、无障碍能力和安装体验展开。详见[完整路线图](docs/roadmap.md)、[工具包兼容性记录](crates/slate-desktop/README.md#toolkit-compatibility)和[更新日志](CHANGELOG.md)。

## 参与贡献

SlateOS 涉及系统编程、桌面设计、Agent 集成和实际的 Linux 使用经验。以下方向尤其需要贡献：

- **兼容性：** 测试真实硬件、显示缩放和应用工具包，提供环境信息与可复现的问题描述。
- **桌面基础设施：** 改进 Wayland 输入、合成器集成，扩大 AT-SPI2 覆盖（Qt、Chromium/Electron、Flatpak）。
- **Agent 集成：** 扩展后端支持、审批流程和任务上下文。
- **OS Skills：** 记录日常任务的可靠执行方式，包括验证与恢复步骤，无需 Rust 经验。
- **产品与发行：** 改进输入框、设置、NixOS 打包、首次使用体验与文档。

从[贡献指南](CONTRIBUTING.md)和 [Issues](https://github.com/BenchGrid-dev/slate/issues) 开始。重大设计变更通过 [RFC 流程](docs/rfcs/README.md)讨论。

运行与 CI 一致的 Rust 检查：

```sh
cargo fmt --all -- --check
cargo clippy --workspace --all-targets -- -D warnings
cargo build --workspace
cargo test --workspace
```

涉及 shell、守护进程或桌面的改动，还需要在配置好的桌面环境中运行[端到端测试](tests/e2e/README.md)。社区参与遵循[行为准则](CODE_OF_CONDUCT.md)。

## 文档导航

| 文档 | 内容 |
| --- | --- |
| [NixOS 部署](distro/README.md) | 安装、模块选项、桌面配置与系统工具。 |
| [连接 agent](docs/agent-connection.md) | 订阅或自己的 API 密钥、provider 配置文件及两者的差异。 |
| [系统更新](docs/software-update.md) | 已安装的系统如何升级到新版本、试启动、回到上一版本。 |
| [Shell 参考](crates/slash/README.md) | 后端配置、shell 命令与会话行为。 |
| [桌面参考](crates/slate-desktop/README.md) | MCP 工具、Wayland 要求与工具包兼容性。 |
| [策略参考](docs/policy.md) | 审批分级与规则覆盖。 |
| [OS Skills](skills/README.md) | Skill 格式、安装与贡献规范。 |
| [架构](docs/architecture.md) · [决策记录](docs/decisions/README.md) | 系统设计及其依据。 |
| [路线图](docs/roadmap.md) · [更新日志](CHANGELOG.md) | 后续工作与版本历史。 |

## 许可证

Slate 使用 **GPL-3.0-or-later** 许可证，详见 [LICENSE](LICENSE)。
