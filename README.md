<p align="center">
  <a href="https://slate.benchgrid.dev"><img src="distro/desktop/icons/slate.svg" width="96" alt="SlateOS"></a>
</p>

<h1 align="center">SlateOS</h1>

<p align="center">
  <strong>A Linux desktop built for humans and AI agents.</strong><br>
  Describe the task. Keep your workflow. Stay in control.
</p>

<p align="center">
  <a href="https://github.com/BenchGrid-dev/slate/releases/latest"><img src="https://img.shields.io/github/v/release/BenchGrid-dev/slate?label=release" alt="Latest release"></a>
  <a href="https://github.com/BenchGrid-dev/slate/actions/workflows/ci.yml"><img src="https://github.com/BenchGrid-dev/slate/actions/workflows/ci.yml/badge.svg" alt="Rust CI"></a>
  <a href="#project-status"><img src="https://img.shields.io/badge/status-pre--alpha-orange" alt="Status: pre-alpha"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-GPL--3.0--or--later-blue" alt="License: GPL-3.0-or-later"></a>
</p>

<p align="center">
  <a href="#getting-started">Get started</a> ·
  <a href="#a-look-around">Screenshots</a> ·
  <a href="docs/architecture.md">Architecture</a> ·
  <a href="docs/roadmap.md">Roadmap</a> ·
  <a href="CONTRIBUTING.md">Contribute</a> ·
  <a href="README.zh-CN.md">简体中文</a>
</p>

<p align="center">
  <img src="docs/images/desktop.webp" alt="The SlateOS desktop while the agent works: a text editor with the person's notes, the Slate prompt following the task, and a window mirroring the agent's own screen, where it types a list in LibreOffice Writer">
</p>

<p align="center">
  <sub>Asked for a packing list, the agent opened LibreOffice Writer on a screen of its own and types there with its own keyboard and pointer; your editor stays yours.<br>The window on the right mirrors the agent's screen, and the prompt in the corner follows what it does.</sub>
</p>

---

**SlateOS is an open-source, agent-native Linux desktop built on NixOS.** It brings natural-language interaction, background computer use, and task-level controls into one system. Your agent can work across the terminal, desktop applications, and system configuration using the same environment you do.

The central idea is simple: **an agent should have its own place on your desktop.** Slate gives it a dedicated Wayland input seat, connects it to the command line and applications, and provides infrastructure for approvals, audit records, and filesystem recovery. You choose the agent backend; Slate provides the environment in which it works.

The repository contains both the Slate runtime and the SlateOS desktop configuration. You can start with the conversational shell or deploy the integrated desktop.

