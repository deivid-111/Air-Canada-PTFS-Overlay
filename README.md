# Air Canada Overlay

A small window that sits on top of your game so you can play cabin audio in your flight's voice channel without leaving the game.

## Download

Get `AirCanadaOverlay.exe` from the [latest release](../../releases/latest). No install and no Python needed.

Windows may show a "Windows protected your PC" screen the first time. Click More info, then Run anyway.

## First time setup

1. Open the dashboard and go to Settings.
2. Under Audio overlay, click Make a key and copy it.
3. Open the overlay, paste the key and click Save.

The key is saved on your PC, so you only do this once. If you make a new key in the dashboard, the old one stops working.

## Using it

1. Join the voice channel for your flight in Discord.
2. Pick your flight in the overlay.
3. Click a track. The bot joins your channel and plays it.

| Button | What it plays |
| --- | --- |
| Airport | Airport ambience |
| Boarding | Boarding music |
| Safety | Safety video |
| Engine | Engine sound for takeoff |
| Cabin | Airplane ambience |
| Deboarding | Deboarding music |

Stop ends the track. Leave makes the bot leave the voice channel. Greyed out tracks have no audio for that aircraft yet.

## Shortcuts

- Ctrl+Shift+A hides or shows the overlay.
- Drag the top bar to move it.
- Smaller and Bigger switch to a compact view.
- Flights lets you pick another flight.

## Who can use it

Anyone with a host role or above. You can control audio on flights you host or co-host. Managers and above can control any flight.

## Run from source

Needs Python 3.10 or newer on Windows.

```
python overlay.py
```

## Build

Every push to main builds the exe on GitHub Actions and publishes it as a new release.

To build it yourself:

```
pip install pyinstaller
pyinstaller --onefile --noconsole --name AirCanadaOverlay overlay.py
```

The exe ends up in `dist`.
