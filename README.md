<div align="center">

<img src="assets/logo.svg" alt="WINWROTE" width="85%">

## The CLI alternative to Windows MCP

#### *Screenshots are for humans. Agents get the control tree.*

**Token-lean Windows app control for AI agents, in the background, while you keep using your PC.**

[![License: MIT](https://img.shields.io/badge/license-MIT-f7d031?style=for-the-badge&labelColor=0d1117)](LICENSE)
[![Python](https://img.shields.io/badge/python-%E2%89%A53.10-f5a623?style=for-the-badge&logo=python&logoColor=white&labelColor=0d1117)](https://python.org)
[![UI Automation](https://img.shields.io/badge/UI_Automation-native-f5a623?style=for-the-badge&labelColor=0d1117)](https://learn.microsoft.com/windows/win32/winauto/entry-uiauto-win32)
[![Selftest](https://img.shields.io/badge/selftest-29%2F29-ef6c2b?style=for-the-badge&labelColor=0d1117)](selftest.py)

![Windows](https://img.shields.io/badge/Windows_10%2F11-161b22?style=flat-square&logo=windows&logoColor=f5a623)
![Win32](https://img.shields.io/badge/Win32-161b22?style=flat-square)
![WinForms](https://img.shields.io/badge/WinForms-161b22?style=flat-square)
![UWP](https://img.shields.io/badge/UWP-161b22?style=flat-square)
![Claude Code](https://img.shields.io/badge/Claude_Code_skill-161b22?style=flat-square&logo=anthropic&logoColor=f5a623)

[Install](#-install) · [Quick start](#-quick-start) · [Commands](#-commands) · [vs Windows MCP](#-why-not-windows-mcp) · [How it works](#-how-it-works)

Sibling of [**playwrote**](https://github.com/Abedishere/playwrote-cli), the same idea for the browser.

</div>

---

Desktop-control MCPs drive Windows like a human would: screenshots, mouse moves, keystrokes. That's slow, every step costs an image or a giant state dump, and while it runs you can't touch your own mouse.

**winwrote** gives your agent a shell command, `win`. It reads an app's real control tree through Windows UI Automation, hands back short refs like `c12`, and presses buttons, ticks boxes and fills fields **without moving your mouse or taking focus**.

> [!NOTE]
> Not affiliated with Microsoft or the Windows MCP project.

## ✨ Highlights

|  |  |
|---|---|
| 🪶 **Token-lean** | The whole Windows Calculator is about 1.5k characters of text. No screenshots needed. |
| 👻 **Background by default** | Clicks, typing and selects go through UI Automation patterns and window messages. Your mouse stays yours. |
| 🛡️ **Focus guard** | If an app grabs focus anyway, `win` hands it straight back and says so. |
| ⚡ **One round trip per read** | The whole control tree comes back in a single cross-process call (UIA cache requests). Actions find their control directly by RuntimeId. |
| 🚀 **Fast** | About 0.17 s per click or type and 0.27 s per tree read, Python startup included. Refs are found by their UIA RuntimeId, not by re-reading the whole window. |
| 🧩 **Works across UI stacks** | Tested on Win32, WinForms, UWP, WinUI 3 and WebView2 (WhatsApp). Anything exposing UI Automation should work. |
| 🔤 **OCR instead of screenshots** | For canvas apps and games: `win ocr` returns text with coordinates from the built-in Windows OCR, and `win click --at` clicks there. |
| 🔁 **Batching + selectors** | `win do` runs a sequence in one tool call, and `<win>/<type:text>` selectors (`"whatsapp/button:Send"`) stand in for refs, so a whole flow needs no tree read. Selectors never guess: two different matches is an error. |

## 🚀 Install

```bash
git clone https://github.com/Abedishere/winwrote-cli
pip install comtypes pywin32 pillow
python winwrote-cli/win.py selftest      # -> selftest ok (29/29)
```

Put a shim on your PATH so agents can call `win`:

- `win.cmd`: `@python "C:\path\to\winwrote-cli\win.py" %*`
- `win` (Git Bash): `#!/bin/sh` + `exec python "/c/path/to/winwrote-cli/win.py" "$@"`

## ⚡ Quick start

```console
$ win launch calc
ok wc0044 "Calculator" applicationframehost.exe

$ win tree calculator -i
window "Calculator":
  [c2832 text "Display is 0"]
  group "Standard operators":
    [c2847 button "Divide by"] [c2848 button "Multiply by"] [c2849 button "Minus"] [c2850 button "Plus"] [c2851 button "Equals"]
  group "Number pad":
    [c2852 button "Zero"] [c2853 button "One"] [c2854 button "Two"] ...

$ win do <<'EOF'
click c2853
click c2854
click c2848
click c2859
click c2851
EOF

$ win find calculator "Display is"
[c2870 text "Display is 84"]
```

## 🧰 Commands

| Command | What it does |
|---|---|
| `win list` | Open windows: `w<id> "title" app.exe`, with `*` marking the foreground |
| `win tree <win>` | The window's controls as an outline with refs (`-i` = refs only) |
| `win tree <win> --region <ref>` | Just one part of the window |
| `win find <win> <text>` | Find controls, e.g. `win find notepad button:Save` |
| `win click <ref> [--right]` | Clicks in the background (Invoke / Toggle / Select / Expand, or opens the context menu) |
| `win click <win> --at x,y` | Clicks at window coordinates (from `ocr` or `shot`): through the control found there in the tree if there is one, else a posted click. Both run in the background |
| `win type <ref> <text> [--clear] [--append] [--enter]` | Fills a field in the background (sliders take a number) |
| `win select <ref> <option>` | Picks a combobox, list or tab item |
| `win key <win\|ref> <Enter\|ctrl+s\|...>` | Sends a key (modifiers need `--real`) |
| `win scroll <win\|ref> [up\|down\|left\|right\|into] [--n N]` | Scrolls a list or document (`into` scrolls a ref into view) |
| `win text <win>` | All visible text, including document bodies |
| `win wait <win> [text\|gone:text]` | Waits for a window or some text |
| `win launch <command>` | Starts an app and prints its new window |
| `win focus\|min\|max\|restore\|close <win>` | Window management |
| `win ocr <win\|ref>` | On-screen text with coordinates, via Windows OCR. No image goes to the agent |
| `win shot <win\|ref>` | Screenshot to a PNG path. Works even behind other windows |
| `win do` | Runs many commands in one call (one per line, from stdin) |
| `<win>/<type:text>` | A selector, usable wherever a ref is. Exact > prefix > substring, waits up to 3 s (`--t`), errors on ties |

`<win>` can be the id from `win list`, part of the title, or the exe name (`notepad`, `calc`).

**`--real`** on `click`, `type` or `key` uses the actual mouse and keyboard, for the odd control with no automation support. It takes focus, and the output says so.

No control tree (games, canvas apps)? `win ocr <win>` then `win click <win> --at x,y`. Reach for `win shot` only when you need pixels.

## 🥊 Why not Windows MCP?

| | Desktop MCPs | **winwrote** |
|---|---|---|
| How it sees the app | Screenshots and/or full state dumps | Compact control outline with refs |
| How it acts | Moves the mouse, types keys | UI Automation patterns, window messages |
| Can you use your PC meanwhile? | Not really | Yes. Focus is guarded |
| Cost per step | An image, or thousands of tokens | One line: `ok` |
| Canvas apps, games, custom-drawn UIs | ✅ via screenshots | ✅ via `ocr` (text + coordinates) and `click --at` |

## 🤖 Using it from an agent

Add this to `CLAUDE.md`, `AGENTS.md` or your system prompt:

> For desktop apps, use the `win` CLI. `win list`, then `win tree <app> -i`, then act on refs with `win click`/`win type`. Only use `--real` when a background action fails.

Claude Code skill: [`SKILL.md`](SKILL.md).

## 🔬 How it works

```mermaid
flowchart LR
  A["win click c12"] --> B[win.py]
  B --> C["~/.win-cli/state.json: c12 = window + RuntimeId"]
  C --> D["UIA: fetch the window tree in one cached call"]
  D --> E["match the RuntimeId"]
  E --> F["Invoke / Toggle / SelectionItem pattern"]
  F --> G["print: ok"]
```

<details>
<summary><b>More detail</b></summary>

- **Typed text is checked.** `type` reads the field back; if the app dropped the text you get an error, never a fake `ok`.
- **Electron apps** (VS Code, Obsidian, Discord) build their page tree only after the first query, so the first read re-reads for up to 1 s.
- **Refs are UIA RuntimeIds.** They stay the same across calls while the control exists. If the app rebuilt it, the ref is matched again by type, name and AutomationId. Failing that, you get `stale ref`.
- **Classic Win32 controls** get special handling. UIA's built-in Win32 proxy focuses a control before acting on it, so edits are filled with `WM_SETTEXT` and comboboxes with `CB_SETCURSEL` plus `CBN_SELCHANGE`. No focus change.
- **Folding.** If the outline fits the budget (8000 chars by default), you get all of it. Otherwise runs of same-type siblings collapse into `…+N similar`, and `--expand <ref>` opens them.
- **Screenshots** use `PrintWindow` with `PW_RENDERFULLCONTENT`, so covered windows still capture. `ocr` runs that image through `Windows.Media.Ocr` in a PowerShell child process: no extra install. DPI-unaware apps are scaled back up, so `ocr` coordinates match the real controls.
- **Hung providers.** Some hosts (WinUI 3 panes in WhatsApp) make the one-call tree fetch fail after ~3 s. Those branches are read level by level instead, and the failing class is skipped for the rest of that read.
- **Focus.** `AutoSetFocus` is off on the UIA client. Left on, every action first tries to focus the target and stalls exactly 2 s when the window is in the background.

</details>

## 🚧 Limits

- **Minimized UWP apps** (Calculator, Settings, the new Notepad) are suspended by Windows and expose no controls. Keep them open, even behind other windows. Classic Win32 and WinForms apps work while minimized.
- **Browsers** (Chrome, Opera, Edge) only expose page content while they think a screen reader runs, and turn it off again later; `win tree` says so when the page is hidden. Use [playwrote](https://github.com/Abedishere/playwrote-cli) for anything web. Electron and WebView2 apps usually do expose it.
- **Canvas-drawn UIs** (games): `ocr` + `click --at`. Some apps ignore posted clicks: add `--real`. A posted double-click can bring a WinForms window to the front.
- **Elevated apps** need `win` to run elevated too, which is a Windows UIPI rule.

## 📄 License

[MIT](LICENSE)

## Support

Free and open source, and it stays that way. If it saves you time, you can [sponsor me on GitHub](https://github.com/sponsors/Abedishere).

<div align="center">
<sub>Made for agents. Readable by humans.</sub>
</div>
