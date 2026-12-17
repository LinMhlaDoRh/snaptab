# Troubleshooting

## Extension Bridge says "not connected yet"

1. Run `snaptab setup` to ensure the extension files are unpacked at `~/.snaptab/extension` and the bridge is listening on `ws://127.0.0.1:19226`.
2. Open `chrome://extensions` (or `edge://extensions` / `brave://extensions`), confirm **SnapTab Bridge** is enabled, and click the **reload (↻)** icon on the extension card.
3. Verify with:
   ```bash
   snaptab --attach status
   ```

## Active tab is `chrome://...` or `edge://...`

Chrome/Edge/Brave block extensions from injecting scripts into internal browser pages (`chrome://extensions`, `chrome://settings`, `edge://...`). Switch to any normal web tab (or run `snaptab --attach newtab https://example.com`).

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
