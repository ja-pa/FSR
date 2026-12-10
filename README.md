<p align="center"><img src="assets/logo.png" width="100" alt="FSR optical traces logo"></p>

# fNIRS Session Recorder

**Recording requires a Mendi V4 headband and a Windows x64 PC with Bluetooth Low Energy (BLE).**

FSR connects to your headband over Bluetooth and saves its optical, motion, and temperature readings to a timestamped CSV. Watch the left and right forehead signals while you record, then open the session folder to analyze the data. The portable app includes its Bluetooth client. [mendi-link](https://github.com/ja-pa/mendi-link)

<p><img src="assets/mendi-headband.png" width="420" alt="Mendi headband with a curved white forehead sensor housing and an adjustable gray strap"></p>

*Mendi headband. [Product information](https://www.mendi.io/) · [Photo source](https://www.cosmosconditioning.com/)*

![The Qt recording window showing bilateral hemoglobin estimates, acceleration, gyroscope, temperature, and headset status](assets/recorder.png)

*The running application displaying synthetic example signals.*

## Record a session

1. Download the Windows x64 ZIP from [Releases](https://github.com/ja-pa/FSR/releases). Development builds are available as artifacts from successful [Windows builds](https://github.com/ja-pa/FSR/actions/workflows/windows.yml).
2. Extract the entire folder and open **fNIRS Session Recorder.exe**. Enable Bluetooth and release the headband from any other connected app.
3. Choose **Find headbands**, select your device, and **Connect**. Check the battery, fit the headband, then choose **Calibrate and record**.
4. Rest quietly for at least 20 seconds. Recording begins when both sides have at least six valid optical pairs. If the connection drops, **Reconnect** starts a fresh baseline in the same session.
5. Choose **Stop and save**, then **Open session folder**. Sessions live in `Documents\fNIRS Session Recorder\Recordings`.

## What gets saved

| File | Contents |
| --- | --- |
| `frames.csv` | PC receipt time in UTC, elapsed seconds, segment and phase, all raw headset fields, optical-density changes, and bilateral estimated ΔHbO and ΔHbR. |
| `session.json` | Headband identity, battery checks, baseline medians, model version and coefficients, start and finish information. |

The plots cover the latest 60 seconds. Each CSV row corresponds to one received headset frame, including frames collected during baseline. The one-second pause between optical requests yielded a median interval of approximately 3.1 seconds on the tested unit. Use the timestamps to measure the rate of your own recording.

Hemoglobin traces are baseline-relative estimates in **relative units**. The model assumes 660 and 805 nm wavelengths and nominal 1 cm optical paths. Each segment uses its own median ambient-corrected baseline. Invalid optical pairs leave gaps in the corresponding estimates. Motion is recorded in raw counts and temperature in °C.

## Repository layout

| Directory | Contents |
| --- | --- |
| `src/fsr/` | Qt application, headband acquisition, recording model, and app icon |
| `tests/` | Recorder tests |
| `scripts/` | Windows executable and ZIP packaging |
| `assets/` | README images |

## Run from source

On Windows x64, install Python 3.11 and Git. From the repository root, run these commands in PowerShell.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python -m pip install -e .
.\.venv\Scripts\python -m fsr
```

The dependency file installs mendi-link directly from a pinned GitHub commit that starts continuous V4 optical sampling and requests the Windows BLE throughput profile. [Pinned mendi-link source](https://github.com/ja-pa/mendi-link/tree/cd6479c23ed57782fb6d6f13b689ec37103627e8)

## Build a portable release

```powershell
.\.venv\Scripts\python -m pip install -e ".[build]"
.\.venv\Scripts\python -m unittest discover -s tests -v
.\.venv\Scripts\python -m PyInstaller --noconfirm "scripts/fNIRS Session Recorder.spec"
.\.venv\Scripts\python scripts/package.py
```

The verified ZIP is written to `dist/fNIRS-Session-Recorder-Windows-x64.zip`. GitHub Actions runs tests and packages Windows builds on pushes to `main`, pull requests, and manual runs. To publish a GitHub Release, push a version tag such as `v1.0.0`. The release job attaches the same tested ZIP to the tag.
