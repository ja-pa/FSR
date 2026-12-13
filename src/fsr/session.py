"""On-disk session and reproducible baseline-relative optical estimates."""
import csv
import json
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from math import log10
from statistics import median
from types import SimpleNamespace
from uuid import uuid4

from mendi_link import Frame, HemoglobinCalibration, TimedFrame

SIDES = ("left", "right")
BLOCK_LABELS = ("rest", "task")
RAW = tuple(field.name for field in Frame.DESCRIPTOR.fields)
MODEL = HemoglobinCalibration(ir_hbo=(836+844)/2, ir_hbr=(737.08+730.28)/2,
                              red_hbo=319.6, red_hbr=3226.56, ir_path_cm=1, red_path_cm=1)
DERIVED = [f"{key}_{side}" for side in SIDES for key in
           ("delta_od_ir", "delta_od_red", "estimated_delta_hbo_ru", "estimated_delta_hbr_ru")]
PLOTS = [f"estimated_delta_{species}_ru_{side}" for side in SIDES for species in ("hbo","hbr")] + [
    "acc_x","acc_y","acc_z","ang_x","ang_y","ang_z","temperature_c"]


def utc():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def corrected(frame, side):
    ambient = getattr(frame, "ambient_"+side)
    return tuple(getattr(frame, key+"_"+side)-ambient for key in ("ir","red"))


def save_metadata(folder, meta):
    target = folder / "session.json"
    tmp = folder / f".session-{uuid4().hex}.tmp"
    try:
        tmp.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(target)
    finally:
        tmp.unlink(missing_ok=True)


def experiment_name(meta):
    return meta.get("name") or datetime.fromisoformat(meta["started_utc"]).astimezone().strftime("%Y-%m-%d %H:%M:%S")


