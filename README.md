<p align="center"><img src="photosync.png" width="140" alt="PhotoSync Studio logo"></p>
<h1 align="center">PhotoSync Studio</h1>
<p align="center"><b>From camera card to your own Immich server, in one app.</b><br>Import, cull JPEG + RAW, upload, and manage your library on Windows.</p>
<p align="center"><a href="https://github.com/ty8447/photosync-studio/releases/latest"><img src="https://img.shields.io/badge/Download_for_Windows-287c75?style=for-the-badge" alt="Download for Windows"></a></p>
<p align="center"><img src="docs/screenshot.png" width="850" alt="The Import and upload page"></p>

## 🚀 Install

1. Open the [latest release](https://github.com/ty8447/photosync-studio/releases/latest) and download the `PhotoSyncStudio-Setup` `.exe`.
2. Run it. It needs no administrator rights and adds Start menu and uninstall entries.

For Windows 10 or 11, 64-bit. The installer is not code-signed, so Windows SmartScreen may ask you to confirm the first time.

## 🔌 Connect to Immich

1. Open the app and choose **Settings** at the top right.
2. Enter your server address, such as `http://192.168.1.20:2283`.
3. Choose **Get an API key…**, create a key in Immich, and paste it in. If you already use the Immich CLI on this PC, **Use Immich CLI login** fills in both fields.
4. Choose **Connect**.

The key is encrypted for your Windows account and is only sent to your server. Use an `https://` address if you connect over the internet.

## ✨ What it does

| | |
|---|---|
| **📥 Import & upload** | Finds your camera card, copies it into `YYYY/YYYY-MM-DD` folders and uploads to Immich in one pass. Every copy is verified, and nothing on the card is overwritten or deleted. |
| **⚡ No repeats** | Skips files Immich already has, retries dropped connections and continues where it stopped. |
| **🗂️ Organized on arrival** | Adds albums, stacks JPEG + RAW pairs, and carries over XMP sidecars, star ratings and favorites. |
| **🔄 Folder sync** | Uploads new photos from the folders you choose while the app is open. |
| **🖼️ Local culling** | Pairs JPEG and RAW files, with ratings, flags, burst grouping, histograms, undo and a recoverable quarantine. |
| **☁️ Immich library** | Browse your whole collection by album, person or tag. Smart search, filter by rating, and see camera details. Rate, tag, stack, archive, share or trash many photos at once. |
| **🧩 Smart stacking** | RAW, JPEG and edited versions are stacked on upload. A library cleanup compares the pictures themselves to find the same frame saved several ways, plus bursts of similar shots, and lets you review each group before stacking. |
| **🎨 Edit round trip** | Open originals in Lightroom, Photoshop, Capture One, darktable or any editor. Saved edits upload and stack automatically. |
| **🧹 Library cleanup** | Make albums from folders. A review banner flags duplicates, which you compare side by side or full screen with a difference view, then keep, trash, stack or skip.

Folder sync is one way, from the PC to Immich. Deleting a file on either side never deletes it on the other.

The [user guide](docs/USER_GUIDE.md) covers local culling, camera metadata and file operations in detail.

## 🛠️ Build from source

Needs 64-bit Python 3.11 or newer with Tcl/Tk, and [Inno Setup 6](https://jrsoftware.org/isinfo.php) for the installer.

```bat
"Install and Launch.bat"
"Build Installer.bat"
```

The installer is written to `dist\installer`.
