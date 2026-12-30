# RAW8 Converter

**Version 1.0.0** · Windows and Linux x86-64 · English and 简体中文 · [GPL-3.0-only](LICENSE)

Convert single-spectrum AVS84 Scope acquisitions to Excel workbooks or CSV files. Keep each detector separate or merge channels at their original wavelengths. The app runs locally and can check the saved files against the source spectra.

[Installation](#installation) · [First conversion](#first-conversion) · [Screenshots](#screenshots) · [User guide](docs/user-guide.md) · [Limitations](#limitations) · [Changes](CHANGELOG.md)

## Installation

### Portable Windows x64

For a packaged release, extract the **entire** `RAW8-Converter-1.0.0-windows-x64.zip` to a short path in a folder you own. Open `RAW8-Converter.exe` inside the extracted folder. Keep the adjacent `_internal` folder in place. The package includes its own Python and Qt runtime. No setup program, administrator rights or Excel installation is required. See the [Windows build and verification guide](docs/windows-release.md) for checksums and source files.

### From source

Use a standard 64-bit CPython installation. The dependency file includes wheel hashes for CPython 3.11–3.13 on Windows and Linux x86-64. The examples use Python 3.12. Open a terminal in the directory containing `main.py`. You need internet access for the initial package installation. You do not need Excel to write workbooks.

**Windows PowerShell**

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

If the Python launcher is unavailable, use `python -m venv .venv` with the intended interpreter. If Qt reports a DLL error, use a fresh environment created by standard CPython outside a Conda environment. Avoid mixing Conda Qt libraries with PyPI Qt wheels.

**Linux**

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python main.py
```

Use a graphical session with the Qt platform libraries installed. The pinned Qt x86-64 Linux wheels require glibc 2.34 or newer. A working Python venv module is required. On subsequent launches, run just the final command for your platform.

## First conversion

1. **Select acquisition folders.** Choose **Browse…** and select a folder containing files named like `CH1_0001.Raw8`. The detector identifier must match the header. The app scans subfolders too. Check the selection before proceeding because a filter can hide checked folders.
2. **Configure spectral channels.** Start with **Separate channels** to preserve each detector. For a continuous table choose **Merge channels**, select the overlap rule and preview a scan. The preview ID affects the graph only.
3. **Configure export.** Select Excel, CSV or both. **AvaSoft format** includes acquisition details. **Analysis-ready format** places wavelength and scan columns under one header. Choose a fresh output folder to keep results separate from inputs.
4. **Review export settings.** Check warnings, exclusions, filenames and counts. Select **Start conversion** to write the files. The app reads each new output back before assigning its final name.
5. **Re-verify saved data.** Close any open exports, then run the check from the summary or the export panel. It reads the original RAW8 files and saved exports again. Complete this check before closing the app, changing input roots or starting another conversion.

The [user guide](docs/user-guide.md) explains batch selection, overlap rules, naming, cancellation, verification results and report contents. Switch language beside **About**. The app saves this preference locally using Qt settings.

### Try synthetic spectra

From the source directory run one of the following commands. The generator refuses to overwrite an existing `demo_data` folder.

```powershell
.\.venv\Scripts\python.exe make_demo_data.py
```

```bash
.venv/bin/python make_demo_data.py
```

Select `demo_data`. Expect three acquisitions, 80 scan IDs across them and 240 small RAW8 files. Choose merged channels, both formats and both layouts to produce six workbooks and six CSV data files. The demo is illustrative and contains no measured spectra.

## Screenshots

**Main window** · Choose input folders, channel handling and export options.

![RAW8 Converter with three configuration panels](docs/screenshots/converter.png)

**Spectrum preview** · The dashed vertical lines indicate crossover positions in a synthetic scan.

![Three simulated channels with crossover markers](docs/screenshots/spectrum.png)

**Re-verification** · This example shows the successful disk check for the merged synthetic batch.

![Verification result for six Excel and six CSV files](docs/screenshots/verification.png)

## Limitations

- The reader accepts a specific single-spectrum AVS84 Scope layout. Other RAW8 variants and RAW8X files are outside its scope. Validate representative outputs against an authorized instrument export before scientific use.
- Matching scan IDs do not prove that detectors were synchronized. Merged output requires complete channel sets unless you explicitly exclude incomplete scans.
- Merging retains native pixels without interpolation, averaging or intensity correction. Manual batch cuts require identical detector identifiers and calibration arrays.
- Existing files are never deliberately overwritten. Existing outputs that are skipped do not count as verified. Cancellation can leave completed files in place.
- Memory usage depends on the largest acquisition. Use a destination that supports hard links on Linux. Keep generated paths within 259 UTF-16 code units for Windows compatibility.
- A successful check confirms agreement with the supported decoding and export rules. It cannot certify the instrument calibration, scientific interpretation or authenticity of an input file.

**Privacy.** Conversion is local. Output names, acquisition metadata and reports can reveal detector identifiers and local paths. Review them before sharing. Keep input files, exports and reports outside any public repository.

## Tests

Run the following with the project environment active. The tests generate temporary fixtures. Install the desktop dependencies first so that the offscreen Qt checks run.

```bash
python -m pip check
python -m unittest discover -s tests -v
```

## License

RAW8 Converter is distributed under the [GNU General Public License, version 3 only](LICENSE), without warranty. See the [dependency and redistribution notes](THIRD_PARTY_NOTICES.md) for third-party terms.
