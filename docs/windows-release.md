# Windows portable build

## Using a release

1. Obtain the portable ZIP and checksums from the same approved release. Run `Get-FileHash .\RAW8-Converter-1.0.0-windows-x64.zip -Algorithm SHA256` in PowerShell. Compare the entire result with the portable entry in `SHA256SUMS.txt`.
2. Extract the complete archive to a short local folder on 64-bit Windows 10 or 11. Keep `RAW8-Converter.exe` beside `_internal`. Launch the executable as a regular user. The app stores its language preference in the current user's Qt settings.
3. Open the included `user-guide.md` for the conversion workflow. To move the program, move the entire extracted folder. Data and reports are stored in your chosen output directories.

The ZIP is unsigned. A checksum can detect a transfer error. It does not establish publisher identity.

## Building from source

Use the matching source archive or a clean checkout. From the directory containing `main.py`, run the following in PowerShell 7 on Windows x64 with curl.exe and tar.exe.

```powershell
./packaging/windows.ps1
```

The script downloads and verifies the pinned CPython runtime, installs hash-locked wheels into a fresh build directory, checks dependencies and runs the unit tests. PyInstaller produces a single-directory bundle. Build tools stay under `build`. Each repeat creates a fresh interpreter directory. The same workflow runs on a Windows GitHub Actions runner on a push to main or a manual dispatch. It produces review artifacts without making a release.

The build checks the application's assets against source and copies the license notices and native file inventory. It extracts the actual ZIP to a temporary path containing spaces and Chinese characters. With a restricted PATH and Qt's offscreen platform, it checks both languages, About, icons, spectrum preview, and a synthetic batch with 240 RAW8 files. The expected merged result is six Excel and six CSV files in both layouts, with 469,504 values checked, zero mismatches and zero unavailable items. This test uses only synthetic data and isolated settings.

## Files to review before distribution

- `dist/RAW8-Converter-1.0.0-windows-x64.zip` contains the portable program and notices.
- `dist/RAW8-Converter-1.0.0-source.zip` contains the files enumerated in `packaging/source-files.txt` plus the pinned source and notice files from `packaging/upstream.json`. It includes the build scripts and Qt, PySide/Shiboken, CPython and other upstream sources. Building requires access to the pinned Windows runtime and dependency wheels. Keep source available alongside each binary at no additional charge under GPLv3 section 6. Retain the specific release sources if a later release changes them.
- `dist/SHA256SUMS.txt` covers those two archives. Rebuilding can change hashes. Use the hashes generated for the actual files offered to users.

Review the packaged notices and the Visual C++ runtime redistribution terms before publishing. Test an extracted download under a standard user account on a clean Windows desktop, including the native file picker and preview. The automated test exercises Qt offscreen and does not simulate Windows SmartScreen or a clean machine.
