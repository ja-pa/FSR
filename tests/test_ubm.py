import csv
import json
from importlib.util import find_spec
import tempfile
import unittest
from pathlib import Path

import numpy as np

from fsr.ubm import block_events, export_snirf, uniform_signal


class ExportTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.frames = Path(work.name) / "frames.csv"

    def write_frames(self, timestamps, repeat=False, loss_at=None):
        with self.frames.open("w", newline="") as file:
            writer = csv.writer(file)
            writer.writerow(("sequence_number", "received_ns", "queue_dropped_total", "elapsed_seconds", "segment", "red_left", "ir_left", "ambient_left",
                             "red_right", "ir_right", "ambient_right"))
            for index, timestamp in enumerate(timestamps):
                dropped = int(loss_at is not None and index >= loss_at)
                writer.writerow((index + 1 + dropped, round(timestamp * 1e9), dropped, timestamp,
                                 1, 200 + (0 if repeat else index), 301, 1, 402, 502, 2))

    def test_equal_receipt_times_preserve_samples_and_map_markers(self):
        stamps = [i / 10 for i in range(201)]
        stamps[101] = stamps[100]
        self.write_frames(stamps)
        received, times, values = uniform_signal(self.frames, 1)
        np.testing.assert_array_equal(values[:, 0], np.arange(201) + 199)
        self.assertTrue(np.all(np.diff(times) > 0))
        self.assertEqual(times[-1], 20)
        meta = {"markers": [{"segment": 1, "elapsed_seconds": 10, "label": "task"}]}
        events = block_events(meta, 1, received, times)
        self.assertAlmostEqual(events["task"][0][0], 10.05)

    def test_queue_loss_splits_even_with_short_gap(self):
        self.write_frames([i / 10 for i in range(201)], loss_at=100)
        with self.assertRaisesRegex(ValueError, "no continuous"):
            uniform_signal(self.frames, 1)

    def test_old_schema_is_rejected(self):
        self.frames.write_text("frame_number,elapsed_seconds,segment\n1,0,1\n")
        with self.assertRaisesRegex(ValueError, "format 2"):
            uniform_signal(self.frames, 1)

    @unittest.skipUnless(find_spec("h5py"), "SNIRF export requires h5py")
    def test_shared_source_and_profile_provenance(self):
        import h5py

        self.write_frames([i / 10 for i in range(301)])
        folder = self.frames.parent
        meta = {"started_utc": "2026-12-11T09:00:00+00:00",
                "markers": [{"segment": 1, "elapsed_seconds": 5, "label": "rest"}]}
        (folder / "session.json").write_text(json.dumps(meta))
        profile = Path(__file__).resolve().parents[1] / "profiles" / "mendi-v4-estimated.json"
        output = folder / "test.snirf"
        export_snirf(folder, profile, output)
        with h5py.File(output) as file:
            nirs = file["nirs"]
            self.assertEqual(nirs["probe/sourcePos3D"].shape, (1, 3))
            self.assertEqual(nirs["metaDataTags/FSRProfileStatus"].asstr()[()], "estimated")
            self.assertEqual(nirs["data1/measurementList3/sourceIndex"][()], 1)
            self.assertEqual(nirs["data1/measurementList3/detectorIndex"][()], 2)
            np.testing.assert_allclose(nirs["stim1/data"][:], [[5, 25, 1]])

    def test_slow_duplicate_and_interrupted_data_cannot_be_upsampled(self):
        for timestamps, repeat in [
            (range(30), False),
            ([i / 10 for i in range(300)], True),
            ([i / 10 for i in range(100)] + [20 + i / 10 for i in range(100)], False),
        ]:
            self.write_frames(timestamps, repeat=repeat)
            with self.assertRaisesRegex(ValueError, "no continuous"):
                uniform_signal(self.frames, 1)

    def test_changed_samples_keep_their_rate_and_ambient_is_subtracted(self):
        self.write_frames([3 + i / 10 for i in range(201)])
        received, times, values = uniform_signal(self.frames, 1)
        self.assertEqual(received[0], 3)
        self.assertAlmostEqual(times[1], 0.1)
        self.assertEqual(values[0].tolist(), [199, 300, 400, 500])

    def test_markers_are_clipped_to_exported_run(self):
        meta = {"markers": [
            {"label": "rest", "elapsed_seconds": 2, "segment": 1},
            {"label": "task", "elapsed_seconds": 8, "segment": 1},
            {"label": "rest", "elapsed_seconds": 9, "segment": 2},
        ]}
        self.assertEqual(block_events(meta, 1, np.array([4, 10]), np.array([0., 6.])), {
            "rest": [[0, 4, 1.0]],
            "task": [[4, 2, 1.0]],
        })
