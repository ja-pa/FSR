"""Metadata-only library queries and on-demand playback decoding."""

import csv
import json
from datetime import datetime
from math import isfinite

import numpy as np

from fsr.session import PLOTS, experiment_name, save_metadata


def metadata(folder):
    meta = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    if not isinstance(meta, dict):
        raise ValueError("Invalid session metadata.")
    if meta.get("format_version") != 2:
        raise ValueError("Unsupported format. Choose a format 2 recording.")
    try:
        datetime.fromisoformat(meta["started_utc"]).astimezone().timestamp()
        if not isinstance(meta["segments"], list) or not isinstance(meta["markers"], list):
            raise ValueError
        if meta["status"] not in ("finished", "in_progress"):
            raise ValueError
        if not all(isinstance(meta.get(k, ""), str) for k in ("name", "description")):
            raise ValueError
        if meta["status"] == "finished":
            if not isinstance(meta["frames"], int) or meta["frames"] < 0:
                raise ValueError
            if not isfinite(meta["elapsed_seconds"]) or meta["elapsed_seconds"] < 0:
                raise ValueError
        for segment in meta["segments"]:
            if not isfinite(segment["start_seconds"]):
                raise ValueError
            for key in ("rate_hz", "baseline_end_seconds"):
                if segment.get(key) is not None and not isfinite(segment[key]):
                    raise ValueError
        if not isinstance(meta.get("gaps", []), list) or any(
            not isfinite(t) or t < 0 for t in meta.get("gaps", [])
        ):
            raise ValueError
        for marker in meta["markers"]:
            if not isinstance(marker.get("task_name", ""), str):
                raise ValueError
            if not isfinite(marker["elapsed_seconds"]) or not isinstance(marker["label"], str):
                raise ValueError
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError, OSError) as exc:
        raise ValueError("Damaged session metadata. Check session.json.") from exc
    meta["name"] = experiment_name(meta)
    return meta


def edit_details(folder, name, description):
    meta = metadata(folder)
    if meta["status"] != "finished":
        raise ValueError("Finish the recording before editing details.")
    meta.update(name=name, description=description)
    save_metadata(folder, meta)
    return meta


def marker_events(meta):
    for marker in meta["markers"]:
        label = marker["label"].capitalize()
        if label == "Task" and marker.get("task_name"):
            label += " · " + marker["task_name"]
        yield marker["elapsed_seconds"], label


def playback_data(folder, meta):
    rows = []
    events = list(marker_events(meta))
    regions = []
    for i, segment in enumerate(meta["segments"]):
        start = segment["start_seconds"]
        events.append((start, "Calibration"))
        end = segment.get("baseline_end_seconds")
        if end is None:
            following = meta["segments"][i + 1 : i + 2]
            end = following[0]["start_seconds"] if following else meta["elapsed_seconds"]
        regions.append((start, end, "Calibration"))
    previous = None
    with (folder / "frames.csv").open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not {"elapsed_seconds", "segment", "sequence_number", *PLOTS}.issubset(reader.fieldnames or []):
            raise ValueError("Missing signal columns in frames.csv.")
        for row in reader:
            t = float(row["elapsed_seconds"])
            segment = int(row["segment"])
            sequence = int(row["sequence_number"])
            if not isfinite(t) or t < 0 or (previous and t < previous[0]):
                raise ValueError("Invalid frame times.")
            if previous:
                last, last_segment, last_number = previous
                if segment != last_segment or sequence != last_number + 1 or t - last > 0.4:
                    rows.append([last, *([np.nan] * len(PLOTS))])
                    regions.append((last, t, "Gap"))
                    events.append((last, "Gap"))
            rows.append([t, *(float(row[key]) if row[key] != "" else np.nan for key in PLOTS)])
            previous = t, segment, sequence
        if reader.line_num - 1 != meta["frames"] or not rows:
            raise ValueError("Missing or incomplete frames.csv. Check the original recording.")
    if rows[-1][0] > meta["elapsed_seconds"] + 0.001:
        raise ValueError("Recording duration does not match frames.csv.")
    if (
        meta["segments"]
        and meta["segments"][-1].get("interrupted_utc")
        and rows[-1][0] < meta["elapsed_seconds"]
    ):
        regions.append((rows[-1][0], meta["elapsed_seconds"], "Gap"))
        events.append((rows[-1][0], "Gap"))
    return np.asarray(rows), sorted(events), regions


def outcome(meta):
    if not meta.get("frames"):
        return "Empty recording"
    segments = meta["segments"]
    complete = sum(seg.get("baseline_end_seconds") is not None for seg in segments)
    facts = []
    if not complete:
        facts.append("Calibration only")
    elif complete < len(segments):
        facts.append(f"{complete}/{len(segments)} segments calibrated")
    if complete and segments and all(seg.get("optical_frames") == 0 for seg in segments):
        facts.append("No optical estimates")
    gaps = meta.get("gaps")
    if gaps:
        facts.append(f"{len(gaps)} gap" + ("s" if len(gaps) != 1 else ""))
    elif gaps is None and (len(segments) > 1 or any(seg.get("interrupted_utc") for seg in segments)):
        facts.append("Interrupted")
    return " · ".join(facts) or "Calibration complete"


def numbered(events):
    counts = {}
    for stamp, label in events:
        kind, separator, name = label.partition(" · ")
        if kind in ("Rest", "Task"):
            counts[kind] = counts.get(kind, 0) + 1
            label = f"{kind} {counts[kind]}{separator}{name}"
        yield stamp, label
