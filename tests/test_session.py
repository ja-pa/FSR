import csv
import json
import math
import tempfile
import unittest
from pathlib import Path

from mendi_link import Frame, TimedFrame
from fsr.session import MODEL, Session


def frame(left=(10001,20001),right=(15001,25001)):
    return Frame(ir_left=left[0],red_left=left[1],ambient_left=1,
                 ir_right=right[0],red_right=right[1],ambient_right=1,
                 temperature_c=28.5,acc_x=5,ang_z=-11)


class RecorderTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.s=Session(Path(tmp.name),{"name":"Replay"},0)
        self.addCleanup(self.s.file.close)

    def record(self, frame, seconds):
        number = self.s.meta["segments"][-1]["frames"] + 1
        return self.s.append(TimedFrame(frame, seconds * 10**9, number, 0))

    def test_markers_are_saved_with_session_time_and_connection_segment(self):
        self.assertFalse(self.s.mark_block("rest", 2 * 10**9))
        for stamp in (0, 4, 8, 12, 16, 20):
            self.record(frame(), stamp)
        self.assertTrue(self.s.mark_block("rest", 22 * 10**9))
        self.s.segment(30 * 10**9)
        self.assertFalse(self.s.mark_block("task", 31 * 10**9))
        for stamp in (30, 34, 38, 42, 46, 50):
            self.record(frame(), stamp)
        self.assertTrue(self.s.mark_block("task", 51 * 10**9))
        meta = json.loads((self.s.folder / "session.json").read_text())
        self.assertEqual(meta["markers"], [
            {"label": "rest", "elapsed_seconds": 22, "segment": 1},
            {"label": "task", "elapsed_seconds": 51, "segment": 2},
        ])

    def test_baseline_and_bilateral_estimates(self):
        s=self.s
        for t in (0,4,8,12,16,20):
            self.record(frame(right=(0,0) if t==8 else (15001,25001)),t)
        self.assertIsNone(s.base)
        self.record(frame(),22)
        self.assertEqual(s.base.red_left,20000)
        # Forward-model a +7 HbO, -3 HbR perturbation on the left.
        od_ir=(MODEL.ir_hbo*7-MODEL.ir_hbr*3)/1e6
        od_red=(MODEL.red_hbo*7-MODEL.red_hbr*3)/1e6
        row=self.record(frame((1+round(10000*10**-od_ir),1+round(20000*10**-od_red))),24)
        self.assertAlmostEqual(row["estimated_delta_hbo_ru_left"],7,delta=.05)
        self.assertAlmostEqual(row["estimated_delta_hbr_ru_left"],-3,delta=.05)
        self.assertEqual(row["estimated_delta_hbr_ru_right"],0)
        bad=self.record(frame((0,0)),26)
        self.assertNotIn("estimated_delta_hbo_ru_left",bad)
        self.assertEqual(bad["estimated_delta_hbo_ru_right"],0)
        self.assertEqual(bad["ang_z"],-11)
        # The file is already readable before normal shutdown.
        with (s.folder/"frames.csv").open() as f:
            saved=list(csv.DictReader(f))
        self.assertEqual(float(saved[-2]["estimated_delta_hbo_ru_left"]),row["estimated_delta_hbo_ru_left"])
        self.assertEqual(saved[-1]["estimated_delta_hbo_ru_left"],"")
        self.assertEqual(json.loads((s.folder/"session.json").read_text())["status"],"in_progress")
        s.segment(40 * 10**9)
        self.assertIsNone(s.base)
        for t in range(40,61,4): self.record(frame((501,701)),t)
        self.assertEqual(self.record(frame((501,701)),62)["estimated_delta_hbo_ru_left"],0)
        s.finish(63 * 10**9)
        meta=json.loads((s.folder/"session.json").read_text())
        self.assertEqual([x["number"] for x in meta["segments"]],[1,2])
        self.assertEqual(meta["frames"],16)
        self.assertEqual(meta["status"],"finished")

    def test_stop_during_baseline(self):
        self.record(frame(),1)
        self.s.finish(3 * 10**9)
        self.assertEqual(self.s.meta["frames"],1)
        self.assertEqual(self.s.meta["elapsed_seconds"],3)

    def test_segment_timing_and_counter_reset(self):
        self.s.append(TimedFrame(frame(), 100, 1, 0))
        self.s.append(TimedFrame(frame(), 40_000_100, 3, 1))
        self.s.segment(100_000_000)
        row = self.s.append(TimedFrame(frame(), 125_000_000, 1, 0))
        self.s.finish(200_000_000)
        first, second = self.s.meta["segments"]
        self.assertEqual(first["rate_hz"], 25)
        self.assertEqual(first["interval_mean_ms"], 40)
        self.assertEqual(first["queue_dropped_total"], 1)
        self.assertIsNone(second["rate_hz"])
        self.assertEqual(row["elapsed_seconds"], 0.125)
        self.assertEqual(row["sequence_number"], 1)
