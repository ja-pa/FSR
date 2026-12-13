<p align="center">
  <img src="assets/logo.png" width="82" alt="FSR logo">
</p>

<h1 align="center">fNIRS Session Recorder</h1>

<p align="center">
  Record a Mendi V4 session on Windows, mark task blocks as they happen,<br>
  and replay the signals alongside your notes and markers.
</p>

<p align="center">
  <a href="https://github.com/ja-pa/FSR/releases"><strong>Download for Windows x64</strong></a> &nbsp; · &nbsp;
  <a href="#first-recording">First recording</a> &nbsp; · &nbsp;
  <a href="#playback">Playback</a> &nbsp; · &nbsp;
  <a href="#recording-files">Recording files</a> &nbsp; · &nbsp;
  <a href="#development">Development</a>
</p>

![Live recording in dark mode. The left and right forehead traces scroll as Rest 2 changes to Task 2 at 01:17.](assets/record.gif)

*Live view · At 01:17 the operator starts the second arithmetic task. The block timer resets while the recording clock keeps running.* [Still image](assets/recorder-ux.png)

All screenshots and animations show the Windows app with **synthetic data**. The example session alternates rest and mental arithmetic. Its waveforms illustrate the interface only.

## First recording

**Upgrading from 1.x?** FSR 2.0 saves and plays format 2 sessions only. Keep your original recordings and the tools you used to read them. FSR does not convert older sessions.

The Windows ZIP includes this guide as `README.html`. Open it in your browser after extraction to see the animations offline.

