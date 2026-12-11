"""Export an FSR session to SNIRF and compute Universal Brain Model embeddings."""

import argparse
import csv
import json
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np

SIDES = ("left", "right")
MIN_RATE_HZ = 5
MAX_GAP_S = 0.4
WINDOW_S = 16
TINY_REVISION = "ff11aae548ba58e318f041e2aed581ee69f85383"


def load_profile(path):
    profile = json.loads(path.read_text(encoding="utf-8"))
    wavelengths = [float(profile["red_nm"]), float(profile["ir_nm"])]
    if not np.isfinite(wavelengths).all() or not 0 < wavelengths[0] < wavelengths[1]:
        raise ValueError("Provide two wavelengths in nm, red first.")
    sources = []
    detectors = []
    for side in SIDES:
        pair = profile[side]
        source = np.asarray(pair["source_head_m"], dtype=float)
        detector = np.asarray(pair["detector_head_m"], dtype=float)
        for xyz in (source, detector):
            if xyz.shape != (3,) or not np.isfinite(xyz).all() or np.linalg.norm(xyz) > 0.3:
                raise ValueError(f"{side}: expected finite MNE head coordinates in metres.")
        distance = np.linalg.norm(source - detector)
        if distance < 0.015 - 1e-9:
            raise ValueError(f"{side}: distance is {distance * 1000:.1f} mm. UBM drops pairs below 15 mm.")
        sources.append(source)
        detectors.append(detector)
    return profile, wavelengths, sources, detectors


def read_runs(path, segment):
    run = []
    previous_raw = previous_ns = previous_number = previous_drops = None
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        required = {"sequence_number", "received_ns", "queue_dropped_total", "elapsed_seconds", "segment"}
        if not required.issubset(reader.fieldnames or []):
            raise ValueError("Unsupported frames.csv. Record a new session with FSR format 2.")
        for row in reader:
            if int(row["segment"]) != segment:
                continue
            stamp = float(row["elapsed_seconds"])
            ns = int(row["received_ns"])
            number = int(row["sequence_number"])
            drops = int(row["queue_dropped_total"])
            if not np.isfinite(stamp) or stamp < 0 or number < 1 or drops < 0:
                raise ValueError("Invalid frame timing or counters.")
            interrupted = False
            if previous_ns is not None:
                if ns < previous_ns or number <= previous_number or drops < previous_drops:
                    raise ValueError("Frame times or counters moved backwards.")
                interrupted = (number != previous_number + 1 or drops != previous_drops
                               or ns - previous_ns > MAX_GAP_S * 1e9)
            raw = tuple(int(row[f"{kind}_{side}"]) for side in SIDES
                        for kind in ("red", "ir", "ambient"))
            values = [raw[i + j] - raw[i + 2] for i in (0, 3) for j in (0, 1)]
            invalid = min(values) <= 0 or (not interrupted and raw == previous_raw)
            previous_raw, previous_ns, previous_number, previous_drops = raw, ns, number, drops
            if run and (invalid or interrupted):
                yield np.asarray(run)
                run = []
            if not invalid:
                if run and stamp < run[-1][0]:
                    raise ValueError("Elapsed time moved backwards.")
                run.append([stamp, *values])
    if run:
        yield np.asarray(run)


def uniform_signal(path, segment):
    candidates = []
    for run in read_runs(path, segment):
        span = run[-1, 0] - run[0, 0]
        if span < WINDOW_S or (len(run) - 1) / span < MIN_RATE_HZ - 1e-8:
            continue
        candidates.append((span, run))
    if not candidates:
        raise ValueError(f"Segment {segment} has no continuous {WINDOW_S}-second run "
                         f"with at least {MIN_RATE_HZ} changed bilateral samples/s.")
    span, run = max(candidates, key=lambda item: item[0])
    # Keep the effective native rate so Meta can apply its own filtering and resampling.
    times = np.linspace(0, span, len(run))
    return run[:, 0], times, run[:, 1:]


def block_events(meta, segment, received, times):
    events = defaultdict(list)
    start, end = received[0], received[-1]
    # A batch with identical receipt times maps to the midpoint of its samples.
    anchors, first, counts = np.unique(received, return_index=True, return_counts=True)
    mapped = (times[first] + times[first + counts - 1]) / 2
    mapped[0], mapped[-1] = 0, times[-1]
    markers = sorted((m["elapsed_seconds"], m["label"]) for m in meta.get("markers", [])
                     if m["segment"] == segment)
    for i, (onset, label) in enumerate(markers):
        stop = markers[i + 1][0] if i + 1 < len(markers) else end
        left = max(onset, start)
        duration = min(stop, end) - left
        if duration > 0:
            begin, finish = np.interp([left, min(stop, end)], anchors, mapped)
            events[label].append([begin, finish - begin, 1.0])
    return events


