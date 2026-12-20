import sys
from collections import Counter
from fsr.ui import theme, icon, disclosure
import time
from collections import deque
from pathlib import Path

import numpy as np
from PySide6 import QtCore as C, QtGui as G, QtWidgets as W
from fsr.acquisition import Acquisition
from fsr.session import PLOTS

from fsr.dialogs import (
    DetailsDialog,
    SettingsDialog,
    check_folder,
    default_root,
    duration,
    open_folder,
    show_help,
)
from fsr.library import Library
from fsr.plots import Graphs
from fsr.recordings import edit_details, metadata, outcome


class FolderPath(W.QLineEdit):
    """Show the short path until the user focuses it to read or copy it."""

    def paintEvent(self, event):
        if self.hasFocus() or self.hasSelectedText():
            return super().paintEvent(event)
        painter = G.QPainter(self)
        rect = self.contentsRect().adjusted(3, 0, -3, 0)
        painter.drawText(
            rect,
            C.Qt.AlignVCenter | C.Qt.AlignLeft,
            self.fontMetrics().elidedText(self.text(), C.Qt.ElideMiddle, rect.width()),
        )
        painter.end()


class Window(W.QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("fNIRS Session Recorder")
        available = self.screen().availableGeometry().size() - C.QSize(24, 50)
        self.resize(C.QSize(1240, 805).boundedTo(available))
        self.setMinimumSize(570, 360)
        self.state = "starting"
        self.last = self.folder = self.began = self.last_segment = None
        self.sequence = None
        self.closing = False
        self.points = deque(maxlen=4096)
        self.settings = C.QSettings("FSR", "fNIRS Session Recorder")
        self.root = Path(self.settings.value("recordingsFolder", str(default_root())))
        self.draft = {"name": "", "description": ""}
        self.active = False
        self.saving = False
        self.saved = None
        self.template = self.settings.value("templateFolder")
        self.operation = ""
        self.block = None
        self.counts = Counter()
        self.pending_notes = []
        self.rate_window = deque()
        self.scanned = False
        self.worker = Acquisition(self.root)
        self.worker.event.connect(self.on_event)
        self.worker.finished.connect(self.worker_finished)
        self.tabs = W.QTabWidget()
        self.setCentralWidget(self.tabs)
        body = W.QWidget()
        self.library = Library(self.root, self.settings)
        self.tabs.addTab(body, "&Record")
        self.tabs.addTab(self.library, "&Library")
        self.tabs.currentChanged.connect(self.change_page)
        tools = W.QWidget()
        nav = W.QHBoxLayout(tools)
        nav.setContentsMargins(0, 0, 12, 0)
        nav.addWidget(W.QPushButton("&Settings", clicked=self.show_settings))
        nav.addWidget(W.QPushButton("&Help", clicked=self.help))
        for i, glyph in enumerate(("\ue713", "\ue897")):
            button = nav.itemAt(i).widget()
            button.setFlat(True)
            button.setIcon(icon(self, glyph, "SP_DialogHelpButton" if i else "SP_FileDialogDetailedView"))
        from ja_pa_updater import UpdateConfig
        from ja_pa_updater.qt import create_button
        self.update_button = create_button(
            UpdateConfig("ja-pa/FSR", "JaPa.FSR"), self.prepare_update,
            self.resume_update, self
        )
        nav.addWidget(W.QLabel("FSR 2.2.1"))
        nav.addWidget(self.update_button)
        self.tabs.setCornerWidget(tools)
        G.QShortcut(G.QKeySequence("F1"), self, activated=self.help)
        page = W.QVBoxLayout(body)
        page.setSpacing(0)
        page.setContentsMargins(0, 0, 0, 0)
        layout = W.QHBoxLayout()
        page.addLayout(layout, 1)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        sidebar = W.QFrame(objectName="rail")
        sidebar.setFixedWidth(
            max(222, self.fontMetrics().horizontalAdvance("Calibrate and record      ") + 50)
        )
        layout.addWidget(sidebar)
        rail = W.QVBoxLayout(sidebar)
        rail.setContentsMargins(12, 10, 12, 12)
        scroll = W.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(W.QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(C.Qt.ScrollBarAlwaysOff)
        rail.addWidget(scroll, 1)
        inner = W.QWidget(objectName="inner")
        scroll.setWidget(inner)
        side = W.QVBoxLayout(inner)
        side.setContentsMargins(2, 1, 8, 2)
        side.setSpacing(4)
        self.rail_scroll = scroll
        self.rail_title = W.QLabel("HEADBAND", objectName="caption")
        side.addWidget(self.rail_title)
        self.device = W.QComboBox()
        self.device.setSizeAdjustPolicy(W.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.device.currentTextChanged.connect(self.device.setToolTip)
        self.device.setPlaceholderText("Select a headband")

        self.connection = W.QLabel("Disconnected")
        self.connection.setTextFormat(C.Qt.PlainText)
        self.connection.setWordWrap(True)
        self.power = W.QLabel("Battery   —")
        self.power.setWordWrap(True)
        side.addWidget(self.connection)
        side.addWidget(self.power)
        self.find = W.QPushButton("Find headbands")
        self.primary = W.QPushButton("Connect", objectName="primary")
        self.find.clicked.connect(lambda: self.command("scan"))
        self.primary.clicked.connect(self.primary_action)
        self.choices = W.QWidget()
        self.choice_layout = W.QVBoxLayout(self.choices)
        self.choice_layout.setContentsMargins(0, 0, 0, 0)
        side.addWidget(self.choices)
        side.addWidget(self.device)
        side.addWidget(self.primary)
        side.addWidget(self.find)
        self.trouble = W.QPushButton("Connection help", clicked=self.help)
        self.trouble.setFlat(True)
        side.addWidget(self.trouble)

        self.stage = W.QLabel("Setup", objectName="stage")
        self.stage.setWordWrap(True)
        self.hint = W.QLabel()
        self.hint.setTextFormat(C.Qt.PlainText)
        self.hint.setWordWrap(True)
        self.baseline = W.QLabel()
        self.baseline.setWordWrap(True)
        side.addWidget(self.stage)
        self.marker_timer = C.QTimer(self)
        self.marker_timer.setSingleShot(True)
        self.marker_timer.timeout.connect(self.show_writing)
        self.clock = W.QLabel("00:00", objectName="clock")
        self.clock.setFont(G.QFontDatabase.systemFont(G.QFontDatabase.FixedFont))
        self.elapsed = W.QLabel(objectName="caption")
        self.elapsed.setWordWrap(True)
        self.elapsed.setTextFormat(C.Qt.PlainText)
        self.signal = W.QLabel(objectName="caption")
        self.signal.setWordWrap(True)
        for widget in (self.clock, self.signal, self.elapsed, self.hint):
            side.addWidget(widget)
        self.again = W.QPushButton("Repeat setup…", clicked=self.repeat)
        self.next = W.QPushButton("New experiment", objectName="primary", clicked=self.new_experiment)
        self.play = W.QPushButton(
            "Play recording", clicked=lambda: self.library.play_folder(self.folder, summary=True)
        )
        self.gap = W.QPushButton(
            "Show first gap",
            clicked=lambda: self.library.play_folder(self.folder, self.saved["gaps"][0], summary=True),
        )
        for button in (self.next, self.play, self.gap):
            side.addWidget(button)
        self.next_block = "rest"
        self.start_block = W.QPushButton(objectName="primary", clicked=self.mark_block)
        self.start_block.setMinimumHeight(44)
        self.start_block.setToolTip("Start the next block (Ctrl+Space)")
        side.addWidget(self.start_block)
        self.block_shortcut = G.QShortcut(G.QKeySequence("Ctrl+Space"), self)
        self.block_shortcut.setAutoRepeat(False)
        self.block_shortcut.activated.connect(self.start_block.click)
        self.task_name = W.QComboBox()
        self.task_name.setEditable(True)
        self.task_name.setInsertPolicy(W.QComboBox.NoInsert)
        self.task_name.setSizeAdjustPolicy(W.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.task_name.setAccessibleName("Next task name (optional)")
        self.task_name.lineEdit().setPlaceholderText("Task name (optional)")
        self.task_name.lineEdit().setMaxLength(80)
        self.task_name.addItems(self.settings.value("taskNames", [], type=list))
        self.task_name.setCurrentIndex(-1)
        side.addWidget(self.task_name)
        side.addStretch()
        self.stop = W.QPushButton("Stop and save", objectName="save")
        self.stop.clicked.connect(lambda: self.command("finish"))

        self.open = W.QPushButton("Open session folder")
        self.open.clicked.connect(lambda: open_folder(self, self.folder))
        rail.addSpacing(10)
        rail.addWidget(self.stop)
        panel = W.QWidget()
        layout.addWidget(panel, 1)
        main = W.QVBoxLayout(panel)
        main.setContentsMargins(12, 10, 12, 10)
        main.setSpacing(10)
        head = W.QHBoxLayout()
        self.title = W.QLabel(objectName="title")
        self.title.setTextFormat(C.Qt.PlainText)
        self.title.setSizePolicy(W.QSizePolicy.Ignored, W.QSizePolicy.Preferred)
        head.addWidget(self.title, 1)
        self.details_button = W.QPushButton("Experiment details", clicked=self.experiment)
        head.addWidget(self.details_button)
        self.stats = W.QLabel()
        main.addLayout(head)
        self.path = FolderPath()
        self.path.setReadOnly(True)
        self.path.setAccessibleName("Recording location")
        self.path.setFrame(False)
        self.path.setStyleSheet("background:transparent")
        self.path.setMinimumWidth(30)
        location = W.QHBoxLayout()
        self.location = W.QWidget()
        self.location.setLayout(location)
        location.setContentsMargins(0, 0, 0, 0)
        self.destination = W.QLabel()
        location.addWidget(self.destination)
        location.addWidget(self.path, 1)
        self.change = W.QPushButton("Change…", clicked=self.show_settings)
        location.addWidget(self.change)
        self.open.setText("Open folder")
        self.open.setToolTip("Open in File Explorer")
        self.open.setFlat(True)
        self.open.setIcon(icon(self, "\ue8b7", "SP_DirOpenIcon"))
        self.age = W.QLabel("Last frame   —", objectName="muted")
        foot = W.QWidget(objectName="foot")
        page.addWidget(foot)
        status = W.QHBoxLayout(foot)
        status.setContentsMargins(14, 3, 14, 3)
        self.foot = foot
        self.summary = W.QLabel()
        self.summary.setSizePolicy(W.QSizePolicy.Ignored, W.QSizePolicy.Preferred)
        status.addWidget(self.age)
        status.addWidget(self.summary, 1)
        status.addWidget(self.stats)
        status.addWidget(self.open)
        self.warning = W.QLabel()
        self.warning.setTextFormat(C.Qt.PlainText)
        self.warning.setWordWrap(True)
        self.retry = W.QPushButton("Retry save", clicked=lambda: self.worker.send("retry_metadata"))
        warning = W.QHBoxLayout()
        warning.addWidget(self.warning, 1)
        warning.addWidget(self.retry)
        main.addLayout(warning)
        self.result = W.QLabel(objectName="caption")
        self.result.setWordWrap(True)
        self.result.setTextFormat(C.Qt.PlainText)
        main.addWidget(self.result)
        graphs = Graphs()
        self.curves = graphs.curves
        self.plots = graphs.plots
        self.graphs = graphs
        self.stack = W.QStackedWidget()
        main.addWidget(self.stack, 1)
        self.stack.addWidget(graphs)
        welcome = W.QWidget()
        instructions = W.QVBoxLayout(welcome)
        instructions.addStretch()
        self.prompt = W.QLabel(objectName="title")
        self.prompt.setWordWrap(True)
        self.prompt.setTextFormat(C.Qt.PlainText)
        self.explain = W.QLabel()
        self.explain.setWordWrap(True)
        self.explain.setTextFormat(C.Qt.PlainText)
        self.progress = W.QProgressBar()
        self.progress.setRange(0, 20)
        self.progress.setTextVisible(False)
        self.why = disclosure("Why wait?")
        self.diagnostic = W.QLabel()
        self.diagnostic.setWordWrap(True)
        self.why.toggled.connect(self.diagnostic.setVisible)
        self.setup = W.QWidget()
        fields = W.QVBoxLayout(self.setup)
        fields.setContentsMargins(0, 12, 0, 0)
        self.name_input = W.QLineEdit()
        self.name_input.setPlaceholderText("Automatic date and time")
        self.name_input.textEdited.connect(self.name_changed)
        fields.addWidget(W.QLabel("Experiment name (optional)", objectName="caption"))
        fields.addWidget(self.name_input)
        buttons = W.QHBoxLayout()
        self.description = W.QPushButton("Add description…", clicked=self.experiment)
        buttons.addWidget(self.description)
        buttons.addWidget(self.again)
        buttons.addStretch()
        fields.addLayout(buttons)
        fields.addSpacing(8)
        fields.addWidget(self.location)
        self.to_library = W.QPushButton(
            "Open Library", flat=True, clicked=lambda: self.tabs.setCurrentIndex(1)
        )
        fields.addWidget(self.to_library, 0, C.Qt.AlignLeft)
        for widget in (
            self.prompt,
            self.explain,
            self.progress,
            self.baseline,
            self.why,
            self.diagnostic,
            self.setup,
        ):
            instructions.addWidget(widget)
        instructions.addStretch()
        instructions_scroll = W.QScrollArea()
        instructions_scroll.setWidgetResizable(True)
        instructions_scroll.setFrameShape(W.QFrame.NoFrame)
        instructions_scroll.setWidget(welcome)
        self.stack.addWidget(instructions_scroll)
        self.setStyleSheet(theme(self))
        if self.settings.contains("geometry"):
            self.restoreGeometry(self.settings.value("geometry"))
            if not self.isMaximized():
                bounds = self.screen().availableGeometry().adjusted(4, 34, -4, -4)
                self.resize(self.size().boundedTo(bounds.size()))
                self.move(
                    max(bounds.left(), min(self.x(), bounds.right() - self.width())),
                    max(bounds.top(), min(self.y(), bounds.bottom() - self.height())),
                )
        self.graphs.motion.setChecked(self.settings.value("motion", False, type=bool))
        self.library.edited.connect(self.sync_saved)
        G.QShortcut(G.QKeySequence("Ctrl+O"), self, activated=lambda: self.navigate(True))
        G.QShortcut(G.QKeySequence("Ctrl+F"), self, activated=lambda: self.navigate(False))
        self.restore_device()
        self.choose_state("starting")
        self.timer = C.QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(34)
        self.worker.start()

    def navigate(self, browse):
        if self.library.busy:
            return
        self.tabs.setCurrentIndex(1)
        if browse:
            self.library.browse()
        else:
            self.library.search.setFocus()
            self.library.search.selectAll()

    def name_changed(self, text):
        self.draft["name"] = text.strip()
        self.title.setText(self.draft["name"] or "New experiment")
        self.title.setToolTip(self.title.text())
        self.setWindowTitle(f"{self.stage.text()} — {self.title.text()} — FSR")

    def help(self):
        section = self.state
        if self.tabs.currentIndex() or self.saved:
            section = "library"
        elif self.pending_notes:
            section = "retry"
        elif section == "idle" and self.scanned:
            section = "missing"
        elif section == "baseline" and self.progress.value() == 20:
            section = "waiting"
        show_help(self, section)

    def restore_device(self):
        self.device.clear()
        address = self.settings.value("address")
        if address:
            self.device.addItem(self.settings.value("deviceName", "Mendi"), address)
            self.device.setCurrentIndex(0)

    def sync_saved(self, folder, meta):
        if self.saved and self.folder == folder:
            self.saved = meta
            self.update_experiment()

    def repeat(self):
        try:
            source = metadata(Path(self.template))
        except (OSError, ValueError) as exc:
            W.QMessageBox.warning(self, "Previous setup unavailable", str(exc))
            return
        name = source["name"]

        def apply(name, description):
            self.draft.update(name=name, description=description)
            self.update_experiment()

        dialog = DetailsDialog(self, dict(name=name, description=""), apply, repeat=source)
        dialog.exec()
        dialog.deleteLater()

    def change_page(self, index):
        self.update_experiment()
        if index == 1:
            self.library.refresh()

    def update_experiment(self):
        title = (self.saved or self.draft)["name"] or "New experiment"
        if not self.name_input.hasFocus():
            self.name_input.setText(self.draft["name"])
        self.description.setText("Edit description…" if self.draft["description"] else "Add description…")
        self.title.setText(title)
        self.title.setToolTip(title)
        caption = "Library" if self.tabs.currentIndex() else f"{self.stage.text()} — {title}"
        self.setWindowTitle(f"{caption} — FSR")
        folder = self.folder or self.root
        self.destination.setText("Folder" if self.folder else "Save to")
        self.path.setText(str(folder))
        self.path.setToolTip(str(folder))
        self.path.setCursorPosition(len(str(folder)))
        self.path.setAccessibleDescription(str(folder))

    def show_settings(self):
        dialog = SettingsDialog(self, self.root)
        if dialog.exec():
            self.settings.setValue("autoDetails", dialog.auto.isChecked())
            if dialog.root != self.root:
                self.settings.setValue("previousFolder", str(self.root))
            self.root = dialog.root
            self.settings.setValue("recordingsFolder", str(self.root))
            self.settings.sync()
            self.library.set_root(self.root)
            self.library.refresh()
            self.update_experiment()
        dialog.deleteLater()

    def experiment(self):
        if self.saved:
            self.review(self.folder, self.saved)
            return

        def apply_details(name, description):
            self.draft.update(name=name, description=description)
            if self.active:
                self.worker.send("details", (name, description))
            self.update_experiment()

        dialog = DetailsDialog(self, self.draft, apply_details)
        dialog.exec()
        dialog.deleteLater()

    def review(self, folder, meta):
        def save(*args):
            self.sync_saved(folder, edit_details(folder, *args))

        dialog = DetailsDialog(self, meta, save, folder, saved=True)
        dialog.exec()
        dialog.deleteLater()

    def command(self, name, arg=None):
        self.operation = name
        self.saving = name == "finish" and self.active
        if name == "finish" and self.began is not None:
            self.stats.setText(duration((time.perf_counter_ns() - self.began) / 1e9))
            self.began = None
        self.choose_state("working")
        self.worker.send(name, arg)

    def new_experiment(self):
        if not self.saved:
            return
        self.saved = self.folder = self.began = self.last = self.last_segment = None
        self.draft = {"name": "", "description": ""}
        self.frames = 0
        self.points.clear()
        self.graphs.availability(True)
        self.graphs.reset()
        self.graphs.verticalScrollBar().setValue(0)
        self.why.setChecked(False)
        self.age.clear()
        self.stats.clear()
        self.rail_scroll.verticalScrollBar().setValue(0)
        self.restore_device()
        self.operation = ""
        self.block = None
        self.counts = Counter()
        self.pending_notes = []
        self.rate_window = deque()
        self.scanned = False
        self.choose_state("idle")
        self.hint.clear()

    def primary_action(self):
        if self.state == "connected":
            if not check_folder(self, self.root):
                self.show_settings()
                return
            self.command("baseline", (self.root, self.draft["name"], self.draft["description"]))
        elif self.state == "lost":
            self.command("reconnect")
        elif self.state in ("idle", "select") and self.device.currentData():
            self.connect_click = time.monotonic()
            self.command("connect", self.device.currentData())

    def choose_state(self, state):
        if state == "idle" and self.saved:
            state = "saved"
        self.state = state
        ready = state in ("idle", "select")
        busy = state in ("working", "starting")
        calibrating = state == "baseline"
        complete = state == "saved"
        connected = state in ("connected", "baseline", "recording")
        setup = ready or state == "connected"
        self.setup.setVisible(setup)
        self.details_button.setVisible(self.active or complete)
        self.details_button.setEnabled(not busy and state != "retry")
        self.details_button.setText("Edit details…")
        self.library.busy = self.active or busy
        self.library.details()
        self.tabs.setTabEnabled(1, not self.library.busy)
        buttons = ready and self.scanned and 2 <= self.device.count() <= 3
        self.choices.setVisible(buttons)
        self.device.setVisible(ready and not buttons and bool(self.device.count()))
        self.device.setEnabled(ready)
        self.device.setToolTip(self.device.currentText())
        self.primary.setText({"connected": "Calibrate and record", "lost": "Reconnect"}.get(state, "Connect"))
        self.primary.setVisible((ready and bool(self.device.count())) or state in ("lost", "connected"))
        self.primary.setEnabled(not busy)
        if state == "connected" and hasattr(self, "connect_click"):
            remaining = W.QApplication.doubleClickInterval() - int(
                (time.monotonic() - self.connect_click) * 1000
            )
            if remaining > 0:
                self.primary.setEnabled(False)
                C.QTimer.singleShot(
                    remaining,
                    self,
                    lambda: self.primary.setEnabled(True) if self.state == "connected" else None,
                )
        self.stop.setIcon(
            icon(self, "\ue71a", "SP_MediaStop") if state not in ("connected", "retry") else G.QIcon()
        )
        self.stop.setEnabled(state in ("baseline", "recording", "lost", "connected", "retry"))
        self.stop.setText({"connected": "Disconnect", "retry": "Retry save"}.get(state, "Stop and save"))
        self.open.setVisible(self.folder is not None)
        self.change.setVisible(not self.folder)
        self.stop.setVisible(self.active or state == "connected")
        self.again.setVisible(bool(self.template) and setup)
        self.next.setVisible(complete)
        self.gap.setVisible(complete and bool(self.saved.get("gaps")))
        self.play.setVisible(complete and bool(self.saved["frames"]))
        self.update_block_controls()
        self.find.setVisible(ready or (busy and self.operation == "scan"))
        self.find.setEnabled(ready)
        self.find.setText(
            "Find another…" if self.device.count() else "Search again" if self.scanned else "Find headbands"
        )
        self.trouble.setVisible(state == "lost" or (ready and self.scanned and not self.device.count()))
        self.stage.setText(
            {
                "idle": "Setup",
                "select": "Select device",
                "connected": "Ready",
                "baseline": "Calibrating",
                "recording": "Recording",
                "lost": "Interrupted",
                "working": "Working…",
                "saved": "Saved",
                "retry": "Save failed",
            }.get(state, "Starting…")
        )
        self.rail_title.setVisible(not complete and not busy and not self.active)
        self.foot.setVisible(bool(self.folder))
        if state != "recording":
            self.rail_scroll.verticalScrollBar().setValue(0)
        self.elapsed.setVisible(state == "recording")
        self.clock.setVisible(self.active or complete)
        self.signal.setVisible(state == "lost")
        self.signal.setText("Reception interrupted" if state == "lost" else "")
        self.hint.setVisible(not ready and not busy and not calibrating and state != "recording")
        self.stage.setVisible(not ready and not busy)
        self.result.setVisible(complete or state in ("lost", "retry") or (busy and self.active))
        self.result.setText(
            "Paused · showing last received data"
            if state == "lost"
            else "Recording not finalized. Restore write access and retry."
            if state == "retry"
            else ""
        )
        self.retry.setVisible(bool(self.pending_notes) and self.active and not busy and state != "retry")
        self.warning.setVisible(not self.retry.isHidden())
        self.summary.setText("Saved to " + self.folder.name if complete else "")
        self.open.setText("Open folder" if complete else "Recording folder")
        self.summary.setToolTip(str(self.folder or ""))
        self.open.setToolTip(str(self.folder or ""))
        if complete:
            self.saved_result()
        if busy:
            task = {
                "scan": "Searching…",
                "connect": "Connecting…",
                "reconnect": "Reconnecting…",
                "baseline": "Preparing…",
                "finish": "Saving…",
            }.get(self.operation, "Starting…")
            self.stage.setText(task)
            self.stage.setVisible(self.operation != "scan")
            self.find.setText(task)
        if busy and self.active:
            self.result.setText(task + " " + self.title.text())
        if state == "recording":
            self.elapsed.setText("Ready to mark blocks")
            self.ensure_markers()
        self.connection.setVisible(not complete and not busy and state != "retry")
        self.connection.setText(
            "Connected"
            if connected
            else "Last used"
            if ready and self.device.count() and not self.scanned
            else "Disconnected"
        )
        self.power.setVisible(connected)
        if connected and self.device.currentText():
            self.connection.setText("Connected · …" + str(self.device.currentData())[-4:])
            self.connection.setToolTip(self.device.currentText())
        self.stats.setVisible(self.active)
        self.age.setVisible(self.active and not self.saving)
        self.baseline.setVisible(calibrating)
        self.progress.setVisible(calibrating)
        self.why.setVisible(calibrating)
        self.diagnostic.setVisible(calibrating and self.why.isChecked())
        self.stack.setCurrentIndex(
            0 if (complete and self.saved["frames"]) or self.active and not calibrating else 1
        )
        self.prompt.setText(
            {
                "connected": "Ready to calibrate",
                "select": "Choose your headband",
                "working": "Please wait…",
                "baseline": "Calibrating",
            }.get(state, "Turn on your Mendi and put it on")
        )
        self.explain.setText(
            "Keep still. These graphs will appear after calibration."
            if calibrating
            else "Check the folder and start when ready. Stay still for 20 seconds."
            if state == "connected"
            else "Connect your headband to record, or open Library to review a recording."
            if self.device.count()
            else "Choose Find headbands to get started. You can also use Library without a headband."
        )
        if ready and self.scanned and not self.device.count():
            self.prompt.setText("No headband found")
            self.explain.setText(
                "Check Bluetooth, turn on your Mendi and close other Mendi apps. Choose Search again."
            )
        if busy:
            self.prompt.setText(
                {
                    "scan": "Looking for nearby Mendi headbands",
                    "connect": "Checking " + self.device.currentText(),
                    "baseline": "Preparing recording",
                }.get(self.operation, task)
            )
            self.explain.setText(
                "Keep your headband switched on." if self.operation in ("connect", "scan") else ""
            )
        elif complete and not self.saved["frames"]:
            self.prompt.setText("No frames received")
            self.explain.setText("Check the headband connection before recording again.")
        elif state == "select":
            self.prompt.setText("Prepare your experiment")
            self.explain.setText("Check the device identifier before connecting.")
        elif ready and self.device.count():
            self.prompt.setText("Connect your Mendi")
            self.explain.setText("Check the last used device or find another headband.")
        for button in (self.primary, self.find):
            highlight = not button.isHidden() and (button is self.primary or self.primary.isHidden())
            button.setStyleSheet(
                "QPushButton:enabled {background:palette(highlight);color:palette(highlighted-text);font-weight:bold;border-radius:4px} QPushButton:enabled:focus {border:2px solid palette(text)} QPushButton:enabled:pressed {background:palette(text);color:palette(base)}"
                if highlight
                else ""
            )
        self.update_experiment()

    def show_writing(self):
        if self.block and self.state == "recording":
            self.hint.setText(f"{duration(self.block[1])} · Saving…")

    def update_block_controls(self):
        recording = self.state == "recording"
        self.start_block.setVisible(recording)
        self.start_block.setEnabled(recording)
        self.block_shortcut.setEnabled(recording)
        self.start_block.setText(f"Start {self.next_block.capitalize()}")
        self.task_name.setVisible(recording and self.next_block == "task")
        self.task_name.setEnabled(recording)

    def mark_block(self):
        if self.tabs.currentIndex() != 0:
            return
        stamp = time.perf_counter_ns()
        name = self.task_name.currentText().strip() if self.next_block == "task" else ""
        self.start_block.setEnabled(False)
        self.task_name.setEnabled(False)
        self.worker.send("mark", (self.next_block, stamp, name))

    def remember_task(self, name):
        index = self.task_name.findText(name)
        if index >= 0:
            self.task_name.removeItem(index)
        self.task_name.insertItem(0, name)
        while self.task_name.count() > 20:
            self.task_name.removeItem(self.task_name.count() - 1)
        self.settings.setValue("taskNames", [
            self.task_name.itemText(i) for i in range(self.task_name.count())
        ])

    def ensure_markers(self):
        def reveal():
            if self.state == "recording":
                self.rail_scroll.ensureWidgetVisible(self.task_name if self.next_block == "task" else self.start_block, 0, 4)

        C.QTimer.singleShot(0, self, reveal)

    def saved_result(self):
        meta = self.saved
        seconds = meta["elapsed_seconds"]
        self.clock.setText(duration(seconds))
        self.hint.setText(f"{meta['frames']:,} frames · {len(meta['markers'])} markers")
        self.stats.clear()
        text = outcome(meta)
        if not meta["frames"]:
            self.result.setText("Empty recording · no samples saved")
            return
        if not any(seg.get("baseline_end_seconds") is not None for seg in meta["segments"]):
            text += " · No HbO or HbR estimates. Check sensor contact and repeat."
        optical = any(
            seg.get("optical_frames", seg.get("baseline_end_seconds") is not None) for seg in meta["segments"]
        )
        self.graphs.availability(optical)
        if self.points:
            end = max(self.points[-1][0], min(seconds, self.points[-1][0] + 0.4))
            start = max(0, end - 60)
            self.graphs.set_range(start, max(0.1, end))
            text += f"   ·   View {duration(start)}–{duration(end)}"
        self.result.setText(text)

    def update_choices(self):
        while self.choice_layout.count():
            option = self.choice_layout.takeAt(0).widget()
            option.hide()
            option.deleteLater()
        if 2 <= self.device.count() <= 3:
            for i in range(self.device.count()):
                item = self.device.itemText(i)
                option = W.QRadioButton(item.split(" · ")[0] + " · …" + str(self.device.itemData(i))[-4:])
                option.setToolTip(item)
                option.setChecked(i == 0)
                option.clicked.connect(lambda _, index=i: self.device.setCurrentIndex(index))
                self.choice_layout.addWidget(option)

    @C.Slot(str, object)
    def on_event(self, kind, data):
        if kind == "state":
            if self.saved and data[0] == "idle":
                return
            self.choose_state(data[0])
            if self.state == "connected" and self.device.currentData():
                self.settings.setValue("address", self.device.currentData())
                self.settings.setValue("deviceName", self.device.currentText())
            self.hint.setText(data[1])
            if (
                self.state == "idle"
                and data[1] not in ("Power on your headband to begin.", "Headband released.")
                and not data[1].startswith("No headband found")
            ):
                self.explain.setText(data[1])
            if self.state == "recording":
                self.hint.clear()
            if data[0] != "baseline":
                self.baseline.clear()
        elif kind == "devices":
            self.scanned = True
            self.device.clear()
            for name, address in data:
                self.device.addItem(f"{name} · {address}", address)
            if data:
                self.device.setCurrentIndex(0)
            self.update_choices()
        elif kind == "battery":
            self.power.setText(
                f"Battery  {data['percentage']}%" + (" · Charging" if data["charging"] else "")
            )
        elif kind == "baseline":
            self.next_block = "rest"
            self.task_name.setCurrentIndex(-1)
            self.marker_timer.stop()
            self.block = None
            self.segment_start = data
            self.pairs = (0, 0)
        elif kind == "pairs":
            self.pairs = data
        elif kind == "marker":
            label, stamp, name = data
            self.next_block = "task" if label == "rest" else "rest"
            if name:
                self.remember_task(name)
            self.task_name.setCurrentIndex(-1)
            self.task_name.clearEditText()
            self.update_block_controls()
            self.counts[label] += 1
            caption = f"{label.capitalize()} {self.counts[label]}"
            self.block = (f"{caption} · {name}" if name else caption, stamp)
            self.hint.show()
            self.hint.setText(f"Started at {duration(stamp)}")
            self.ensure_markers()
            self.graphs.marker(stamp, label.capitalize())
            self.marker_timer.start(250)
        elif kind == "rejected_marker":
            self.update_block_controls()
            self.hint.show()
            self.hint.setText("Block not started. Wait for calibration.")
        elif kind == "pending_metadata":
            command, error = data
            self.marker_timer.stop()
            if command == "interruption":
                self.pending_notes.append("Interruption")
            if self.block:
                self.hint.setText(f"Started at {duration(self.block[1])}")
            if command == "mark":
                self.pending_notes.append(f"{self.block[0]} · {duration(self.block[1])}")
            elif command == "details" and "Details" not in self.pending_notes:
                self.pending_notes.append("Details")
            self.warning.setText(
                f"Not saved ({len(self.pending_notes)}) · "
                + ", ".join(self.pending_notes[-2:])
                + " · "
                + error[:55]
            )
            self.warning.setToolTip(", ".join(self.pending_notes) + "\n" + error)
            self.warning.show()
            self.retry.show()
        elif kind == "metadata_saved":
            self.marker_timer.stop()
            if self.block and self.state == "recording":
                self.hint.setText(f"Started at {duration(self.block[1])}")
            self.pending_notes.clear()
            self.warning.hide()
            self.retry.hide()
        elif kind == "save_error":
            self.closing = False
            self.setEnabled(True)
            self.choose_state("retry")
            self.stop.setText("Retry save")
            self.result.setText(f"Not finalized · {self.folder}\n{data}")
            self.hint.setText("Restore write access to the recording folder.")
            W.QMessageBox.warning(
                self,
                "Save failed",
                f"{self.folder}\n{data}\nRecording not finalized. Restore write access and retry.",
            )
        elif kind == "new":
            self.folder, self.began, self.draft["name"], self.draft["started_utc"] = data
            self.clock.setText("00:00")
            self.saving = False
            self.active = True
            self.age.setText("Waiting for data")
            self.update_experiment()
            self.points.clear()
            self.last = None
            self.frames = 0
            self.last_segment = None
            self.graphs.reset()
        elif kind == "saved":
            self.refresh()
            self.folder, meta = data
            self.active = self.library.busy = False
            self.warning.clear()
            self.saved = meta
            self.saving = False
            self.template = str(self.folder)
            self.settings.setValue("templateFolder", self.template)
            self.began = None
            self.age.clear()

            self.graphs.verticalScrollBar().setValue(0)
            self.choose_state("saved")
            self.pending_notes.clear()
            if not self.closing and self.settings.value("autoDetails", False, type=bool):
                C.QTimer.singleShot(
                    0,
                    self,
                    lambda: self.review(data[0], meta) if self.saved is meta and not self.closing else None,
                )

    def refresh(self):
        now = time.perf_counter_ns()
        changed = False
        while self.worker.pending:
            stamp, n, row = self.worker.pending.popleft()
            if self.last_segment is not None and (
                row["segment"] != self.last_segment
                or stamp - self.last > 400_000_000
                or (self.sequence is not None and row.get("sequence_number") != self.sequence + 1)
            ):
                self.points.append([row["elapsed_seconds"], *([float("nan")] * len(PLOTS))])
            if self.last_segment != row["segment"] or (self.last and stamp - self.last > 400_000_000):
                self.rate_window.clear()
            self.rate_window.append(stamp)
            while self.rate_window[0] < stamp - 5_000_000_000:
                self.rate_window.popleft()
            self.sequence = row.get("sequence_number")
            self.last_segment = row["segment"]
            self.last = stamp
            self.frames = n
            self.points.append([row["elapsed_seconds"], *(row.get(k, float("nan")) for k in PLOTS)])
            changed = True
        if changed:
            end = self.points[-1][0]
            while len(self.points) > 1 and self.points[1][0] < end - 60:
                self.points.popleft()
            data = np.array(self.points)
            for i, curve in enumerate(self.curves):
                values = data[:, i + 1]
                if np.isfinite(values).any():
                    curve.setData(data[:, 0], values)
                else:
                    curve.clear()
            self.graphs.set_range(max(0, end - 60), max(60, end))
        if self.active and self.last is not None and not self.saving:
            delay = max(0, (now - self.last) / 1e9)
            missing = delay > 1 or self.state == "lost"
            self.age.setText(f"No data · {delay:.1f} s" if missing else f"Receiving data · {delay:.1f} s ago")
            self.signal.setVisible(missing)
            if missing and self.state == "recording":
                self.hint.hide()
            elif self.block and self.state == "recording":
                self.hint.show()
            if missing:
                self.signal.setText("Last data at " + duration(self.points[-1][0]))
        if self.began is not None:
            t = (now - self.began) / 1e9
            self.clock.setText(duration(t))
            if self.block:
                label, stamp = self.block
                self.elapsed.setText(f"{label} · {duration(t - stamp)} elapsed")
            rate = ""
            if (
                self.rate_window
                and self.rate_window[-1] - self.rate_window[0] >= 1e9
                and now - self.rate_window[-1] < 1e9
            ):
                span = (self.rate_window[-1] - self.rate_window[0]) / 1e9
                rate = f"{(len(self.rate_window) - 1) / span:.1f} Hz · "
            self.stats.setText(f"{rate}{self.frames:,} frames" if self.width() >= 800 else "")
        if self.state == "baseline":
            elapsed = max(0, int((now - self.segment_start) / 1e9))
            self.progress.setValue(min(20, elapsed))
            waiting = [side for side, n in zip(("Left", "Right"), self.pairs) if n < 6]
            self.prompt.setText(
                f"Calibrating · {20 - elapsed} s left" if elapsed < 20 else "Waiting for samples"
            )
            self.baseline.setText(
                "\n".join(
                    f"{side}: " + ("Waiting for samples" if side in waiting else "Enough samples")
                    for side in ("Left", "Right")
                )
            )
            if elapsed >= 20 and waiting:
                side = "both sides" if len(waiting) == 2 else f"the {waiting[0].lower()} side"
                self.explain.setText(f"Check sensor contact on {side}. Keep still.")
            self.diagnostic.setText(
                f"At least 20 seconds and six valid pairs per side are needed for a baseline. Left {self.pairs[0]} · Right {self.pairs[1]}"
            )

    def confirm_close(self):
        box = W.QMessageBox(self)
        box.setWindowTitle("Finish recording")
        box.setText("Stop recording and close FSR?")
        box.setTextFormat(C.Qt.PlainText)
        box.setInformativeText(self.title.text() + " · " + self.clock.text() + " elapsed")
        keep = box.addButton("Keep recording", W.QMessageBox.RejectRole)
        stop = box.addButton("Stop, save and close", W.QMessageBox.AcceptRole)
        box.setDefaultButton(keep)
        box.setEscapeButton(keep)
        box.exec()
        box.deleteLater()
        return box.clickedButton() is stop

    def worker_finished(self):
        if self.closing:
            self.close()

    def closeEvent(self, event):
        if self.worker.isRunning():
            event.ignore()
            if not self.closing:
                if self.active and self.began is not None and not self.confirm_close():
                    return
                self.closing = True
                self.setEnabled(False)
                self.worker.send("quit")
        else:
            self.save_settings()
            event.accept()

    def save_settings(self):
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.setValue("motion", self.graphs.motion.isChecked())
        self.library.save_layout()
        self.settings.sync()

    def prepare_update(self):
        if (self.active or self.saving or self.closing or self.library.busy
                or self.state not in ("idle", "select")):
            return False
        self.save_settings()
        if self.settings.status() != type(self.settings).Status.NoError:
            return False
        self.setEnabled(False)
        self.worker.send("quit")
        if not self.worker.wait(3000):
            self.worker.finished.connect(self.resume_update)
            return False
        return True

    def resume_update(self):
        if not self.worker.isRunning():
            self.worker = Acquisition(self.root)
            self.worker.event.connect(self.on_event)
            self.worker.finished.connect(self.worker_finished)
            self.worker.start()
        self.setEnabled(True)



def main():
    app = W.QApplication(sys.argv)
    app.setApplicationName("fNIRS Session Recorder")
    app.setWindowIcon(G.QIcon(str(Path(__file__).parent / "assets" / "fsr.ico")))
    window = Window()
    window.show()
    sys.exit(app.exec())
