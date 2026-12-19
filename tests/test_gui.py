"""Exercise the recorder and review workflow without touching real user settings."""

import csv
import os
import tempfile
import time
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtCore as C, QtWidgets as W
from PySide6.QtTest import QTest
from mendi_link import Frame, TimedFrame
from fsr.dialogs import DetailsDialog, check_folder
from fsr.player import Player
from fsr.recordings import edit_details, metadata, playback_data
from fsr.session import PLOTS, Session
from fsr.studio import Window


class GuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = W.QApplication.instance() or W.QApplication([])

    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name) / "Měření číslo dvě"
        self.root.mkdir()
        self.settings = C.QSettings(str(self.root.parent / "test.ini"), C.QSettings.IniFormat)
        settings = patch("fsr.studio.C.QSettings", return_value=self.settings)
        settings.start()
        self.addCleanup(settings.stop)

    def wait_for(self, condition):
        limit = time.monotonic() + 5
        while not condition() and time.monotonic() < limit:
            QTest.qWait(15)
        self.assertTrue(condition())

    def window(self):
        window = Window()
        self.addCleanup(self.shutdown, window)
        self.wait_for(lambda: window.state == "idle")
        return window

    def test_update_guard_and_recovery(self):
        window = self.window()
        for flag in ("active", "saving", "closing"):
            setattr(window, flag, True)
            self.assertFalse(window.prepare_update())
            setattr(window, flag, False)
        window.state = "baseline"
        self.assertFalse(window.prepare_update())
        window.state = "idle"
        self.assertTrue(window.prepare_update())
        self.assertFalse(window.worker.isRunning())
        window.resume_update()
        self.assertTrue(window.isEnabled())
        self.wait_for(window.worker.isRunning)

    def shutdown(self, window):
        with patch.object(window, "confirm_close", return_value=True):
            window.close()
        self.wait_for(lambda: not window.worker.isRunning())
        self.app.processEvents()

    def test_settings_folder_and_restart(self):
        window = self.window()

        def select():
            dialog = self.app.activeModalWidget()
            dialog.path.setText(str(self.root))
            dialog.accept()

        C.QTimer.singleShot(0, select)
        window.show_settings()
        self.shutdown(window)
        self.assertEqual(self.window().root, self.root)
        with patch.object(W.QMessageBox, "warning") as warn:
            self.assertFalse(check_folder(window, self.root / "disconnected"))
            warn.assert_called_once()

    def test_edit_preserves_frames_and_metadata(self):
        session = Session(self.root, {}, 0, "Pokus", "Řádek 1\nŘádek 2")
        session.append(TimedFrame(Frame(acc_x=2), 1, 1, 0))
        session.finish(2)
        folder = session.folder
        original = metadata(folder)
        frames = (folder / "frames.csv").read_bytes()
        dialog = DetailsDialog(None, original, lambda *args: edit_details(folder, *args), folder, saved=True)
        dialog.description.setPlainText("Změněno\npo měření")
        with patch.object(W.QMessageBox, "question", return_value=W.QMessageBox.Discard):
            dialog.reject()
        self.assertEqual(metadata(folder), original)
        with (
            patch("fsr.recordings.save_metadata", side_effect=OSError("disk")),
            patch.object(W.QMessageBox, "warning"),
        ):
            self.assertFalse(dialog.commit())
        self.assertTrue(dialog.commit())
        self.assertEqual(metadata(folder), dict(original, description="Změněno\npo měření"))
        self.assertEqual((folder / "frames.csv").read_bytes(), frames)

    def test_partial_damaged_and_unsupported_sessions(self):
        self.settings.setValue("recordingsFolder", str(self.root))
        window = self.window()
        library = window.library
        session = Session(self.root, {}, 0, "Partial")
        session.file.close()
        for name, content in [("Damaged", "{"), ("Old", '{"format_version": 1}')]:
            folder = self.root / name
            folder.mkdir()
            (folder / "session.json").write_text(content)
        library.refresh()
        for query, status in [("Partial", "Incomplete"), ("Damaged", "Damaged"), ("Old", "Unsupported")]:
            library.search.setText(query)
            self.assertEqual(library.table.currentItem().text(3), status)
            self.assertFalse(library.play.isEnabled())
            self.assertFalse(library.edit.isEnabled())
        library.search.setText("unmatched")
        self.assertIn("No matches", library.info.toPlainText())

    def test_saved_dialog_and_playback_without_headset(self):
        self.settings.setValue("recordingsFolder", str(self.root))
        window = self.window()
        session = Session(self.root, {}, 0)
        session.append(TimedFrame(Frame(acc_x=2), 1, 1, 0))
        session.finish(2_000_000_000)
        visited = []

        def interact():
            dialog = self.app.activeModalWidget()
            if isinstance(dialog, DetailsDialog):
                visited.append(dialog.windowTitle())
                dialog.name.setText("Klid")
                dialog.description.setPlainText("Zapsáno až po měření")
                dialog.accept()
            elif isinstance(dialog, Player):
                visited.append("playback")
                QTest.keyClick(dialog, C.Qt.Key_Escape)
            elif dialog:
                dialog.reject()

        C.QTimer.singleShot(50, interact)
        window.review(session.folder, session.meta)
        window.tabs.setCurrentIndex(1)
        self.assertEqual(window.library.selected(), session.folder)
        C.QTimer.singleShot(50, interact)
        QTest.mouseClick(window.library.play, C.Qt.LeftButton)
        self.assertEqual(visited, ["Session saved", "playback"])
        self.assertEqual(metadata(session.folder)["name"], "Klid")

    def test_close_while_receiving(self):
        import asyncio

        @asynccontextmanager
        async def frames(**kwargs):
            async def stream():
                n = 0
                while True:
                    n += 1
                    yield TimedFrame(Frame(acc_x=n), time.perf_counter_ns(), n, 0)
                    await asyncio.sleep(0.01)

            yield stream()

        self.settings.setValue("recordingsFolder", str(self.root))
        window = self.window()
        window.worker.headset = SimpleNamespace(timed_frames=frames)
        window.worker.identity = {"name": "Replay"}
        window.worker.battery_data = {}
        window.choose_state("connected")
        window.draft.update(name="Před startem", description="První\nDruhý")
        window.primary.click()
        self.wait_for(lambda: window.active and window.frames > 1)
        self.assertTrue(window.library.busy)
        self.assertEqual(metadata(window.folder)["description"], "První\nDruhý")
        self.assertEqual(window.folder.parent, self.root)
        old_path = window.path.text()
        window.root = self.root / "next"
        window.update_experiment()
        self.assertEqual(window.path.text(), old_path)
        window.worker.send("details", ("Upraveno", "Poznámky"))
        with patch.object(window, "confirm_close", return_value=False):
            window.close()
        self.assertTrue(window.worker.isRunning())
        self.shutdown(window)
        meta = metadata(window.folder)
        self.assertEqual(meta["status"], "finished")
        self.assertEqual(meta["description"], "Poznámky")
        self.assertGreater(meta["frames"], 1)

    def test_ten_minute_playback(self):
        session = Session(self.root, {}, 0, "", "Zátěž")
        folder = session.folder
        session.file.close()
        count = 0
        with (folder / "frames.csv").open("w", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(["elapsed_seconds", "segment", "sequence_number", *PLOTS])
            for i in range(610 * 31):
                if 300 * 31 <= i < 305 * 31:
                    continue
                count += 1
                writer.writerow([i / 31, 1 if i < 300 * 31 else 2, i + 1, *([i % 80] * len(PLOTS))])
        session.count = count
        session.meta["segments"][0]["baseline_end_seconds"] = 20
        session.segment(305_000_000_000)
        session.meta["markers"] = [{"elapsed_seconds": 55, "label": "rest", "segment": 1}]
        session.finish(610_000_000_000)
        self.settings.setValue("recordingsFolder", str(self.root))
        window = self.window()
        window.tabs.setCurrentIndex(1)
        library = window.library
        library.search.setText("zátěž")
        self.assertEqual(library.selected(), folder)
        meta = metadata(folder)
        data, events, regions = playback_data(folder, meta)
        self.assertTrue(any(label == "Gap" for _, _, label in regions))
        self.assertEqual(len(data), count + 1)
        player = Player(library, meta, data, events, regions)
        player.show()
        self.addCleanup(player.close)
        player.events.activated.emit(player.events.findData(55))
        self.assertEqual(player.position, 55)
        player.view.setCurrentIndex(1)
        player.slider.setValue(320000)
        self.assertEqual(player.limits, (290, 350))
        for index in range(4):
            player.speed.setCurrentIndex(index)
            player.toggle()
            player.last_tick -= 1
            start = player.position
            player.tick()
            self.assertAlmostEqual(player.position - start, player.speed.currentData(), delta=0.1)
            player.toggle()
        player.seek(610)
        self.assertEqual(player.clock.text(), "10:10 / 10:10")
        player.close()
        self.assertEqual(library.selected(), folder)
        self.assertEqual(library.search.text(), "zátěž")

    def test_summary_reset_and_explicit_repeat(self):
        self.settings.setValue("recordingsFolder", str(self.root))
        w = self.window()
        self.assertTrue(w.device.isHidden())
        self.assertFalse(w.find.isHidden())
        w.on_event("devices", [("Mendi", "example")])
        w.on_event("state", ("connected", "Ready"))
        session = Session(self.root, {}, 0, "Count", "Check this note")
        session.append(TimedFrame(Frame(acc_x=2), 1, 1, 0))
        session.finish(2_000_000_000)
        w.on_event("new", (session.folder, 0, "Count", session.meta["started_utc"]))
        w.on_event("marker", ("task", 1, ""))
        with patch.object(w, "review") as dialog:
            w.on_event("saved", (session.folder, session.meta))
            w.on_event("state", ("idle", "Released"))
            self.app.processEvents()
            dialog.assert_not_called()
        self.assertEqual(w.title.text(), "Count")
        self.assertEqual(w.path.text(), str(session.folder))
        self.assertTrue(w.age.isHidden())
        self.assertIn("Saved", w.windowTitle())
        self.assertEqual(len(w.graphs.lines), 1)
        w.next.click()
        self.assertEqual(w.title.text(), "New experiment")
        self.assertFalse(w.graphs.lines)
        self.assertFalse(w.stats.text())
        self.assertIsNone(w.folder)
        self.assertEqual(w.draft, dict(name="", description=""))
        self.assertEqual(w.device.currentData(), "example")
        C.QTimer.singleShot(0, lambda: self.app.activeModalWidget().accept())
        w.again.click()
        self.assertEqual(w.draft, dict(name="Count", description=""))

        def include_previous():
            dialog = self.app.activeModalWidget()
            dialog.include.click()
            dialog.accept()

        C.QTimer.singleShot(0, include_previous)
        w.again.click()
        self.assertEqual(w.draft, dict(name="Count", description="Check this note"))

    def test_calibration_and_shortcuts(self):
        w = self.window()
        w.show()
        w.activateWindow()
        w.active = True
        w.frames = 0
        w.on_event("baseline", time.perf_counter_ns() - 21_000_000_000)
        w.on_event("state", ("baseline", "Keep still"))
        w.on_event("pairs", (500, 1))
        w.refresh()
        self.assertIn("right", w.explain.text())
        self.assertNotIn("500", w.baseline.text())
        w.on_event("state", ("recording", ""))
        self.app.processEvents()
        with patch.object(w.worker, "send") as send:
            for i in range(10):
                self.assertEqual(w.start_block.text(), "Start Task" if i % 2 else "Start Rest")
                QTest.keyClick(w, C.Qt.Key_Space, C.Qt.ControlModifier)
                self.assertFalse(w.start_block.isEnabled())
                label, stamp, name = send.call_args.args[1]
                w.on_event("marker", (label, i, name))
            self.assertEqual([call.args[1][0] for call in send.call_args_list], ["rest", "task"] * 5)
            w.navigate(False)
            self.assertEqual(w.tabs.currentIndex(), 0)
        w.active = False

    def test_named_task_history_and_replay(self):
        from fsr.acquisition import Acquisition
        from fsr.recordings import marker_events
        from fsr.player import Timeline

        w = self.window()
        w.show()
        w.active = True
        w.choose_state("recording")
        a = Acquisition(self.root)
        session = Session(self.root, {}, time.perf_counter_ns(), "Reading")
        self.addCleanup(session.file.close)
        session.base = object()
        a.session = session
        a.event.connect(w.on_event)
        with patch.object(w.worker, "send", side_effect=a.update_metadata):
            self.assertTrue(w.task_name.isHidden())
            w.start_block.click()
            self.assertTrue(w.task_name.isVisible())
            w.task_name.setEditText("Čtení")
            editor = w.task_name.lineEdit()
            QTest.keyClicks(editor, " knihy")
            self.assertEqual(w.next_block, "task")
            w.start_block.click()
            self.assertIn("Task 1 · Čtení knihy", w.block[0])
            self.assertTrue(w.task_name.isHidden())
            w.start_block.click()
            self.assertEqual(w.task_name.currentText(), "")
            self.assertEqual(w.task_name.itemText(0), "Čtení knihy")
            w.start_block.click()
        meta = metadata(session.folder)
        self.assertEqual(meta["markers"][1]["task_name"], "Čtení knihy")
        self.assertNotIn("task_name", meta["markers"][3])
        timeline = Timeline(60, list(marker_events(meta)), [])
        self.assertIn("Task 1 · Čtení knihy", timeline.display)
        self.assertIn("Task 2", timeline.display)
        self.assertEqual(self.window().task_name.itemText(0), "Čtení knihy")
        w.active = False

    def test_library_selection_links_and_layout(self):
        self.settings.setValue("recordingsFolder", str(self.root))
        old = self.root / "old"
        old.mkdir()
        (old / "session.json").write_text('{"format_version":1}')
        session = Session(self.root, {}, 0, "<subject>", "<b>literal</b>")
        session.append(TimedFrame(Frame(acc_x=2), 1, 1, 0))
        session.meta["markers"] = [{"elapsed_seconds": 1.25, "label": "task", "segment": 1}]
        session.finish(2_000_000_000)
        w = self.window()
        w.navigate(False)
        lib = w.library
        self.assertEqual(lib.selected(), session.folder)
        self.assertIn("<b>literal</b>", lib.info.toPlainText())
        self.assertEqual(lib.table.topLevelItem(1).childCount(), 1)
        with patch.object(lib, "play_folder") as play:
            lib.info.anchorClicked.emit(C.QUrl("marker:1.25"))
            play.assert_called_once_with(session.folder, 1.25)
        lib.order.setCurrentIndex(1)
        w.graphs.motion.setChecked(True)
        self.shutdown(w)
        other = self.window()
        self.assertEqual(other.library.order.currentIndex(), 1)
        self.assertTrue(other.graphs.motion.isChecked())

    def test_timeline_blocks_and_slider(self):
        import numpy as np

        w = self.window()
        player = Player(
            w.library,
            {"elapsed_seconds": 100, "name": "Numbers"},
            np.zeros((2, len(PLOTS) + 1)),
            [(0, "Calibration"), (25, "Rest"), (50, "Task")],
            [(0, 20, "Calibration"), (70, 80, "Gap")],
        )
        self.addCleanup(player.close)
        player.show()
        self.app.processEvents()
        for stamp, expected in [
            (5, "Calibration"),
            (21, "Signal"),
            (30, "Rest"),
            (55, "Task"),
            (71, "Gap"),
            (85, "Task"),
        ]:
            player.seek(stamp)
            self.assertEqual(player.block.text(), expected)
        QTest.mouseClick(
            player.timeline, C.Qt.LeftButton, pos=C.QPoint(int(player.timeline.width() * 0.6), 5)
        )
        self.assertEqual(player.position, 50)
        QTest.keyClick(player.slider, C.Qt.Key_Right)
        self.assertEqual(player.position, 51)
        QTest.keyClick(player.slider, C.Qt.Key_Space)
        self.assertTrue(player.timer.isActive())

    def test_preferences_and_inline_validation(self):
        from fsr.dialogs import SettingsDialog

        self.settings.setValue("recordingsFolder", str(self.root))
        w = self.window()
        dialog = SettingsDialog(w, self.root)
        dialog.path.setText(str(self.root / "missing"))
        dialog.accept()
        self.assertTrue(dialog.error.text())
        self.assertEqual(w.root, self.root)
        new = self.root.parent / "other"
        new.mkdir()

        def accept():
            d = self.app.activeModalWidget()
            d.path.setText(str(new))
            d.auto.setChecked(True)
            d.accept()

        C.QTimer.singleShot(0, accept)
        w.show_settings()
        self.assertTrue(self.settings.value("autoDetails", False, type=bool))
        w.library.switch()
        self.assertEqual(w.library.root, self.root)
        self.assertEqual(w.root, new)

    def test_failed_marker_is_retried_without_retiming(self):
        from fsr.acquisition import Acquisition

        w = self.window()
        a = Acquisition(self.root)
        session = Session(self.root, {}, 0, "Markers")
        self.addCleanup(session.file.close)
        session.base = object()
        a.session = session
        a.event.connect(w.on_event)
        w.active = True
        w.choose_state("recording")
        with patch("fsr.session.save_metadata", side_effect=OSError("disk")):
            a.update_metadata("mark", ("task", 1_250_000_000, ""))
        self.assertIn("Not saved", w.warning.text())
        self.assertEqual(len(w.graphs.lines), 1)
        self.assertFalse(metadata(session.folder)["markers"])
        with patch.object(w.worker, "send", side_effect=lambda name: a.update_metadata(name, None)):
            w.retry.click()
        self.assertTrue(w.retry.isHidden())
        self.assertEqual(len(w.graphs.lines), 1)
        self.assertEqual(
            metadata(session.folder)["markers"], [dict(label="task", elapsed_seconds=1.25, segment=1)]
        )
        with patch("fsr.session.save_metadata", side_effect=OSError("disk")):
            a.update_metadata("details", ("Count", "Note"))
        self.assertIn("Details", w.warning.text())
        a.update_metadata("retry_metadata", None)
        self.assertEqual(metadata(session.folder)["description"], "Note")
        a.update_metadata("mark", ("task", 2_000_000_000, ""))
        session.finish(3_000_000_000)
        self.assertEqual(len(metadata(session.folder)["markers"]), 2)
        w.active = False

    def test_summary_availability_gaps_and_retry(self):
        from fsr.recordings import outcome

        w = self.window()
        session = Session(self.root, {}, 0)
        self.assertEqual(outcome(session.meta), "Empty recording")
        for i in range(155):
            stamp = i * 32_000_000
            row = session.append(TimedFrame(Frame(acc_x=i % 5), stamp, i + 1, 0))
            w.worker.pending.append((stamp, i + 1, row))
        session.finish(5_000_000_000)
        w.on_event("saved", (session.folder, session.meta))
        self.assertIn("Calibration only", w.result.text())
        self.assertTrue(w.graphs.plots[0].isHidden())
        self.assertEqual(w.graphs.axis.viewRange()[0], [0, 5])
        w.next.click()
        self.assertIs(w.graphs.axis, w.graphs.plots[0])
        session = Session(self.root, {}, 0)
        session.append(TimedFrame(Frame(acc_x=1), 0, 1, 0))
        session.meta["segments"][0]["baseline_end_seconds"] = 0
        session.segment(2_000_000_000)
        session.append(TimedFrame(Frame(acc_x=2), 2_000_000_000, 1, 0))
        with patch("fsr.session.save_metadata", side_effect=OSError("disk")), self.assertRaises(OSError):
            session.finish(3_000_000_000)
        session.finish(5_000_000_000)
        meta = metadata(session.folder)
        self.assertEqual(meta["elapsed_seconds"], 3)
        self.assertEqual(meta["gaps"], [0])
        self.assertIn("1/2 segments", outcome(meta))
        self.assertIn("1 gap", outcome(meta))
        self.assertIn((0, 2, "Gap"), playback_data(session.folder, meta)[2])

    def test_archive_has_independent_location_and_external_group(self):
        self.settings.setValue("recordingsFolder", str(self.root))
        w = self.window()
        library = w.library
        archive = self.root.parent / "archive"
        archive.mkdir()
        session = Session(self.root, {}, 0, "External")
        session.finish(1)
        with patch.object(W.QFileDialog, "getExistingDirectory", return_value=str(archive)):
            library.archive()
        self.assertEqual(w.root, self.root)
        self.assertEqual(library.root, archive)
        with patch.object(W.QFileDialog, "getExistingDirectory", return_value=str(session.folder)):
            library.browse()
        self.assertIn("Opened separately", library.table.currentItem().parent().text(0))
        library.remove.click()
        self.assertNotIn(session.folder, library.entries)
        self.assertTrue((session.folder / "session.json").exists())
        library.switch()
        self.assertIn(session.folder, library.entries)

    def test_scan_and_context_help(self):
        w = self.window()
        w.operation = "scan"
        w.on_event("state", ("working", "Searching nearby"))
        self.assertNotIn("Library", w.explain.text())
        self.assertNotIn("Find headbands", w.explain.text())
        w.on_event("devices", [("Mendi", "1234"), ("Mendi", "5678")])
        w.on_event("state", ("select", "Select one"))
        w.choice_layout.itemAt(1).widget().click()
        self.assertEqual(w.device.currentData(), "5678")
        w.on_event("state", ("lost", "Disconnected"))
        w.help()
        self.assertFalse(w.help_window.isModal())
        self.assertEqual(w.help_window.topics.currentText(), "Troubleshooting")
        w.help_window.close()

    def test_player_overview_matches_graph_and_windows_slider(self):
        import numpy as np

        w = self.window()
        player = Player(
            w.library,
            {"elapsed_seconds": 100, "name": "Timeline"},
            np.zeros((2, len(PLOTS) + 1)),
            [(0, "Calibration"), (25, "Rest"), (50, "Task")],
            [(0, 20, "Calibration")],
        )
        self.addCleanup(player.close)
        player.show()
        for width in (600, 820, 1200):
            player.resize(width, 500)
            for _ in range(4):
                self.app.processEvents()
            graph = player.graphs.axis
            for stamp in (0, 25, 50, 75, 100):
                player.seek(stamp)
                rect = graph.getViewBox().mapViewToScene(C.QPointF(stamp, 0))
                x = graph.viewport().mapTo(player, C.QPoint(0, 0)).x() + rect.x()
                bar = player.timeline
                tx = (
                    bar.mapTo(player, C.QPoint(0, 0)).x()
                    + bar.pad
                    + stamp / 100 * (bar.width() - 2 * bar.pad)
                )
                options = W.QStyleOptionSlider()
                player.slider.initStyleOption(options)
                handle = player.slider.style().subControlRect(
                    W.QStyle.CC_Slider, options, W.QStyle.SC_SliderHandle, player.slider
                )
                sx = player.slider.mapTo(player, handle.center()).x()
                self.assertAlmostEqual(x, tx, delta=2)
                self.assertAlmostEqual(x, sx, delta=3)
        player.view.setCurrentIndex(1)
        player.seek(50)
        self.assertEqual(player.timeline.window_range, (20, 80))

    def test_three_recordings_keep_notes_separate(self):
        w = self.window()
        folders = []
        for i in range(3):
            s = Session(self.root, {}, 0, "Reading", f"Participant {i}")
            s.finish(1)
            w.on_event("saved", (s.folder, s.meta))
            w.on_event("state", ("idle", "Released"))
            self.assertFalse(w.play.isEnabled() and not w.play.isHidden())
            self.assertEqual(w.title.text(), "Reading")
            self.assertIn("Empty", w.result.text())
            folders.append(s.folder)
            w.next.click()
            self.assertEqual(w.draft, dict(name="", description=""))
        self.assertEqual(len(set(folders)), 3)
        self.assertEqual(
            [metadata(f)["description"] for f in folders], [f"Participant {i}" for i in range(3)]
        )