def export_snirf(session, profile, output, segment=1):
    import h5py

    received, times, values = uniform_signal(session / "frames.csv", segment)
    start = float(received[0])
    description, wavelengths, sources, detectors = load_profile(profile)
    shared = np.array_equal(sources[0], sources[1])
    meta = json.loads((session / "session.json").read_text(encoding="utf-8"))
    recorded_at = datetime.fromisoformat(meta["started_utc"]) + timedelta(seconds=start)
    events = block_events(meta, segment, received, times)

    if output.suffix.lower() != ".snirf":
        raise ValueError("Output filename must end in .snirf.")
    if output.exists():
        raise FileExistsError(output)
    with NamedTemporaryFile(dir=output.parent, delete=False) as temp:
        temporary = Path(temp.name)
    try:
        with h5py.File(temporary, "w") as file:
            file["formatVersion"] = "1.0"
            nirs = file.create_group("nirs")
            tags = nirs.create_group("metaDataTags")
            tags["SubjectID"] = "anonymous"
            tags["MeasurementDate"] = recorded_at.strftime("%Y-%m-%d")
            tags["MeasurementTime"] = recorded_at.strftime("%H:%M:%SZ")
            tags["LengthUnit"] = "m"
            tags["TimeUnit"] = "s"
            tags["FrequencyUnit"] = "Hz"
            tags["ManufacturerName"] = "Mendi"
            tags["FSRProfileStatus"] = description.get("status", "unverified")
            for key in ("reference", "placement"):
                if key in description:
                    tags["FSRProfile" + key.title()] = description[key]
            tags["FSRSegment"] = str(segment)
            tags["FSRStartSeconds"] = str(start)
            with (session / "frames.csv").open(encoding="utf-8-sig", newline="") as stream:
                total = sum(1 for _ in csv.DictReader(stream))
            tags["FSROmittedFrames"] = str(total - len(times))
            tags["FSRSelection"] = "Longest eligible run in selected segment; other segments and runs excluded"
            tags["MNE_coordFrame"] = ["4"]  # FIFFV_COORD_HEAD
            probe = nirs.create_group("probe")
            probe["wavelengths"] = wavelengths
            probe["sourcePos3D"] = sources[:1] if shared else sources
            probe["detectorPos3D"] = detectors
            data = nirs.create_group("data1")
            data["time"] = times
            data["dataTimeSeries"] = values
            for index in range(values.shape[1]):
                measurement = data.create_group(f"measurementList{index + 1}")
                measurement["sourceIndex"] = np.int32(1 if shared else index // 2 + 1)
                measurement["detectorIndex"] = np.int32(index // 2 + 1)
                measurement["wavelengthIndex"] = np.int32(index % 2 + 1)
                measurement["dataType"] = np.int32(1)  # CW amplitude
                measurement["dataTypeIndex"] = np.int32(1)
            for index, (label, blocks) in enumerate(events.items(), start=1):
                stim = nirs.create_group(f"stim{index}")
                stim["name"] = label
                stim["data"] = blocks
        output.hardlink_to(temporary)
    finally:
        temporary.unlink()
    return len(times), float(times[-1]), start


def embed(recording, output, starts):
    import mne
    import torch
    from universal_brain import load_encoder, load_processor

    if not starts or not np.isfinite(starts).all() or min(starts) < 0:
        raise ValueError("Provide at least one finite, non-negative window start.")
    if output.suffix.lower() != ".npz":
        raise ValueError("Output filename must end in .npz.")
    with output.open("xb") as file:
        try:
            processor = load_processor("tiny", device="fnirs", revision=TINY_REVISION)
            raw = mne.io.read_raw_snirf(recording, verbose="ERROR")
            duration = raw.n_times / raw.info["sfreq"]
            if max(starts) + processor.neuro.offset + WINDOW_S > duration + 1e-8:
                raise ValueError("A requested window extends past the recording after the fNIRS offset.")
            inputs = processor(recording, starts=starts, duration=WINDOW_S)
            signal = inputs["x"]
            if (signal.ndim != 3 or signal.shape[1] == 0 or
                    signal.shape[-1] != WINDOW_S * MIN_RATE_HZ or not torch.isfinite(signal).all()):
                raise ValueError("No usable fNIRS windows returned by Meta's processor.")
            encoder = load_encoder("tiny", device="fnirs", revision=TINY_REVISION).eval()
            with torch.inference_mode():
                vectors = encoder(**inputs).mean(dim=1).cpu().numpy()
            if not np.isfinite(vectors).all():
                raise ValueError("The encoder produced non-finite embeddings.")
            # Keep channel means and variability for a simple comparison on the same windows.
            np.savez(file, starts=starts, revision=TINY_REVISION, embeddings=vectors,
                     channel_mean=signal.mean(dim=-1).cpu().numpy(),
                     channel_std=signal.std(dim=-1).cpu().numpy())
        except BaseException:
            file.close()
            output.unlink()
            raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    export = commands.add_parser("export")
    export.add_argument("session", type=Path)
    export.add_argument("profile", type=Path)
    export.add_argument("output", type=Path)
    export.add_argument("--segment", type=int, default=1)
    encode = commands.add_parser("embed")
    encode.add_argument("recording", type=Path)
    encode.add_argument("output", type=Path)
    encode.add_argument("--start", type=float, action="append", required=True)
    args = parser.parse_args()
    try:
        if args.command == "export":
            n, span, start = export_snirf(args.session, args.profile, args.output, args.segment)
            print(f"Exported {n} samples over {span:.2f} s, starting at session time {start:.2f} s.")
        else:
            embed(args.recording, args.output, args.start)
            print(f"Saved embeddings and channel summaries for {len(args.start)} windows.")
    except (KeyError, OSError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
