# RAW8 Converter user guide

[Installation and quick start](../README.md)

## English and 简体中文

Choose **English** or **简体中文** beside **About**. English is the first-launch default. The app stores your language preference locally using QSettings. Switch at any time, including during conversion, without reselecting files or changing export settings. The operating system controls the language of native folder dialogs and system errors.

界面默认使用英语。在右上角“关于”（About）旁选择 **简体中文** 即可切换语言。软件会记住语言设置。切换语言不会更改已选文件、拼接规则或导出设置。

Select one or more acquisition folders. The converter includes every available scan in each checked folder. A scan ID identifies one detection across channels. **Scan ID to preview** changes only the graph. To use a subset, choose the detection columns in a copy of the exported worksheet.

请选择一个或多个采集文件夹。程序会导出每个已勾选文件夹中的全部可用采集记录。同一次采集的各通道共用一个采集编号。“待预览的采集编号”仅影响图形显示。若只需部分采集记录，请在导出的工作表副本中选择对应的数据列。

The language setting applies to the interface. Exported filenames, numeric values, English column names, metadata and conversion report fields remain independent of the interface language. Original paths and detector serials retain their original spelling.

切换界面语言不会改变导出文件名或数值。导出表格的列名、元数据字段和转换报告字段保留英文，原始路径和探测器序列号保持不变。

## Try synthetic data

The window opens without an input folder. To try the full workflow without experimental data, run `python make_demo_data.py` once from the project directory in the source environment. It creates a new `demo_data/` under the project, and refuses to overwrite an existing folder. The synthetic spectra have illustrative peaks and 512 pixels per channel. They are not instrument calibration standards.

1. Click **Browse** and choose `demo_data`. Expect three acquisition folders, 80 scans total and 240 RAW8 files.
2. Click **Clear all selections**, filter for `Run_03`, then click **Select all matches**. Clear the filter. Only Run_03 should be checked, with 20 scans. Click **Select all matches** again to include all 80 scans.
3. Enable Excel, CSV, AvaSoft format and Analysis-ready. Separate channels should give 6 workbooks and 18 CSV files. **Merge channels** should give 6 workbooks and 6 CSV files. Select a preview folder, try the five overlap settings below, and inspect a scan with **Preview spectrum**.
4. Click **Review export settings** to check destinations, counts and warnings. Only **Start conversion** writes files. Use a fresh destination for a partial rerun or to compare crossover settings.
5. In **Analysis-ready** Excel output, look for the original scan IDs in the first row. For the demo, Run_01 and Run_02 each have 30 detection columns and Run_03 has 20. Changing the scan ID in the preview leaves these counts unchanged.

## Export behavior

### Selecting several input folders

Click **Browse…** in **Select acquisition folders**. Paste the parent directory into the address bar and press Enter, or use **Go to…** to navigate there. Double-click opens a folder. **Up one level** returns to its parent.

- **Ctrl-click** individual folders or **Shift-click** a continuous range, then click **Use selected folders**. A selection spans one directory at a time. **Rescan folders** scans the same selected folders again.
- **Use current folder** includes the entire displayed directory and its descendants. Selecting one folder retains the original single-root behavior.
- With several folders selected, only those folders and their descendants are scanned. Their shared parent is the base for relative paths and the default batch destination. Choose a different destination in **Configure export** to create a separate output tree.

For example, select `Subject_A` and `Subject_C` under `Data`, leaving `Subject_B` unselected. With **Preserve folder structure**, `Data/Subject_A/Before/log_123/` becomes `Exports/Subject_A/Before/log_123_merged_avasoft.xlsx`. The corresponding path for Subject_C retains its own name. If the selected folders directly contain RAW8 files, their names become the base names of the output files. Check **Keep acquisition subfolders** for an extra folder around each acquisition's files.

### Files and formats

