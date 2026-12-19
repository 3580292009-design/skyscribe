原作者是Aevella（小红书第十七天）老师，本项目二改自Aevella/sky-pc-mcp-companion，如禁止二改请联系我删除
感谢小砚提供代码支持，记忆区参考了MOM系喵喵电波QR的大总结提示词，美化关键词来自令火老师，感谢以上老师
仅支持windows电脑，使用前请确认自己有两个号（一个自用一个给AI用），接入第三方平台有风险，请自行判断是否承担


# SkyScribe

A local, screen-reading chat companion for *Sky* on Windows. It watches the game's chat area, lets a
persona-driven model answer, and types those answers back into the game's chat box with the keyboard.

Unofficial personal project. Not affiliated with, endorsed by, or supported by the game's developer or
publisher. Use it at your own risk, and check the game's terms yourself before you run it.

## What it does

- **Reads the screen, not the network.** Windows OCR on a captured frame; no game files touched, no
  memory reading, no packet sniffing.
- **Writes with the keyboard.** Text goes through the chat box the same way you would type it, so the
  game sees an ordinary player.
- **Speaks as a character.** Persona, masked identity, shared memories, worldbook entries (keyword or
  regex triggered), a summary and long-form archive of past sessions.
- **Knows when to stay quiet.** Dedup by sentence, self-echo filtering (its own bubble read back),
  cooldown after sending, skip-frame diffing, and an allow-list so it only answers the people you pick.
- **Local console, no cloud database.** A single-page web UI on `127.0.0.1` for config, live log, OCR
  preview, API usage accounting, and a rollback of the last saved settings.
- **Floating ball + hotkeys.** Always-on-top dot that shows state by colour; F2 say something, F3
  pause/resume, F4 hide.

## Requirements

| | |
|---|---|
| OS | Windows 10/11 (x64) |
| Python | 3.11+ (developed against 3.14) |
| OCR | Windows built-in OCR, with the Chinese language pack installed |
| Model | Any OpenAI-compatible `chat/completions` endpoint |

Runtime deps: `pyautogui`, `pydirectinput`, `mss`, `Pillow`, `pyperclip`, `pygetwindow` (installed by
`install-deps.bat`).

## Quick start

The console UI is Chinese; button names below are quoted as they appear on screen. The default
character is 「小光」 (rename it under **人设**).

1. Unzip the release, run `安装.bat`, accept the default install path.
2. Answer `Y` when it offers to install dependencies (needs network, 1–3 min).
3. Launch the desktop shortcut. A console window opens — keep it open.
4. Open <http://127.0.0.1:8765>, fill in Base URL / API key / model under **接口**, press
   **测试连接**; a reply of 「收到」 means the endpoint works.
5. Start the game, leave it un-minimised, then go to **上线** and press **让小光上线**.

Run both the game and this app with the same privilege level (both normal, or both as administrator).
Mismatched elevation is the most common reason keystrokes silently disappear.

## Layout

```
app.py                  local HTTP server, OCR pipeline, reply loop, config/history/usage store
ball.py                 Tk floating ball (state colours, right-click menu)
hotkeys.py              global hotkeys (register_hotkey style, no game injection)
sky-mcp-server.py       original local capability script, vendored as-is
web/index.html          the whole console: six tabs, single file
check-env.bat           environment self-check (Python / deps / OCR)
install-deps.bat        dependency installer
start-app.bat           normal launcher
build-installer/        packaging scripts and the release payload
```

Runtime files are created next to the app and are **not** tracked by git:

```
config.json      API settings, persona, worldbook, rewrite rules
config.bak.json  backup written before every save (rollback source)
data/history.json      conversation memory
data/usage.json        token/cost accounting
data/shots/            optional screen captures (off by default)
```

## Configuration notes

- `game.window_title` — leave empty to auto-detect. A loose name works too: the resolver normalises
  case, spacing and punctuation, then matches against live window titles. Both the mainland client
  (`光·遇`) and the international one (`Sky: Children of the Light`) are recognised, and the console
  lists them separately so you can pick which client the replies go to.
- `automation.open_log` / `log_once` — reading the chat **log** panel (opened with `C`) yields lines
  with speaker names, which is what makes multi-player disambiguation work.
- `rewrite.rules` — regex applied to incoming text before the model sees it, and to outgoing text
  before it is typed. Python `re` syntax, case-insensitive, applied top to bottom.

## Development

The app runs without the game or an API key in fake mode, which stubs OCR, the window and the model:

```
set SKY_COMPANION_FAKE=1
python app.py --port 8870 --no-browser --no-ball
```

The web UI is a single HTML file; after editing, extract the scripts and syntax-check them:

```
python -c "import re;s=open('web/index.html',encoding='utf-8').read();open('/tmp/app.js','w').write('\n'.join(re.findall(r'<script>(.*?)</script>',s,re.S)))"
node --check /tmp/app.js
```

## Known limitations

- OCR accuracy depends on UI scale and window size; very small text or heavy motion loses lines.
- Speaker names come from the log panel only; with it closed, multi-player lines fall back to
  self-echo comparison.
- The window resolver and keystroke path are Windows-only and have no automated tests — they were
  verified by hand on one machine.
- Long replies are split at sentence boundaries; the game's own input length is the hard ceiling.

## Scope

Personal build, shared privately. No license is granted: please do not redistribute, mirror, or
republish this repository or its releases.
