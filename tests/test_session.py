import csv
import json
import math
import tempfile
import unittest
from pathlib import Path

from mendi_link import Frame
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

    def test_baseline_and_bilateral_estimates(self):
        s=self.s
        for t in (0,4,8,12,16,20):
            s.append(frame(right=(0,0) if t==8 else (15001,25001)),t)
        self.assertIsNone(s.base)
        s.append(frame(),22)
        self.assertEqual(s.base.red_left,20000)
        # Forward-model a +7 HbO, -3 HbR perturbation on the left.
        od_ir=(MODEL.ir_hbo*7-MODEL.ir_hbr*3)/1e6
        od_red=(MODEL.red_hbo*7-MODEL.red_hbr*3)/1e6
        row=s.append(frame((1+round(10000*10**-od_ir),1+round(20000*10**-od_red))),24)
        self.assertAlmostEqual(row["estimated_delta_hbo_ru_left"],7,delta=.05)
        self.assertAlmostEqual(row["estimated_delta_hbr_ru_left"],-3,delta=.05)
        self.assertEqual(row["estimated_delta_hbr_ru_right"],0)
        bad=s.append(frame((0,0)),26)
        self.assertNotIn("estimated_delta_hbo_ru_left",bad)
        self.assertEqual(bad["estimated_delta_hbo_ru_right"],0)
        self.assertEqual(bad["ang_z"],-11)
        # The file is already readable before normal shutdown.
        with (s.folder/"frames.csv").open() as f:
            saved=list(csv.DictReader(f))
        self.assertEqual(float(saved[-2]["estimated_delta_hbo_ru_left"]),row["estimated_delta_hbo_ru_left"])
        self.assertEqual(saved[-1]["estimated_delta_hbo_ru_left"],"")
        self.assertEqual(json.loads((s.folder/"session.json").read_text())["status"],"in_progress")
        s.segment(40)
        self.assertIsNone(s.base)
        for t in range(40,61,4): s.append(frame((501,701)),t)
        self.assertEqual(s.append(frame((501,701)),62)["estimated_delta_hbo_ru_left"],0)
        s.finish(63)
        meta=json.loads((s.folder/"session.json").read_text())
        self.assertEqual([x["number"] for x in meta["segments"]],[1,2])
        self.assertEqual(meta["frames"],16)
        self.assertEqual(meta["status"],"finished")

    def test_stop_during_baseline(self):
        self.s.append(frame(),1)
        self.s.finish(3)
        self.assertEqual(self.s.meta["frames"],1)
        self.assertEqual(self.s.meta["elapsed_seconds"],3)