- Select a root to index its own RAW8 files and nested acquisition folders. Names must look like `SERIAL_0042.Raw8`. Each detector serial must match its header. Numeric IDs are matched only within each acquisition.
- Work through **1 Select acquisition folders**, **2 Configure spectral channels** and **3 Configure export**. Landscape windows at least 1,360 logical pixels wide show all three panels side by side. At 1,020–1,359 logical pixels, input and channel arrangement share the top row with Configure export across the bottom. Narrower or portrait windows stack all three panels vertically. Resizing preserves selections and keeps the dark action bar below the scrolling area.
- The default destination is the input root. Use **Browse…** in Configure export to select a different destination and **Use input folder** to restore it. Every data filename retains the acquisition folder name.
- Choose Excel, CSV or both. Independently choose AvaSoft format, Analysis-ready or both. Excel and AvaSoft format start checked. Each selected combination produces a separate export. Separate channels produce one sheet per detector in Excel and one file per detector in CSV. Merged channels produce one table per combination.
- **AvaSoft format** retains acquisition settings and filenames. Merged tables include channel serials and the overlap rules. **Analysis-ready** contains only a single header row with `Wavelength [nm]` and the original scan IDs, followed by the numerical data. For example, an acquisition with 500 detections and 5,778 retained wavelengths yields 501 columns and 5,779 rows including the header. No intensity filtering is applied. With Keep all, analysis-ready can contain identical wavelengths without channel labels. Select AvaSoft format too if attribution matters.
- Every Excel and CSV data filename ends with `_avasoft` or `_analysis` before its extension, even when exporting just one layout. For example, `log_123_Separate_AllScans_avasoft.xlsx` keeps the same name when you also export `log_123_Separate_AllScans_analysis.xlsx`. A separate-channel CSV places the detector serial before the layout, as in `log_123_Separate_AllScans_CH2_avasoft.csv`. The optional `conversion_index.csv` report has its own name.
- The app computes automatic plans independently for each acquisition. Manual batch export uses the displayed acquisition's settings and requires identical detector serials and calibration arrays across all selected folders. Each exported scan is rechecked against the indexed grid during conversion.
- Manual cuts and per-pair rules are shared between previews with identical detector serials and full wavelength grids. Rescanning the same input folders keeps those choices. A different grid has its own settings, initially the overlap midpoints. Switching back restores the earlier choices. **Reset to overlap midpoints** resets the current calibration. Selecting different input roots or closing the app clears the saved choices.
- Separate exports retain every available scan for each detector. When merging, missing channels block the export unless you enable **Skip scans with missing channels when merging**. Review lists excluded IDs. Matching IDs alone cannot prove synchronization.
- When selected acquisition folders have different detector serials, **Check detectors** flags folders lacking a detector seen elsewhere in the selection. Review lists the serials present and absent for each flagged folder. The optional conversion report records those differences for acquisitions with exports. Intentional differences can proceed with separate channels or automatic merging. Manual batch cuts still require matching calibrations. A detector absent from every selected folder cannot be inferred.
- The app stages each output in the destination. It never intentionally replaces existing files. Linux destinations must support hard links for finalization. Cancellation is cooperative. Already completed outputs remain in place. Memory use scales with the number of scans in one acquisition.

### Review and verification

- Review runs in the background and can be cancelled. It checks pending output sizes against free space on each destination volume. The estimate includes a margin, varies with scan counts, retained rows, formats and layouts, and excludes skipped files. Compressed size and decimal lengths vary. Space is checked again before each output. No space is reserved. If space runs out, completed files remain and the summary lists the affected output. A stopped batch may have no conversion report.
- Use completed acquisitions. Finish copying data before opening the input folders. If the contents change, rescan before review. The reader checks file identity, size and timestamps against review and around each read. It does not monitor folders for new detections.
- The converter uses one acquisition at a time. On Windows and Linux it estimates additional memory against available memory before loading a folder. If memory appears insufficient, that acquisition fails with an explanation. The app never automatically reduces scan counts, removes pixels or lowers precision to fit. These are estimates, not system reservations.
- The supported AVS84 Scope layout has a 328-byte header followed by four float32 arrays. The declared file length must agree with the actual size. The pixel bounds must account for all four arrays plus either no trailing bytes (compact fixtures) or the 3,789-byte trailer seen in local instrument files. Other layouts are rejected. The reader only loads the wavelengths and scope intensities. This check cannot detect every kind of input corruption.
- Before naming a final file, the app closes the temporary file and reads it back in full. Both Excel and CSV use the reviewed channel plan and the RAW8 scans held in memory. A separate routine reconstructs expected headers, metadata, scan order and every retained wavelength and intensity from the detector and pixel indices. It checks the fields present in the chosen layout. No second reading of the RAW8 files is needed.
- The CSV check compares each UTF-8 record including quoting, line endings and end of file. The Excel check reads every ZIP component, compares the sheet names and relationships, and checks worksheet XML row by row, including cell addresses, types, values and blank positions. The optional CSV report also receives a full readback. A mismatch prevents publication of the affected file. No numerical tolerance or display rounding is applied. This checks export fidelity to the parsed source. It cannot independently establish that the instrument format was interpreted correctly.
- If all requested data files already exist, review skips them without verifying them. If only some exist anywhere in the batch, review stops and offers **Choose another folder…**. A new export also checks for related Excel and CSV files with the same acquisition base name, channel arrangement and naming settings, including the other layout. This catches a CSV-only rerun beside an earlier workbook. Choose a fresh folder and select all desired formats together. The app checks for conflicts again after review and before publication. A late conflict stops the batch and leaves already completed files intact. Avoid simultaneous runs into the same directory.
- Review flags temporary files and leaves them untouched because another process may own them.

