# Steal A Egg Macro

A Windows macro for Steal A Egg on Roblox, with a small control panel that stays on top of the game.

## Features

- **Fishing:** casts, waits for the fish, clicks fast to reel it in, then casts again. If "Hold to Cast" is missing, it opens your inventory and equips your rod.
- **Bat switcher:** presses the number keys you pick, one after another, at the speed you set.
- **Auto clicker:** clicks at your cursor or at a fixed spot, at the interval you set.
- Shrinks to a small strip while running
- Counts time, loops, presses and clicks
- Hotkeys you can change

## Setup

1. Install [Python](https://www.python.org/downloads/) for Windows. Tick **Add python.exe to PATH** in the installer.
2. Download `Steal-A-Egg-Macro.zip` from the [latest release](../../releases/latest) and extract it.
3. Add a picture of your own fishing rod (see below).
4. Open `Start Steal A Egg Macro.bat`. The first start takes longer because it installs what it needs.

## Add your own rod picture

The macro finds your rod in the inventory by its picture, so it needs one of the rod you use.

1. Open your inventory in the game so you can see your rod.
2. Press **Win + Shift + S** and select only the rod's icon, without the slots around it.
3. Save it as `rod_reference.png` in the `assets` folder.
4. Close and reopen the macro.

If you change rods, replace the picture.

## Usage

1. Open Roblox and join the game.
2. Press **Start** on the mode you want, or use its hotkey. One mode runs at a time.

| Default hotkey | What it does |
|---|---|
| F6 | Start or resume fishing |
| F7 | Pause fishing |
| F8 | Stop fishing |
| F | Start or stop the bat switcher |
| CapsLock | Start or stop the auto clicker |

Change them with the gear button.

## Credits

Font: [Montserrat](https://github.com/JulietaUla/Montserrat), under the [SIL Open Font License](ui/fonts/OFL.txt).

## License

[MIT](LICENSE)