class Session:
    def __init__(self, root, device, now, name="", description=""):
        self.origin = datetime.now(timezone.utc)
        self.folder = root / (datetime.now().strftime("%Y-%m-%d_%H-%M-%S_")+uuid4().hex[:8])
        self.folder.mkdir(parents=True)
        self.start = now
        self.count = 0
        self.last_frame = None
        self.final_time = None
        self.meta = dict(status="in_progress", started_utc=self.origin.isoformat(), device=device,
                         format_version=2, clock="perf_counter_ns", start_ns=now, segments=[], battery_checks=[],
                         markers=[], gaps=[],
                         model=dict(version="relative-mbll-1", red_nm=660, ir_nm=805, **asdict(MODEL),
                                    units="relative units", coefficient_units="M^-1 cm^-1",
                                    scale=1e6, coefficient_source="https://omlc.org/spectra/hemoglobin/summary.html",
                                    assumption="660/805 nm assumed for this unit; earlier Mendi study reports 765/856 nm. Equal nominal paths of 1 cm. IR coefficients interpolated between 804 and 806 nm.",
                                    wavelength_source="https://www.mendi.io/en-de/pages/science",
                                    earlier_study="Boere, Hecker & Krigolson, International Journal of Psychophysiology 195, 112275"))
        self.meta.update(name=name.strip() or experiment_name(self.meta), description=description)
        self.file = (self.folder/"frames.csv").open("x", encoding="utf-8", newline="")
        self.writer = csv.DictWriter(self.file, fieldnames=["sequence_number","received_ns","queue_dropped_total","timestamp_utc","elapsed_seconds","phase","segment",*RAW,*DERIVED])
        try:
            self.writer.writeheader()
            self.file.flush()
            self.segment(now)
        except Exception:
            self.file.close()
            raise

    def persist(self):
        save_metadata(self.folder, self.meta)

    def elapsed(self, now):
        return (now - self.start) / 1_000_000_000

    def segment(self, now):
        self.previous_ns = None
        self.first_ns = None
        self.segment_start = now
        self.samples = {side: [] for side in SIDES}
        self.base = None
        self.meta["segments"].append(dict(number=len(self.meta["segments"])+1, started_utc=utc(),
                                          start_seconds=self.elapsed(now), frames=0, optical_frames=0, queue_dropped_total=0,
                                          rate_hz=None, interval_min_ms=None, interval_max_ms=None,
                                          interval_mean_ms=None))
        self.persist()

    def battery(self, data):
        self.meta["battery_checks"].append(data)
        self.persist()

    def mark_block(self, label, now):
        if not self.stage_marker(label,now):
            return False
        self.persist()
        return True

    def stage_marker(self, label, now, task_name=""):
        if label not in BLOCK_LABELS:
            raise ValueError(f"Unknown block label: {label}")
        if self.base is None or self.meta["segments"][-1].get("interrupted_utc"):
            return False
        marker = dict(label=label, elapsed_seconds=self.elapsed(now), segment=len(self.meta["segments"]))
        if label == "task" and task_name.strip():
            marker["task_name"] = task_name.strip()
        self.meta["markers"].append(marker)
        return True

    def append(self, sample: TimedFrame):
        frame = sample.frame
        now = sample.received_ns
        elapsed = self.elapsed(now)
        segment = self.meta["segments"][-1]
        if self.previous_ns is None:
            self.first_ns = now
        else:
            interval = (now - self.previous_ns) / 1e6
            if interval < 0:
                raise ValueError("BLE receipt time moved backwards")
            for key, compare in (("interval_min_ms", min), ("interval_max_ms", max)):
                old = segment[key]
                segment[key] = interval if old is None else compare(old, interval)
            span = now - self.first_ns
            segment["interval_mean_ms"] = span / segment["frames"] / 1e6
            if span:
                segment["rate_hz"] = segment["frames"] * 1e9 / span
        self.previous_ns = now
        segment["frames"] += 1
        segment["queue_dropped_total"] = sample.queue_dropped_total
        phase = "recording" if self.base else "baseline"
        row = dict(sequence_number=sample.sequence_number, received_ns=now,
                   queue_dropped_total=sample.queue_dropped_total,
                   timestamp_utc=(self.origin + timedelta(seconds=elapsed)).isoformat(),
                   elapsed_seconds=elapsed, phase=phase, segment=segment["number"])
        row.update({name:getattr(frame,name) for name in RAW})
        for side in SIDES:
            ir, red = corrected(frame,side)
            if min(ir,red)<=0:
                continue
            if phase=="baseline":
                self.samples[side].append((ir,red))
            else:
                change = MODEL.estimate(frame, baseline=self.base, channel=side)
                row.update({f"delta_od_ir_{side}": log10(getattr(self.base,"ir_"+side)/ir),
                            f"delta_od_red_{side}": log10(getattr(self.base,"red_"+side)/red),
                            f"estimated_delta_hbo_ru_{side}":change.delta_hbo_um,
                            f"estimated_delta_hbr_ru_{side}":change.delta_hbr_um})
        self.writer.writerow(row)
        self.file.flush()
        if self.last_frame:
            last,number,index = self.last_frame
            if index != row["segment"] or sample.sequence_number != number+1 or elapsed-last>0.4:
                self.meta["gaps"].append(last)
        self.last_frame=(elapsed,sample.sequence_number,row["segment"])
        if any(key in row for key in PLOTS[:4]):
            segment["optical_frames"] += 1
        self.count += 1
        if phase=="baseline" and now-self.segment_start>=20_000_000_000 and min(map(len,self.samples.values()))>=6:
            values = {}
            for side,pairs in self.samples.items():
                values["ir_"+side],values["red_"+side]=map(median,zip(*pairs))
                values["ambient_"+side]=0
            # The estimator accepts the Frame attribute interface. Keep fractional medians.
            self.base=SimpleNamespace(**values)
            self.meta["segments"][-1].update(corrected_baseline=values, baseline_end_seconds=self.elapsed(now),
                                             valid_pairs={k:len(v) for k,v in self.samples.items()})
            self.persist()
        return row

    def finish(self, now):
        self.file.close()
        if self.final_time is None:
            self.final_time=now
            if self.last_frame and self.meta["segments"][-1].get("interrupted_utc") and self.elapsed(now)>self.last_frame[0]:
                self.meta["gaps"].append(self.last_frame[0])
        now=self.final_time
        self.meta.update(status="finished", ended_utc=utc(),elapsed_seconds=self.elapsed(now),frames=self.count)
        self.persist()
