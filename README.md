# PhotoSync Studio

A Windows desktop app for photographers who run their own [Immich](https://immich.app) server. Import from a camera card, cull JPEG + RAW pairs, and get the keepers into Immich, all in one place.

## Install

Run `PhotoSyncStudio-Setup-2.0.0.exe`. It installs for your Windows account, needs no administrator rights, and adds Start menu and uninstall entries. Windows 10 or 11, 64-bit. The installer is not code-signed, so Windows SmartScreen may ask you to confirm the first time.

## Connect to Immich

1. Open the app and choose **Settings** at the top right.
2. Enter your server address, such as `http://192.168.1.20:2283`.
3. Choose **Get an API key…**, create a key in Immich, and paste it in. If you already use the Immich CLI on this PC, **Use Immich CLI login** fills in both fields.
4. Choose **Connect**.

The key is encrypted for your Windows account and is only sent to your server. Use an `https://` address if you connect over the internet.

## What it does

**Import & upload**
- Finds a camera card, copies it into `YYYY/YYYY-MM-DD` folders, and uploads to Immich in one pass.
- Verifies every copy against the original and never overwrites or deletes a file on the card.
- Skips files that Immich already has, retries dropped connections, and continues where it stopped.
- Adds everything to an album, stacks JPEG + RAW pairs, and carries over XMP sidecars, star ratings and favorites.
- Keeps chosen folders in sync while the app is open.

**Local photos**
- Pairs JPEG and RAW files across one or two folders, with ratings, flags, burst grouping, histograms and full-size preview.
- Moves, renames, copies and deletes with undo and a recoverable quarantine.
- **Upload to Immich** sends just the checked photos.

**Immich library**
- Browse and search the whole collection, including Immich's smart search.
- Favorite, rate, archive, add to albums, download originals, trash and restore many photos at once.

Folder sync is one way, from the PC to Immich. Deleting a file on either side never deletes it on the other.

The [user guide](docs/USER_GUIDE.md) covers local culling, camera metadata and file operations in detail.

## Build from source

Needs 64-bit Python 3.11 or newer with Tcl/Tk, and [Inno Setup 6](https://jrsoftware.org/isinfo.php) for the installer.

```bat
"Install and Launch.bat"
"Build Installer.bat"
```

The installer is written to `dist\installer`. Run the tests with `python -m unittest`; set `PHOTOSYNC_GUI_TEST=1` to include the ones that open windows.