### Re-verify saved data

After a successful conversion, close the exported files and click the yellow **Re-verify saved data** button at the bottom left of **Export summary**. You can also close the summary and use the same yellow button in **Configure export**. The check covers every Excel and CSV data file in the last successful batch, including CSV-only runs, both AvaSoft and analysis-ready layouts, separate channels and all merge methods. Starting another conversion, changing the input roots or closing the app clears the receipt. Cancelled or failed runs do not enable the button.

The app remembers file paths, identities, timestamps, the output directory inventory and the requested settings. It holds no spectra, exported cells or calculated crossover plan. Each check rereads the original RAW8 files and saved exports from disk. An independent AVS84 reader reconstructs the scan columns, metadata, overlap decisions, exclusions and pixel order once per acquisition. Both formats use those fresh readings. The workbook reader checks the stored XML cells. The CSV reader checks every row and field, including trailing blanks. Each separate-channel CSV is matched to its detector. In the report, CSV positions use spreadsheet coordinates and the sheet label identifies the detector or merged table.

The check also looks for missing or duplicate outputs by format, layout and detector, extra RAW8 files, and newly added Excel or CSV data files in the output directories. Pre-existing unrelated files and exported verification reports are excluded. If you selected **Save conversion report (CSV)**, the app separately checks that this log still matches its original file identity and SHA-256 fingerprint. The log contains batch information and is counted separately from spectral data.

**PASS** means all required files were accessible and every expected position matched. **FAIL** identifies a content or inventory mismatch. **Could not verify** means a file was missing, moved, changed, locked, unreadable or otherwise unverifiable. A readable data file changed after conversion can show both the identity warning and specific failed comparisons. The dialog shows the first 100 findings. **Export report…** writes all findings to a new CSV file with file, sheet, cell, expected and found fields. The check leaves the original files untouched.

Numerical tolerance is zero. Excel uses the exact round-trip decimal for each parsed float32, with whole numbers including zero stored as integers. The three-decimal wavelength format only affects display. CSV fields must match the exact exported text, including decimal points, signs and negative zero. Negative intensities and finite saturation values are retained. NaN and infinite measurements are invalid in this converter. A formula cannot substitute for a stored value. The analysis layout omits detector labels and acquisition metadata, so the check verifies the expected values and positions without requiring those absent fields. Excluded incomplete scans are checked against the source inventory and the selected exclusion policy.

File changes are detected using file identity, length and timestamps, with another check after reading. Changes that preserve every recorded property may escape this test. Windows uses an exclusive read handle. Linux uses advisory locking and visible open file descriptors. Locks held by other machines or hidden processes may not be detectable. Keep the folders stable during the check.

## Organizing exports

For an acquisition at `Data/Subject_01/Before/log_123/`, select `Data/` as the input root and `Exports/` as the destination. With merged AvaSoft format Excel, these are the possible results.

| Organization | Example output |
| --- | --- |
| Preserve folder structure (default) | `Exports/Subject_01/Before/log_123_merged_avasoft.xlsx` |
| Keep acquisition subfolders (optional) | `Exports/Subject_01/Before/log_123/log_123_merged_avasoft.xlsx` |
| Include folder names in filenames | `Exports/Subject_01_Before_log_123_merged_avasoft.xlsx` |
| One folder, no folder prefixes | `Exports/log_123_merged_avasoft.xlsx` |

Only the new output tree is created. The app never moves or replaces the input folders. The input root is the reference point even when a subset of folders is checked. Review lists the planned paths and reports collisions before conversion. Folders are created when writing starts.

### Where to show export settings

Under **3 Configure export**, select the folder structure and choose where to show settings. The first output path updates before review. The examples below use a merged analysis workbook with Prefer next channel.

| Choice | Output |
| --- | --- |
| Keep names without settings (default) | `Group/Session 1/log_123_merged_analysis.xlsx` |
| Add settings to data filenames | `Group/Session 1/log_123_merged_Next_AllScans_analysis.xlsx` |
| Create a folder for each configuration | `Next_AllScans/Group/Session 1/log_123_merged_analysis.xlsx` |

`AllScans` means the converter requests all available detections in each checked acquisition folder. `CompleteOnly` indicates that incomplete scans are excluded during merging. Check the review for actual scan IDs and exclusions. Manual labels include the settings for each channel pair. Long lists of cuts use a stable short code. Labels are independent of the UI language.

