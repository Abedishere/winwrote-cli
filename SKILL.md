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

## When the tree is empty (games, canvas apps, custom-drawn UI)

Don't take a screenshot first. `win ocr <win>` prints the on-screen text with window coordinates (`"Play" @412,300`), then `win click <win> --at 412,300` clicks there in the background. Add `--real` only if the app ignores the background click. `win shot <win>` (a PNG path) is the last resort, when you really need to see pixels.

## Rules

- Everything runs in the background by default. Only add `--real` (real mouse/keyboard, takes focus) after a background action fails, and tell the user it will grab their screen.
- `(app grabbed focus, handed back)` in the output is fine: the guard already restored the user's window.
- Minimized UWP apps (Calculator, Settings, new Notepad) have no controls. Run `win restore <win>` first; it doesn't activate the window.
- `stale ref`: the app rebuilt that control, so run `find` or `tree` again.
- Browsers (Chrome, Opera, Edge) don't expose page content here: use the `web` CLI. Electron/WebView2 apps (WhatsApp, Teams...) usually do.
- Never close, send or type into windows the user didn't ask about. Save prompts appear as new controls: `win tree` after `close`.
- Broken? `win selftest` should print `selftest ok`.