You need a **Windows x64 PC with Bluetooth Low Energy** and a **Mendi V4** to record. You can open the library and play saved sessions without a headband. The portable ZIP includes the [mendi-link](https://github.com/ja-pa/mendi-link) Bluetooth client and runs without a separate Python installation.

1. **Open FSR.** Download the ZIP from [Releases](https://github.com/ja-pa/FSR/releases), extract the entire folder and run `fNIRS Session Recorder.exe`. For unreleased changes, see the artifacts from successful [Windows builds](https://github.com/ja-pa/FSR/actions/workflows/windows.yml).
2. **Connect.** Enable Bluetooth, turn on the headband and close any other app connected to it. Choose **Find headbands**, check the identifier and select **Connect**. On later visits, FSR offers the last headband first.
3. **Prepare the session.** Enter an optional name, choose **Add description…** and check **Save to**. Leave the name blank to use the local start date and time. Connecting alone does not start recording.
4. **Calibrate.** Fit both sensors against your forehead, clear of hair. Choose **Calibrate and record** and stay still for at least 20 seconds. FSR starts saving raw samples immediately. Each side needs at least six valid optical pairs before the estimated traces can appear.

| Choose a headband | Check the baseline |
| --- | --- |
| [![Two Mendi devices with different identifiers and the optional experiment name field.](assets/demo-select.png)](assets/demo-select.png) | [![Calibration with 12 seconds remaining and enough samples on both sides.](assets/demo-baseline.png)](assets/demo-baseline.png) |
| Check the last four characters if several devices appear. | Both sides can have enough samples before the timer ends. |

### Mark a block

Once **Recording** appears, click **Start Rest**. The same button alternates between **Start Task** and **Start Rest**. Press **Ctrl+Space** to advance from anywhere in Record.

During rest, type an optional task name or choose one of the last 20 names remembered on this computer. Leave it blank for a numbered task. Names appear in Library and on the replay timeline and are saved as optional `task_name` fields in `session.json`. The next marker ends the previous block. The last block ends with the available data in that connection segment.

In the example above, the clock and the markers tell the same story you will see in playback.

| Session time | Action | What to do |
| --- | --- | --- |
| 00:00 | Calibrate and record | Stay still while FSR collects the baseline. |
| 00:21 | Start Rest · **Ctrl+Space** | Start the first rest block. |
| 00:40 | Start Task · **Ctrl+Space** | Begin mental arithmetic. |
| 00:59 | Start Rest · **Ctrl+Space** | Return to rest. |
| 01:17 | Start Task · **Ctrl+Space** | Begin the second task. |
| 01:35 | Stop and save | Check the summary before the next experiment. |

The solid line shows estimated **ΔHbO** and the dashed line shows estimated **ΔHbR**. Each plot covers up to the latest 60 seconds. Check the vertical scales when comparing sides. Expand **Motion & temperature** to inspect movement or temperature at the same time.

### Finish and repeat

**Stop and save** keeps the final graphs on screen. **Saved** confirms that FSR wrote the files. Check the separate calibration and gap information before you move on. **Edit details…** changes the name and notes without rewriting the samples.

- **New experiment** starts with a clean draft. **Repeat setup…** offers the previous name. Select **Include previous description** only if the notes also apply to this run.
- **Settings → Open details after recording** opens the notes dialog automatically after each recording.
- **Settings** changes the destination for future recordings. Existing sessions stay where they are. The default destination is `Documents\fNIRS Session Recorder\Recordings`.

## Playback

Open **Library** and search by name or description. Select a row to inspect the date, calibration status, notes and block markers. Choose **Play** to start at the beginning, or select a marker to open the recording paused at that instant.

![Library with five example recordings. Mental arithmetic is selected and its four numbered markers appear in the detail pane.](assets/demo-library.png)

**Try the example below.** Follow the cursor from 00:34 to 01:06 at 4× speed. It crosses into Task 1 at 00:40 and Rest 2 at 00:59. The shaded opening interval is calibration.

![The playback cursor moves across both plots and the aligned block timeline, crossing Rest 1, Task 1 and Rest 2.](assets/replay.gif)

*Playback · The block strip always covers the full session. In the 60-second view, an outline marks the interval shown in the graphs.* [Still image](assets/demo-player.png)

| To… | Use |
| --- | --- |
| Find a session | **Ctrl+F** to search the library or **Ctrl+O** to open one session folder |
| Review an archive | **Browse folder…** changes the library view. **Recording folder** takes you back. Neither changes where new sessions are saved. |
| Forget an external entry | **Remove from list** leaves the original files on disk. |
| Go to a specific event | Click a block or choose **Jump to**. For a recording with gaps, use **Show first gap**. |
| Inspect a few seconds | Focus the slider. Press **Space** to play or pause and **←** or **→** to move one second. |
| Get help offline | Press **F1** in the current view. |

## Troubleshooting

| What you see | Next step |
| --- | --- |
| No headband found | Check power and Bluetooth, release the device from other apps and choose **Search again**. |
| Calibration is still waiting | Check contact on the indicated side. Stay still until both sides have enough samples. |
| Calibration only | Recording ended before calibration completed. Inspect the available raw or motion data and repeat the recording if you need optical estimates. |
| Empty recording | No frames arrived. Check the connection before starting again. |
| Interrupted | **Reconnect** starts a fresh baseline in the same session. You can also save the available data. |
| Marker or notes not saved | Restore write access and choose **Retry save**. Starting another block creates a second event with a new time. |
| Save failed | Keep FSR open. Reconnect the original drive, check folder permissions and retry. |
| Cannot play a recording | Keep both files together and check that the session is finished, contains frames and uses format 2. |

<details>
<summary>Identify the headband</summary>

<img src="assets/mendi-headband.png" width="360" alt="Mendi headband with a white forehead sensor housing and adjustable strap">

[Mendi product information](https://www.mendi.io/) · [Photo source](https://www.cosmosconditioning.com/)

</details>

## Recording files

Each session has its own folder. Use **Open folder** in the summary to find it. Copy the whole folder when moving a session to another PC.

| File | Contents |
| --- | --- |
| `frames.csv` | One row per received frame, including calibration. Contains timestamps, segment, phase, raw sensor fields, optical-density changes and bilateral estimates. |
| `session.json` | Name, description, device identity, battery checks, markers, gaps, timing statistics, calibration values and model parameters. |

The files can contain free-text notes and a device identifier. Review them before sharing a session.

<details>
<summary><strong>Signal units, sampling rate and clock semantics</strong></summary>

### Signals

The hemoglobin traces are baseline-relative estimates in **relative units**. Each connection segment uses its own median ambient-corrected baseline. Invalid optical pairs leave gaps in the corresponding estimates. Motion is recorded in raw counts and temperature in °C.

The live model assumes wavelengths of 660 and 805 nm and nominal optical paths of 1 cm. The path length is a model parameter. See the probe assumptions below before using these data for analysis.

### Timing

Format 2 captures `received_ns` at the BLE callback with the host's `perf_counter_ns()`. Session-relative seconds and block markers share this clock. UTC is anchored at session start. Each subscription starts `sequence_number` at 1 and `queue_dropped_total` at 0. These counters describe host-side delivery. The headset supplies no sample clock or device sequence counter.

One Windows V4 test with the BLE throughput profile yielded **31.19 changed bilateral samples per second** over one minute, with a maximum gap of 117 ms. For your own data, check the per-segment rate, minimum, maximum and mean intervals, and queue losses in `session.json`.

</details>

## Experimental SNIRF export and Universal Brain Model

The repository includes an offline workflow for exporting a format 2 session to SNIRF and computing Tiny embeddings. The bundled Mendi V4 profile uses **estimated probe geometry and wavelengths**. The exact hardware revision remains unconfirmed.

<details>
<summary><strong>Export a session and compute embeddings</strong></summary>

Run these PowerShell commands from the FSR repository with [uv](https://docs.astral.sh/uv/). Replace the example session path with the folder containing both recording files. Use fresh output filenames.

```powershell
$env:PYTHONPATH = 'src'
$session = 'C:\Recordings\my-session'
$profile = 'profiles\mendi-v4-estimated.json'

uv run --no-project --python 3.12 --with h5py python -m fsr.ubm export "$session" "$profile" demo.snirf --segment 1
uv run --no-project --python 3.12 --with universal-brain python -m fsr.ubm embed demo.snirf demo.npz --start 10 --start 40
```

**Choose the interval.** The exporter selects the longest eligible run in the requested segment, defaulting to segment 1. It corrects raw intensity for ambient light. Invalid or repeated optical samples, host queue loss, sequence gaps and intervals over 0.4 seconds split runs. A run needs at least 16 seconds and an average of five changed bilateral samples per second. Record several minutes for Meta's low-frequency filter.

**Check the time origin.** Export distributes the original samples evenly between the first and last receipt times, preserving the effective rate. It maps markers onto this grid, using the midpoint for simultaneous arrivals inside the run. The command prints the run's start on the session clock.

**Choose windows.** Each `--start` is relative to the exported run. If that run begins at session time 00:12 and the task starts at 00:40, the corresponding start is approximately 28 seconds. Use the mapped onset for precise alignment. Pass the onset once and let the processor apply its hemodynamic offset. Allow at least 21 seconds of signal after each onset.

The NPZ contains Tiny embeddings, window starts, the model revision and per-channel means and standard deviations for the same windows. Evaluate on separate recordings. The [released weights](https://huggingface.co/facebook/universal-brain-tiny) use the CC BY-NC 4.0 license.

### Probe assumptions

[Mendi](https://www.mendi.io/en-de/pages/science) describes 660/805 nm. A [published device description](https://doi.org/10.20944/preprints202407.0236.v2) reports a shared dual LED and bilateral 30 mm detectors, with a separate 15 mm pulse detector excluded from this export. An [earlier study](https://www.krigolsonlab.com/uploads/4/3/8/4/43848243/boere_hecker___krigolson_2023.pdf#page=2) reports 765/856 nm.

The estimated profile uses the MNE Colin27 10–20 template in head coordinates, with Fpz as the source and detectors 30 mm toward Fp1 and Fp2. SNIRF metadata records profile status, reference, placement, selected segment, session offset and omitted frame count.

For a calibrated profile, supply verified `red_nm` and `ir_nm` values and `left` and `right` objects. Each pair needs `source_head_m` and `detector_head_m` as three-number arrays registered to the MNE head frame in metres. Both separations must be at least 15 mm.

</details>

## Development

<details>
<summary><strong>Run from source on Windows</strong></summary>

Install Python 3.11 and Git on Windows x64. Open PowerShell in the repository root.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python -m pip install --find-links vendor -e .
.\.venv\Scripts\python -m fsr
```

The development wheel in `vendor/` pins the timed mendi-link API. To refresh it from the sibling checkout, run `uv build --wheel --out-dir vendor ../mendi-link` from the repository root.

| Directory | Contents |
| --- | --- |
| `src/fsr/` | Qt interface, acquisition, recording model, playback and analysis tools |
| `profiles/` | Probe profiles for SNIRF export |
| `tests/` | Recorder, interface and export tests |
| `scripts/` | Windows executable and ZIP packaging |
| `assets/` | README screenshots, animations and illustrations |

</details>

<details>
<summary><strong>Test and build a portable release</strong></summary>

```powershell
.\.venv\Scripts\python -m pip install --find-links vendor -e ".[build]"
.\.venv\Scripts\python -m unittest discover -s tests -v
.\.venv\Scripts\python -m PyInstaller --noconfirm "scripts/fNIRS Session Recorder.spec"
.\.venv\Scripts\python scripts/package.py
```

The packaging script verifies `dist/fNIRS-Session-Recorder-Windows-x64.zip`, including both README files and their media. GitHub Actions runs tests and packages Windows builds on pushes to `main`, pull requests and manual runs. Pushing a matching version tag such as `v2.0.0` publishes a GitHub Release with the tested ZIP.

</details>
