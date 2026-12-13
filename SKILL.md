---
name: win-cli
description: Control native Windows desktop apps (Explorer, Settings, Calculator, Office, WhatsApp and other WebView2/WinUI apps, WinForms/Win32/UWP apps, installers, dialogs) from the shell with the `win` CLI over UI Automation. Use for ANY desktop app task before windows-mcp or screenshots. Text-only, runs in the background without taking the mouse or focus, so the user keeps using the PC. For web pages use the `web` CLI (web-cli skill) instead.
---

# win CLI

`win` is on PATH (PowerShell and Git Bash). Full reference: `README.md` next to this file. `win help` lists every command.

## Loop

1. `win list` to find the window. `<win>` can be its `w<id>`, part of the title, or the exe name.
2. `win tree <win> -i` gives refs only; plain `win tree <win>` includes text too. Big windows: `--region <ref>`.
3. Act: `win click c12`, `win type c4 "text" [--clear|--append] [--enter]`, `win select c7 "Option"`, `win scroll <win|ref> down`.
4. Check the result: `win find <win> <text>` or `win wait <win> <text>`. Don't re-dump the whole tree.
5. Batch known steps: `win do` with commands on stdin, one per line.

## Selectors: skip the tree when you know the label

Anywhere a ref goes you can write `<win>/<type:text>`, e.g. `win click "settings/button:Colors"`. Exact name beats prefix beats substring. A selector never guesses: two different matches is an error listing them with refs. It waits up to 3 s for the control to appear (`--t N`), and the output ends with what it hit (`-> [c12 button "Colors"]`). This turns a whole flow into one `win do` call.

## WhatsApp (send a message)

```
win do <<'EOF'
type "whatsapp/edit:Search or start a new chat" "Dad" --clear
click "whatsapp/dataitem:Dad" --real
type "whatsapp/edit:Type a message to Dad" "on my way" --clear --real
click "whatsapp/button:Send"
EOF
```
- Opening a chat and typing the message need `--real`: WhatsApp's web view ignores background input there. Search, buttons (Send, Back, clear) and reading work in the background.
- The message box is named after the open chat, so line 3 fails (and nothing is typed) if the wrong chat opened. Keep that check. `--clear` matters: WhatsApp keeps an old draft per chat, and `type` checks the box holds exactly your text before Send runs.
- Several chats match the name: the batch stops with the list. Rerun line 2 with more of the row text (`dataitem:Dad 10:01`) or a ref.
- The search box loses its name while it holds text; `win` remembers it once it has seen it empty. If line 1 can't find it, run `win click "whatsapp/button:End icon button"` (clears the search) and retry.
- Only send when the user asked for that exact message and recipient. Confirm with `win find whatsapp "on my way"` after sending.

## Settings

All background: `win launch "start ms-settings:"` (or `ms-settings:bluetooth` etc.), then click nav items (`settings/listitem:Bluetooth & devices`), type in `settings/edit:Search box` and click a suggestion. Comboboxes show their current choice (`="Dark"`); `win select <ref> <option>` changes it, toggles are `click`.

## When the tree is empty (games, canvas apps, custom-drawn UI)

Don't take a screenshot first. `win ocr <win>` prints the on-screen text with window coordinates (`"Play" @412,300`), then `win click <win> --at 412,300` clicks there in the background. Add `--real` only if the app ignores the background click. `win shot <win>` (a PNG path) is the last resort, when you really need to see pixels.

## Rules

- Everything runs in the background by default. Only add `--real` (real mouse/keyboard, takes focus) after a background action fails, and tell the user it will grab their screen.
- `(app grabbed focus, handed back)` in the output is fine: the guard already restored the user's window.
- Minimized UWP apps (Calculator, Settings, new Notepad) have no controls. Run `win restore <win>` first; it doesn't activate the window.
- `stale ref`: the app rebuilt that control, so run `find` or `tree` again.
- Browsers (Chrome, Opera, Edge) are not for `win`: use the `web` CLI. Electron/WebView2 apps (WhatsApp, VS Code, Obsidian, Discord...) do work.
- `ignored the background text` or `the keys went elsewhere`: the text did not land, and nothing was faked. Retry with `--real` or find the field again.
- Never close, send or type into windows the user didn't ask about. Save prompts appear as new controls: `win tree` after `close`.
- Broken? `win selftest` should print `selftest ok`.
