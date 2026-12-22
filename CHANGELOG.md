# Changelog

## 3.5.1

- Checkboxes no longer turn into a white bar that hides their text when you hover over them. Hovering now highlights the box and text in the app's colours.

## 3.5.0

- Closing the window asks whether to keep PhotoSync Studio running in the system tray or quit, with an option to remember the choice. Change it later in Settings.
- From the tray: open the app, review duplicates, sync folders now, check for updates, or quit.
- Windows notifications for new possible duplicates, finished imports and folder syncs (or ones that hit problems), and available updates. Turn them on or off in Settings.

## 3.4.2

- An activity indicator in the header shows what the app is working on in the background, with a progress bar: the duplicate check (reading the library, comparing pictures) and update downloads.
- A status message when the duplicate check finishes.
- Fixed an error when closing the app while a loading animation was running.

## 3.4.1

- The library opens instantly. The duplicate check now runs in the background in its own process, so the app no longer freezes while it works.
- The review banner slides in once the check finishes, with more room around it.
- Loading screens with a spinner for the library, the review window and the cleanup and album tools.

## 3.4.0

- Update checks. The app looks for a newer release on GitHub at startup and every 6 hours. It shows what's new and offers Update now, Remind me later or Skip this version.
- Settings > Software updates: ask me, install automatically, or don't check. Help > Check for updates… checks on demand.
- Updates download over HTTPS, are checked against the size and checksum GitHub publishes, install silently, and reopen the app. An update waits until any running import finishes.

## 3.3.0

- Duplicate review. A purple banner at the top of the app shows when there are possible duplicates to review. The app checks after connecting, after uploads and every 30 minutes.
- Finds Immich's own duplicate groups plus copies matched by picture fingerprint, whether the file types are the same or different. A filter switches between copies and different file types such as RAW + JPEG.
- Copies are shown side by side as cards with name, capture date, size, pixels, type, camera, rating, upload date and location. Details that differ are highlighted, and the suggested copy to keep is marked.
- Actions: keep only one, mark several for trash, keep all as not duplicates (it will not come back), stack them, or skip for now. Each copy can also be added to an album or have its original saved to a folder on this PC. Apply the suggestion to every group shown at once.
- Click a photo for full-screen, full-resolution view. Space flips between the copies, and D shows a difference image where any change appears bright.
- Keys: arrows move between cards, S skips, K keeps all, T stacks, and 1 to 4 keep only that photo.

## 3.2.0

- Library cleanup now compares the pictures themselves. Each candidate photo gets a fingerprint of what it shows, and file names and times only suggest which photos to compare.
- Two separate kinds of groups. **Same picture** is one frame saved several ways: RAW + JPEG, an export, or a copy. These are ticked by default. **Similar shots** are different frames taken moments apart that look alike, such as bursts. These are listed but not ticked until you choose.
- Ticking a similar group stacks the whole burst. If it is left unticked, the same-picture groups inside it are still stacked on their own.
- The preview strip shows how closely each photo matches the cover.
- Fingerprints are saved, so only new or changed photos are compared on the next scan.

## 3.1.0

- Library > Tools > Clean up the library replaces Smart stack. It scans the whole library and finds two kinds of groups: the same shot saved as RAW, JPEG and edits, and bursts or look-alike shots taken a moment apart on one camera.
- Each group can be previewed with thumbnails and ticked or unticked before stacking. Adjustable time window and match strictness (Strict, Normal, Loose).
- Picks the best cover: an edit, then the highest rated, a favorite, then the largest JPEG.
- Reading the library runs several pages at once: about 7 seconds for 110,000 photos.
- Stacking, album and bulk actions run several requests at once, with a progress bar, speed and time left. Closing a tool window stops its job.

## 3.0.1

- Fixed actions and loading failing with "Could not reach the server" after a few seconds of inactivity. Immich closes idle connections after about 5 seconds, and the app now opens a fresh one or retries instead of failing.

## 3.0.0

**Library**
- Browses the whole library. Large libraries no longer stop at the first 200 photos.
- A sidebar for your library views, albums, people and tags, plus Favorites, Videos, Not in an album, Archive and Trash.
- Smart search, or search by file name, text in the photo, or description, filtered by type and star rating.
- Stacks show as one tile with a count. Photos are fetched month by month as you scroll.
- A details panel with camera, lens, exposure, place, people, tags, albums, star rating, favorite and an editable description.
- Rate, favorite, tag, add to or remove from albums, stack, unstack, archive, download, share and trash, many photos at a time. Keyboard: 0 to 5, F, Delete, arrows, Enter.
- Adjustable thumbnail size and a full-screen preview.

**Organizing tools**
- Smart stack the library: finds RAW, JPEG and edited versions of the same shot and stacks them, with the edit on top. Shows the plan before anything changes.
- Albums from folders: creates and fills an album for each folder, skipping camera folders such as DCIM and RAW.
- Review duplicates: step through Immich's duplicate groups and keep, stack or dismiss each one, or apply Immich's suggestion to all.

**Editing round trip**
- Edit in…: opens originals in Lightroom, Photoshop, Capture One, DxO, Affinity, darktable, GIMP or any program you pick.
- Edits saved in the edits folder upload on their own and stack onto the original.

**Uploads**
- New uploads stack with matching photos already in Immich, so edits exported later join their RAW and JPEG.
- Works with Immich 4.0's new way of updating photos, which had stopped ratings from being sent.

**Look**
- A darker, neutral interface with Import, Cull and Library modules.

## 2.0.0

**New**
- Import & upload: copy a camera card into dated folders, verify every copy, and upload to Immich in one pass.
- Skips files already in Immich, retries dropped connections and continues where it stopped.
- Albums, JPEG + RAW stacking, XMP sidecars, star ratings and favorites carry over to Immich.
- Folder sync: new photos in the folders you choose upload while the app is open.
- Immich library: browse, search, favorite, rate, archive, add to albums, download, trash and restore.
- "Upload to Immich" for the photos selected in the local browser.
- Windows installer with Start menu and uninstall entries.

**Unchanged**
- Folder comparison, culling, burst grouping, file operations, undo and quarantine work as in 1.6.

Earlier versions are described in the [user guide](https://github.com/ty8447/photosync-studio/blob/main/docs/USER_GUIDE.md).