Both options retain `_merged` for merged exports and work with the folder structure and acquisition subfolder controls. Excel and CSV, and both layouts, can share a settings folder. English and Simplified Chinese use the same generated folder labels, such as `Next_AllScans`. Original folder names keep their spelling. Every naming option, including the default, checks the full paths for data files, conversion reports and temporary files. A Windows compatibility limit of 259 UTF-16 units applies to these paths. If a path is too long, choose a shorter destination or use fewer subfolders. The application does not silently truncate it.

**Save conversion report (CSV)** is off by default. Enable it to save `conversion_index.csv` at the destination after a conversion. When grouping by configuration, the report goes inside that configuration folder. It lists full local source and output paths, planned scan counts and spectral rows, detectors, layout, merge settings and outcomes. Separate-channel workbook row counts sum the spectral rows across all sheets. Existing data files never count as verified outputs. A timestamp protects an existing index. A cancelled run keeps completed data files and omits the index.

## Progress and cancellation

The top bar tracks the complete job. The second follows the current acquisition. The percentages use fixed weights for RAW8 files, output cells and verification. Existing outputs skipped at review contribute no writing work. Only acquisitions with pending exports count toward reading time. Expand the details for saved, skipped and failed paths.

Timing starts when you confirm the export. Initial folder discovery and review are separate. The reading line shows the number of RAW8 files left across all acquisitions, the measured reading and validation speed, and the estimated reading time remaining. For example, 500 complete detections across three channels require 1,500 RAW8 reads, even when saving both Excel and CSV.

**Estimated remaining** includes reading, writing and verification. It shows **Calculating…** until the app has measured writing speed for each pending format. The initial estimate allows one additional pass at that format’s writing speed. As readback proceeds, the estimate uses observed verification time per cell for each format. The optional conversion index is written during finalization.

Paused time is excluded. Cancel stops at a safe checkpoint and removes the unfinished temporary file. The final summary reports active time, reading, writing and verification times for completed steps, and file outcomes.

**Re-verify saved data** opens the same progress view. It shows overall and acquisition progress, the current file, RAW8 reading speed, elapsed time, estimated remaining time and estimated finish. The running totals show data files processed, values checked, mismatches and unavailable items. The details list records each acquisition and output. The final result appears after the app checks the folder inventories and confirms file identities again.

The initial re-verification estimate uses the RAW8 file count and the sizes of the saved Excel and CSV files. The app measures reading and comparison speeds separately for each type of work and updates the estimate as it goes. The estimate includes the optional conversion report and final file checks. Pause time is excluded. Cancelling returns to the settings without issuing a result. You can start the check again from the beginning.

## Choosing an overlap setting

**Separate channels** remains the startup layout. Under **Merge channels**, the default is **Prefer next channel**. The app orders detectors by their first measured wavelength. In each pair, the detector starting at the shorter wavelength is the previous channel. The channel starting at the longer wavelength is the next one. The same rules apply to Excel and both CSV layouts.

| Setting | Which rows survive at each join |
| --- | --- |
| Prefer next channel | Keep the previous channel strictly below the next channel's first wavelength. Include that first sample from the next channel. |
| Split at overlap midpoint | Calculate the midpoint of the overlap at full precision. Keep the previous channel through that value and the next strictly above it. |
| Prefer previous channel | Keep the previous channel through its last sample. Start the next channel strictly above that wavelength. |
| Set crossovers manually | Choose **Custom cutoff**, **Prefer next channel** or **Prefer previous channel** independently for each pair. Numeric cuts start at the midpoint and follow the midpoint equality rule. **Reset to overlap midpoints** resets all pairs for the preview acquisition. |
| Keep all wavelength points | Sort every native sample by wavelength, retaining both measurements at an exact tie. |

### How cutoff boundaries work

Suppose the first detector has points at 449.875 and 450.375 nm, and the next starts at 450.125732421875 nm. The display rounds the latter to 450.126 nm. **Prefer next channel** keeps the earlier detector below the exact starting wavelength and the next detector from that wavelength onward.

A numeric cut keeps the previous channel at or below the cut and the next strictly above it. Entering the exact first wavelength as a numeric cut would drop the next channel’s first point. To retain it, use **Prefer next channel** for that pair.

Inspect the preview before choosing custom cuts. The converter leaves gaps empty and rejects contained or triple overlaps when trimming is ambiguous. No mode interpolates or averages intensities.

## Comparing exports

Run `python compare_exports.py reference candidate` in the source environment to compare two existing export trees. The utility checks relative paths, CSV bytes and uncompressed workbook components. It ignores ZIP packaging and conversion reports, which contain destination-specific paths. A match establishes agreement with the supplied baseline. Confirm the baseline independently before relying on it.
