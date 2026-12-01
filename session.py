"""On-disk session and reproducible baseline-relative optical estimates."""
import csv
import json
from dataclasses import asdict
from datetime import datetime, timezone
from math import log10
from statistics import median
from types import SimpleNamespace
from uuid import uuid4

from mendi_link import Frame, HemoglobinCalibration

SIDES = ("left", "right")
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


class Session:
    def __init__(self, root, device, now):
        self.folder = root / (datetime.now().strftime("%Y-%m-%d_%H-%M-%S_")+uuid4().hex[:8])
        self.folder.mkdir(parents=True)
        self.start = now
        self.count = 0
        self.meta = dict(status="in_progress", started_utc=utc(), device=device, segments=[], battery_checks=[],
                         model=dict(version="relative-mbll-1", red_nm=660, ir_nm=805, **asdict(MODEL),
                                    units="relative units", coefficient_units="M^-1 cm^-1",
                                    scale=1e6, coefficient_source="https://omlc.org/spectra/hemoglobin/summary.html",
                                    assumption="660/805 nm assumed for this unit; earlier Mendi study reports 765/856 nm. Equal nominal paths of 1 cm. IR coefficients interpolated between 804 and 806 nm.",
                                    wavelength_source="https://www.mendi.io/en-de/pages/science",
                                    earlier_study="Boere, Hecker & Krigolson, International Journal of Psychophysiology 195, 112275"))
        self.file = (self.folder/"frames.csv").open("x", encoding="utf-8", newline="")
        self.writer = csv.DictWriter(self.file, fieldnames=["frame_number","timestamp_utc","elapsed_seconds","phase","segment",*RAW,*DERIVED])
        self.writer.writeheader()
        self.file.flush()
        self.segment(now)

    def persist(self):
        tmp = self.folder/"session.tmp"
        tmp.write_text(json.dumps(self.meta, indent=2), encoding="utf-8")
        tmp.replace(self.folder/"session.json")

    def segment(self, now):
        self.segment_start = now
        self.samples = {side: [] for side in SIDES}
        self.base = None
        self.meta["segments"].append(dict(number=len(self.meta["segments"])+1, started_utc=utc(),
                                          start_seconds=now-self.start))
        self.persist()

    def battery(self, data):
        self.meta["battery_checks"].append(data)
        self.persist()

    def append(self, frame, now):
        phase = "recording" if self.base else "baseline"
        row = dict(frame_number=self.count+1,timestamp_utc=utc(),elapsed_seconds=now-self.start,
                   phase=phase,segment=len(self.meta["segments"]))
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
        self.count += 1
        if phase=="baseline" and now-self.segment_start>=20 and min(map(len,self.samples.values()))>=6:
            values = {}
            for side,pairs in self.samples.items():
                values["ir_"+side],values["red_"+side]=map(median,zip(*pairs))
                values["ambient_"+side]=0
            # The estimator accepts the Frame attribute interface. Keep fractional medians.
            self.base=SimpleNamespace(**values)
            self.meta["segments"][-1].update(corrected_baseline=values, baseline_end_seconds=now-self.start,
                                             valid_pairs={k:len(v) for k,v in self.samples.items()})
            self.persist()
        return row

    def finish(self, now):
        self.file.close()
        self.meta.update(status="finished", ended_utc=utc(),elapsed_seconds=now-self.start,frames=self.count)
        self.persist()