> **Project status:** Pre-alpha · current version **0.3.6**. The core workflow runs end to end on the development system. Hardware and application compatibility are still being expanded; the live image installs SlateOS with a graphical installer, tested in virtual machines (x86_64 and aarch64) and installed on one PC so far. See [project status](#project-status) for current boundaries.

## A look around

<table>
  <tr>
    <td width="50%"><img src="docs/images/agent-screen.webp" alt="The agent's own screen: LibreOffice Writer with a packing list being typed"></td>
    <td width="50%"><img src="docs/images/ask-page.webp" alt="The Slate prompt answering a question about the web page open in Firefox"></td>
  </tr>
  <tr>
    <td><strong>The agent's own screen</strong>, at the moment shown above: a second output of your session that you never have to look at. The AI workspace mirrors it, and "show me" brings a window over to yours.</td>
    <td><strong>Super+S asks about what is in front of you.</strong> The request goes out together with the window you are looking at, so a summary of this page took one turn and 3.5 seconds.</td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/images/approval.webp" alt="An approval card in the Slate prompt: the command, the reason, and Allow, Always this task, Deny"></td>
    <td width="50%"><img src="docs/images/undo.webp" alt="slash in a terminal: a task that sorts files into folders, a file made afterwards, then /undo with its plan and its question; the later file stays"></td>
  </tr>
  <tr>
    <td><strong>What undo could not bring back is asked about first.</strong> The card shows the command and the reason (here, a deletion outside the snapshotted folder), with Allow, Always this task and Deny.</td>
    <td><strong>A task in the terminal, and its way back.</strong> <code>slash</code> takes plain requests and shell commands in one place; <code>/undo</code> lists what a task changed, asks, and restores it from a btrfs snapshot; what was made after the task (here <code>todo.txt</code>) stays.</td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/images/installer.webp" alt="The SlateOS installer, step 3 of 5: Connect your agent"></td>
    <td width="50%"><img src="docs/images/settings.webp" alt="Settings, AI: the Safeguards section and what the agent may do while the screen is locked"></td>
  </tr>
  <tr>
    <td><strong>The image starts into the desktop, and you install from there.</strong> The installer's third step connects the agent: a Claude subscription, a ChatGPT subscription, or an API key of your own.</td>
    <td><strong>Safeguards take your password.</strong> Bypassing approvals, Codex's sandbox and what the agent may do behind the lock screen are system settings, so the agent cannot change them itself.</td>
  </tr>
</table>

Screenshots are of SlateOS 0.3 on the development system and, for the installer, of the 0.3.0 image in a virtual machine: cropped, with nothing added.

## Why SlateOS

### A shared desktop, independent input

The agent gets its own pointer, keyboard, and focus through a dedicated Wayland seat, and its own background screen: windows it opens for a task live on a second, unseen output until you ask to see them, while tasks about what you are doing happen on your screen. In compatible applications, it can work while you continue typing elsewhere. It sees applications through the accessibility tree first (elements by role and name, text as text, actions without a pointer) and through per-window screenshots second; focus-verified typing lets it inspect the result of an action.

For applications that require the user's seat, Slate provides an explicit fallback: the panel displays **controlling**, and **Esc** takes control back. Application support and backend approval differences are documented [below](#project-status).

### Your agent, integrated into the system

Slate launches the official **Claude Code** or **Codex** CLI and integrates through their headless interfaces and available extension points. With a subscription, authentication and model access remain with your chosen backend. You can also connect **an API key of your own**, in OpenAI's or Anthropic's format (an address, a key, a model): Claude Code then talks to a gateway on your machine, which holds the key and reaches your service, and approvals, audit and undo work the same. The installer and the first login ask which; Settings → AI changes it. SlateOS's image contains neither CLI: each computer downloads them when it is installed, or later from Settings → AI. See [connecting the agent](docs/agent-connection.md).

### A shell for both intent and commands

`slash` accepts natural-language tasks, built-in commands, and ordinary shell commands in the same interface. Your bash or zsh remains available, and output from manual commands becomes context for the next agent turn. The desktop prompt uses the same runtime through `slash --serve`; a line that starts with `!` there opens a terminal that runs the command.

### Controls that live alongside execution

`slated` provides task records, configurable approval tiers, persistent memories, and btrfs-based file recovery. OS Skills describe how to perform common system tasks, favoring CLI tools, D-Bus, and configuration files before GUI interaction. The current level of enforcement depends on the backend; see [execution and recovery](#execution-and-recovery).

## The workflow

Open the desktop prompt with **Super+s**, or start `slash` in a terminal. Example requests:

```text
What is using the most disk space in this directory?
Open the report in Downloads with Firefox.
Arrange Firefox and the terminal side by side.
Set the volume to 30%.
```

In the terminal, the input format determines how a line is handled:

| Input | Behavior |
| --- | --- |
| Plain text | Send a task to the active agent. |
| `!git status` | Run a command in your underlying shell; retain its output as context. |
| `/help` | Show shell commands. |
| `/agent codex` | Switch to the Codex backend (`/agent claude` switches back). |
| `/model` | Inspect or change the backend model. |
| `/audit` | Inspect recent audit records from `slated`. |
| `/undo --preview` | Show which task would be undone and every file it would restore, delete or leave. |
| `/undo` | Show the same plan, ask, and apply it on a yes. |

The desktop prompt streams activity, presents supported approval requests as buttons, and shows results without taking keyboard focus. Settings (**Super+,**) covers display, sound, network, memories, and agent preferences.

## Getting started

| You have | Start with |
| --- | --- |
| A Mac with Apple Silicon, or Linux with KVM, and ten minutes | [The virtual machine](#try-slateos-in-a-virtual-machine): SlateOS installed already, nothing to set up but the agent. |
| A virtual machine or a PC to give to SlateOS | [The image](#install-slateos-from-the-image): it starts into the desktop, and you install from there. |
| A NixOS system | [The flake module](#add-slateos-to-a-nixos-system). |
| Linux or macOS and a Rust toolchain | [The shell alone, from source](#try-the-shell-from-source). |

### Try SlateOS in a virtual machine

Each release also carries SlateOS installed on a virtual disk: start it and the desktop is there. The release's own installer made it from the image, so it is the system an installation makes, with three differences for trying it: the session starts with the machine (automatic login), the redistributable firmware is left out (a virtual machine has no hardware that needs it), and there is no agent program yet.

| Your computer | Download | Start it with |
| --- | --- | --- |
| A Mac with Apple Silicon | `slateos-0.3.6-aarch64-utm.zip` | [UTM](https://mac.getutm.app/) 4 or later |
| A PC with Linux and KVM (x86_64) | `slateos-0.3.6-x86_64.qcow2` | QEMU, or virt-manager with UEFI firmware |

One line in a terminal downloads the one for your computer from the latest release, checks it and, on a Mac, opens it in UTM:

```sh
curl -fsSL https://raw.githubusercontent.com/BenchGrid-dev/slate/main/distro/release/get-vm.sh | sh
```

Or by hand:

1. Download it and its `.sha256`. Where the release has it in two parts (`.part1`, `.part2`: a release file may not be larger than 2 GiB), join them first, as for the image below:

   ```sh
   cat slateos-0.3.6-aarch64-utm.zip.part1 slateos-0.3.6-aarch64-utm.zip.part2 > slateos-0.3.6-aarch64-utm.zip
   shasum -a 256 -c slateos-0.3.6-aarch64-utm.zip.sha256    # Linux: sha256sum -c
   ```

2. On a Mac, open the zip (Finder unpacks it) and double-click `SlateOS.utm`: UTM adds it to its list. Press its play button. On Linux, start the disk with UEFI firmware and a virtio display, for example:

   ```sh
   qemu-system-x86_64 -enable-kvm -machine q35 -cpu host -smp 4 -m 4G \
     -bios /usr/share/ovmf/OVMF.fd -vga none -device virtio-vga -display gtk \
     -device qemu-xhci -device usb-tablet -nic user,model=virtio-net-pci \
     -drive file=slateos-0.3.6-x86_64.qcow2,if=virtio
   ```

   (The firmware's path depends on the distribution: the `ovmf` or `edk2-ovmf` package.) In virt-manager: import an existing disk image, and before it starts choose UEFI under Overview, Firmware.

Once it runs, the desktop is the user `slate`'s, whose password is `slate`: the lock screen, `sudo` and the download of the agent's program ask for it. Change it with `passwd` in a terminal. The welcome asks how the agent reaches a model (a Claude subscription, a ChatGPT subscription or an API key) and downloads the program that needs.

The machine has 4 GB of memory, which UTM's settings for it can raise (Firefox and the agent at once run better with 6 GB), and a disk that grows up to 64 GB as it fills. The virtual machine updates itself like an installed system ([software update](docs/software-update.md)). Its clock follows where it is: once the machine is online, the time zone is set from its internet address, so a VPN moves it (Settings, Date & Time turns that off or chooses a zone). A machine of 0.3.5 shows UTC and keeps it after the update until Set automatically is turned on there.

### Install SlateOS from the image

Each [release](https://github.com/BenchGrid-dev/slate/releases/latest) carries a live image for `x86_64` (most PCs) and `aarch64` (ARM, and virtual machines on Apple Silicon).

1. Download both parts of the image and its `.sha256`, then join the parts (a release file may not be larger than 2 GiB) and check the result:

   ```sh
   cat slateos-0.3.6-x86_64-linux.iso.part1 slateos-0.3.6-x86_64-linux.iso.part2 > slateos-0.3.6-x86_64-linux.iso
   sha256sum -c slateos-0.3.6-x86_64-linux.iso.sha256    # macOS: shasum -a 256 -c
   ```

   On Windows: `copy /b slateos-0.3.6-x86_64-linux.iso.part1+slateos-0.3.6-x86_64-linux.iso.part2 slateos-0.3.6-x86_64-linux.iso`. For ARM, the same with `aarch64` in place of `x86_64`.
2. Give the image to a virtual machine as its CD/DVD drive, or write it to a USB stick of 4 GB or more. The virtual machine starts in UEFI mode and has a disk of at least 20 GB; the release test uses 4 cores, 6 GB of memory and a 32 GB disk.
3. Start from it. The desktop comes up with **Try SlateOS** and **Install SlateOS**; nothing on the computer changes until you install.
4. The installer starts with the internet: it lists the Wi-Fi networks in range and joins one with its password; a network cable or a phone that shares its connection over USB works as well. Then it asks for the disk, your account, how the agent reaches a model, the applications and whether to encrypt the disk. The image holds no agent program: the installation downloads Claude Code and Codex. Without the internet SlateOS can still be installed, with the minimal applications and without an agent until it first starts with a network.

Before you install:

- SlateOS is pre-alpha. It has been installed and started in virtual machines (x86_64 under QEMU/KVM, ARM under QEMU) and, so far, on one PC: a Dell laptop with an Intel processor and Intel Wi-Fi, after the first attempt there, with 0.3.1, found faults that are fixed since 0.3.3; that laptop has since taken an update over the air. **A virtual machine is still the place to try it.**
- The installer takes the whole disk you choose and erases it. It does not install next to another system. Before it erases anything it checks that the installation can work on this computer: that it started in UEFI mode, and that what its hardware needs comes from the internet or is on the image.
- The computer has to start in UEFI mode, with Secure Boot turned off. A TPM can stay on: SlateOS does not use it, and an encrypted disk asks for its passphrase at every start.
- Drivers are those of NixOS 26.05 with the redistributable firmware: graphics from Intel and AMD and the common Wi-Fi and Bluetooth chips are expected to work. NVIDIA cards run on the open driver (nouveau), which SlateOS has not been tried with, and Wi-Fi chips that need a non-free driver (some Broadcom) have none.
- The agent needs a Claude subscription, a ChatGPT subscription or a model API key of your own.

An installed system updates itself: it finds a newer release, builds it beside the running one, starts it once on trial and goes back if that fails. See [software update](docs/software-update.md).

### Add SlateOS to a NixOS system

On a NixOS machine or VM you already run, the integrated desktop is a **flake module**, with package outputs for `x86_64-linux` and `aarch64-linux`.

Add the Slate input to your system's existing `flake.nix`:

```nix
inputs.slate.url = "github:BenchGrid-dev/slate";
```

Include `slate` in your `outputs` arguments and add the following entries to the `modules` list of your existing `nixosSystem` configuration, keeping your hardware and system modules:

```nix
slate.nixosModules.default
{
  services.slate = {
    enable = true;
    desktop.enable = true;
    loginShellUsers = [ "alice" ]; # Replace with an existing user.
  };
}
```

Rebuild using your usual NixOS workflow and log in to the sway session. This enables the SlateOS desktop profile, installs the runtime and the default Claude Code backend (an unfree package: your configuration allows it, or sets `services.slate.agents`), starts the user services, and sets `slash` as the selected user's login shell. Sign in to the backend from **Settings → AI**, then press **Super+s**.

The module links the bundled OS Skills for Claude Code at every login and again after each upgrade (the `slate-skills` user service), selected according to the tools and distribution available on the machine. Outside the module, link them from within `slash`:

```text
!slate skills install
```

Automatic skill installation for Codex is not yet implemented.

See the [NixOS setup guide](distro/README.md) for all module options, agent installation, snapshot roots, and system configuration paths.

### Try the shell from source

To explore the conversational interface, use Linux or macOS with a stable Rust toolchain, a C toolchain/linker, and an installed, authenticated Claude Code or Codex CLI on `PATH`.

```sh
git clone https://github.com/BenchGrid-dev/slate.git
cd slate
cargo build --workspace
./target/debug/slash
```

The default backend is Claude Code. If you use Codex, enter `/agent codex` before your first task. Type `/help` to explore, or `/exit` to leave.

This runs the shell without changing your login shell or desktop. `slash` starts the companion `slated` daemon when available. Desktop control requires a compatible Linux Wayland session; file recovery requires the btrfs setup described [below](#execution-and-recovery).

For backend options and shell behavior, see the [slash reference](crates/slash/README.md). On Linux with Nix, `nix develop` provides the repository's development environment, and `nix build` builds the runtime package.

## Architecture

Slate separates the user interface, agent backend, execution policy, and desktop control into cooperating processes:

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

`slash` also talks directly to `slated` for task lifecycle, memories, and the approval UI. The terminal and desktop use the same runtime and shared daemon services; each starts its own conversation session. Hook-based policy integration is currently implemented for Claude Code.

| Component | Responsibility |
| --- | --- |
| [`slash`](crates/slash) | Conversational shell, backend adapters, event rendering, and the JSON-lines interface for desktop clients. |
| [`slated`](crates/slated) | Per-user daemon for policy, approvals, task records, audit logs, snapshots, and memories. |
| [`slate`](crates/slate) | Management CLI, agent hooks, MCP tools, and OS Skills installation. |
| [`slate-desktop`](crates/slate-desktop) | Wayland seat ownership, window capture, input, window management, and desktop MCP tools. |
| [`slate-proto`](crates/slate-proto) | Shared protocol types for local process communication. |
| [`slate-update`](crates/slate-update) | `slateos-update`: finds a newer release, builds it beside the running system, starts it once on trial. |
| [`skills/base`](skills/base) | Thirteen task guides: audio, brightness, displays, windows and applications, networking, services, system configuration, undo, office documents, mail and calendar, PDFs, media playback, text editing. |
| [`distro`](distro) | NixOS module, sway profile, panel, launcher, notifications, the application suite, and Python/GTK4 prompt and settings applications. |

The runtime is written in **Rust**. Local services communicate over Unix sockets; agent-facing tools use **MCP**. See the [architecture document](docs/architecture.md) and [architecture decisions](docs/decisions/README.md) for design rationale and open questions.

## Execution and recovery

With Claude Code and `slated` connected, tool calls are classified into three policy tiers:

| Tier | Default behavior |
| --- | --- |
| **Observe** | Allow read-oriented operations without an approval prompt. |
| **Reversible** | Attempt a task snapshot, then allow the operation. |
| **Confirm** | Request approval before proceeding, unless approval has already been granted or bypassed. |

Rules can be customized in `~/.config/slate/policy.toml`; unknown tools default to Confirm. Tool checks and results are recorded through the agent's hooks: Claude Code's, given for each run, and Codex's, installed for the system (`/etc/codex/hooks.json`, which SlateOS writes). Codex additionally starts inside its own sandbox (no network, no root, writes only under the current directory); Settings, AI lifts it.

**Undo restores local files within a recorded task's scope.** It requires a successful snapshot of a user-owned btrfs subvolume, normally the home directory or `SLATE_SNAPSHOT_ROOT`. It does not reverse remote actions, messages, or arbitrary application state. A task that changes files is snapshotted before its first change and again when it ends, and undo takes back what changed between the two: what you made or edited afterwards stays, and a file the task changed that changed again is left as it is and named. Changes you made in the same folders while the task was running count as the task's. `/undo` names the task, lists every path and asks before it applies anything.

Tasks can still run when snapshots are unavailable. The current policy layer is not an isolation boundary: a separate agent identity and stronger sandboxing remain on the roadmap. `/auto on` explicitly bypasses Slate approval prompts for the session.

Read the [policy reference](docs/policy.md) and [snapshot design](docs/decisions/0006-privilege-free-snapshots.md) for details.

## Project status

The current development baseline is **NixOS 26.05 with sway 1.12**. The repository includes unit tests and real-desktop end-to-end suites; automated CI runs Rust formatting, Clippy, builds, and unit tests, and evaluates both images; before a minor release it also installs the x86_64 image in a virtual machine, boots the result and updates it. Desktop and agent integration tests require a configured machine and are run separately.

| Area | Available today | Next steps |
| --- | --- | --- |
| Agent interface | Claude Code and Codex adapters; a Claude subscription or an API key of your own (OpenAI or Anthropic format); terminal and desktop prompt; session resume within a running shell. | Conversation history across prompt sessions. |
| Desktop control | Dedicated agent seat with its own background screen, accessibility-tree elements and actions (AT-SPI2), per-window capture, Unicode input, focus verification, window arrangement, and user-seat fallback. | Ghost cursor, compositor seat filtering, broader app coverage (Qt). |
| Task controls | Approval broker and tool audit for Claude Code and Codex, task records, memories, btrfs snapshots, scoped undo, and consented root (sudo and polkit ask the person through a dialog). | Agent identity isolation. |
| Distribution | NixOS module, desktop profile, application suite, settings app, SlateOS system commands, live/installer image (attached to each [release](https://github.com/BenchGrid-dev/slate/releases/latest), or `nix build .#iso`) with a graphical installer and `slateos-install`, agent setup and a tutorial at installation and first login, software update with a trial start and a way back, from a binary cache. | Image testing on real hardware. |

**Application compatibility matters.** The agent seat has been verified with foot, Firefox, GTK3 (Thunar), and GTK4/libadwaita applications when the seat exists before the application starts. Electron and Chromium applications bind a single seat: the agent's when it opens them in the background, yours otherwise, where element actions or the user-seat fallback remain. Flatpak applications behave as their toolkit does. Applications without an accessibility tree (WeChat) are driven through screenshots and the pointer. Qt is untested. The current desktop integration targets sway and its required Wayland protocols; it is not a drop-in GNOME, KDE, or X11 integration.

The next milestones focus on compatibility, execution boundaries, accessibility, and installation. See the [full roadmap](docs/roadmap.md), [toolkit compatibility notes](crates/slate-desktop/README.md#toolkit-compatibility), and [changelog](CHANGELOG.md).

## Contributing

SlateOS brings together systems programming, desktop design, agent integration, and practical Linux knowledge. Contributions are especially useful in these areas:

- **Compatibility:** test real hardware, display scaling, and application toolkits; report the environment and reproducible behavior.
- **Desktop infrastructure:** improve Wayland input, compositor integration, and AT-SPI2 accessibility.
- **Agent integration:** extend backend support, approval flows, and task context.
- **OS Skills:** document reliable ways to complete everyday tasks, including verification and recovery. No Rust required.
- **Product and distribution:** improve the prompt, settings, NixOS packaging, onboarding, and documentation.

Start with the [contribution guide](CONTRIBUTING.md) and [open issues](https://github.com/BenchGrid-dev/slate/issues). Substantial design changes use the [RFC process](docs/rfcs/README.md).

To run the Rust checks used by CI:

```sh
cargo fmt --all -- --check
cargo clippy --workspace --all-targets -- -D warnings
cargo build --workspace
cargo test --workspace
```

Changes affecting the shell, daemon, or desktop also need the [end-to-end tests](tests/e2e/README.md) on a configured desktop. Community participation follows the [Code of Conduct](CODE_OF_CONDUCT.md).

## Documentation

| Guide | Contents |
| --- | --- |
| [NixOS setup](distro/README.md) | Installation, module options, desktop configuration, and system tools. |
| [Connecting the agent](docs/agent-connection.md) | A subscription or an API key of your own, the provider file, and what differs. |
| [Software update](docs/software-update.md) | How an installed system moves to a new release, the trial start, going back. |
| [Shell reference](crates/slash/README.md) | Backend configuration, shell escapes, and session behavior. |
| [Desktop reference](crates/slate-desktop/README.md) | MCP tools, Wayland requirements, and toolkit compatibility. |
| [Policy reference](docs/policy.md) | Approval tiers and rule overrides. |
| [OS Skills](skills/README.md) | Skill format, installation, and contribution conventions. |
| [Architecture](docs/architecture.md) · [Decisions](docs/decisions/README.md) | System design and its rationale. |
| [Roadmap](docs/roadmap.md) · [Changelog](CHANGELOG.md) | Planned work and release history. |

## License

Slate is licensed under **GPL-3.0-or-later**. See [LICENSE](LICENSE).
