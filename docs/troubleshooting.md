# Troubleshooting

## Chrome says "Manifest file is missing or unreadable" when loading the extension

You selected the parent `.snaptab` folder instead of the `extension` subfolder.

1. Run `snaptab setup` and copy the **exact** `Extension folder:` path it prints (it ends with `\extension` or `/extension`, e.g. `C:\Users\<you>\.snaptab\extension`).
2. In `chrome://extensions` → **Load unpacked**, paste that exact full path directly into the **Folder:** text box at the bottom of the dialog (don't try to browse for the hidden `.snaptab` dot-folder manually) and click **Select Folder**.
3. You can also run `snaptab setup --open` to open the exact extension folder in File Explorer / Finder.

## Old or conflicting extension is still loaded (e.g. from a previous install)

Only one extension should connect to `ws://127.0.0.1:19226` per browser.
1. Open `chrome://extensions` (or `edge://extensions` / `brave://extensions`).
2. **Remove** any older bridge extension (for example, an older `Lean Browser Bridge` extension) before loading **SnapTab Bridge**.
3. Click the **reload (↻)** icon on **SnapTab Bridge** and verify the green **`ON`** badge appears.

## Extension Bridge says "not connected yet"

1. Run `snaptab setup` to ensure the extension files are unpacked at `~/.snaptab/extension` and the bridge is listening on `ws://127.0.0.1:19226`.
2. Open `chrome://extensions` (or `edge://extensions` / `brave://extensions`), confirm **SnapTab Bridge** is enabled, and click the **reload (↻)** icon on the extension card.
3. Verify with:
   ```bash
   snaptab --attach status
   ```

## `snaptab app windows` shows 0 windows inside an AI agent

Some AI coding agents run terminal commands inside an isolated Windows desktop/sandbox where `EnumWindows` cannot see your interactive desktop windows.
- Start `snaptab app daemon` once in your normal Windows terminal (`127.0.0.1:19227`).
- `snaptab app ...` commands from any agent will automatically connect to your local daemon.

## Active tab is `chrome://...` or `edge://...`

Chrome/Edge/Brave block extensions from injecting scripts into internal browser pages (`chrome://extensions`, `chrome://settings`, `edge://...`). Switch to any normal web tab (or run `snaptab go https://example.com`).

## JSON quoting errors on Windows PowerShell (`run` / `macro save`)

Windows PowerShell strips double quotes inside single-quoted CLI arguments passed to native executables. Pipe JSON via stdin instead:

```powershell
'[{"op":"fill","target":"1","text":"hello"},{"op":"click","target":"2"}]' | snaptab --attach run
```

## Multiple browsers open (Chrome + Edge + Brave)

You can load `~/.snaptab/extension` in all of them simultaneously. Target a specific browser with `--browser`:

```bash
snaptab --attach --browser edge tabs
snaptab --attach --browser chrome snap
```

## Upgrading the extension after `uv tool install --force`

After upgrading SnapTab:
1. Run `snaptab setup` (refreshes `~/.snaptab/extension`).
2. Click the **reload (↻)** icon on **SnapTab Bridge** in `chrome://extensions`.
