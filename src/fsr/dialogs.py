"""Local settings, experiment details and offline help."""

from pathlib import Path
from tempfile import NamedTemporaryFile

from PySide6 import QtCore as C, QtGui as G, QtWidgets as W

from fsr.ui import disclosure
from fsr.session import experiment_name


def duration(seconds):
    minutes, seconds = divmod(int(max(0, seconds)), 60)
    return f"{minutes:02}:{seconds:02}"


def default_root():
    documents = C.QStandardPaths.writableLocation(C.QStandardPaths.DocumentsLocation)
    return Path(documents) / "fNIRS Session Recorder" / "Recordings"


def open_folder(parent, path):
    if not path.is_dir() or not G.QDesktopServices.openUrl(C.QUrl.fromLocalFile(str(path))):
        W.QMessageBox.warning(parent, "Cannot open folder", f"Check the drive and permissions.\n{path}")


def check_folder(parent, path, error=None):
    try:
        if path == default_root():
            path.mkdir(parents=True, exist_ok=True)
        if not path.is_absolute() or not path.is_dir():
            raise OSError("Folder unavailable. Reconnect the drive or choose another folder.")
        with NamedTemporaryFile(dir=path) as test:
            test.write(b"FSR")
            test.flush()
        return True
    except OSError as exc:
        if error is not None:
            error.setText(f"Cannot write here. {exc}")
            return False
        W.QMessageBox.warning(
            parent, "Cannot write to folder", f"{path}\n\n{exc}\nChoose another folder in Settings."
        )
        return False


class SettingsDialog(W.QDialog):
    def __init__(self, parent, root):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        G.QShortcut(G.QKeySequence("F1"), self, activated=lambda: show_help(self, "library"))
        self.resize(550, 170)
        layout = W.QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.addWidget(W.QLabel("Save new recordings to", objectName="caption"))
        location = W.QHBoxLayout()
        layout.addLayout(location)
        self.path = W.QLineEdit(str(root))
        self.path.setReadOnly(True)
        self.path.setFrame(False)
        self.path.setStyleSheet("background:transparent")
        location.addWidget(self.path, 1)
        location.addWidget(W.QPushButton("Change…", clicked=self.browse))
        self.error = W.QLabel()
        self.error.setTextFormat(C.Qt.PlainText)
        self.error.setWordWrap(True)
        layout.addWidget(self.error)
        layout.addWidget(W.QLabel("Existing recordings stay in their original folders."))
        row = W.QHBoxLayout()
        layout.addLayout(row)
        row.addWidget(W.QPushButton("Open folder", flat=True, clicked=self.open))
        row.addStretch()
        row.addWidget(
            W.QPushButton(
                "Restore default", flat=True, clicked=lambda: self.path.setText(str(default_root()))
            )
        )
        layout.addSpacing(10)
        layout.addWidget(W.QLabel("After recording", objectName="caption"))
        self.auto = W.QCheckBox("Open details after recording")
        original = parent.settings.value("autoDetails", False, type=bool)
        self.auto.setChecked(original)
        layout.addWidget(self.auto)
        layout.addSpacing(12)
        buttons = W.QDialogButtonBox(W.QDialogButtonBox.Save | W.QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        save = buttons.button(W.QDialogButtonBox.Save)
        save.setObjectName("primary")
        save.setDefault(True)

        def changed():
            self.error.clear()
            self.path.setToolTip(self.path.text())
            save.setEnabled(Path(self.path.text()) != root or original != self.auto.isChecked())

        self.path.textChanged.connect(changed)
        self.auto.toggled.connect(changed)
        changed()

    def browse(self):
        chosen = W.QFileDialog.getExistingDirectory(self, "Recordings folder", self.path.text())
        if chosen:
            self.path.setText(str(Path(chosen)))

    def open(self):
        path = Path(self.path.text())
        if path != default_root() or check_folder(self, path):
            open_folder(self, path)

    def accept(self):
        self.root = Path(self.path.text())
        if check_folder(self, self.root, self.error):
            super().accept()


class DetailsDialog(W.QDialog):
    def __init__(self, parent, meta, save, folder=None, saved=False, repeat=None):
        super().__init__(parent)
        G.QShortcut(
            G.QKeySequence("F1"), self, activated=lambda: show_help(self, "library" if saved else "record")
        )
        self.setWindowTitle("Repeat setup" if repeat else "Session saved" if saved else "Experiment details")
        self.save = save
        self.repeat = repeat
        self.resize(500, 310 if folder or repeat else 260)
        layout = W.QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        if saved:
            layout.addWidget(
                W.QLabel(
                    f"Saved · {duration(meta['elapsed_seconds'])} · {meta['frames']:,} frames",
                    objectName="stage",
                )
            )
        elif repeat:
            from datetime import datetime

            stamp = datetime.fromisoformat(repeat["started_utc"]).astimezone()
            note = W.QLabel(f"Use setup from {stamp:%Y-%m-%d %H:%M:%S} · {repeat['name']}")
            note.setTextFormat(C.Qt.PlainText)
            note.setWordWrap(True)
            layout.addWidget(note)
            if any(parent.draft.values()):
                current = W.QLabel(
                    "This will replace your draft: "
                    + parent.draft["name"]
                    + " · "
                    + parent.draft["description"][:100]
                )
                current.setTextFormat(C.Qt.PlainText)
                current.setWordWrap(True)
                layout.addWidget(current)
        elif getattr(parent, "active", False):
            layout.addWidget(W.QLabel("Recording continues. Return to Record to mark blocks."))
        layout.addWidget(W.QLabel("Experiment name"))
        self.name = W.QLineEdit(meta.get("name", ""))
        self.name.setPlaceholderText("Automatic date and time")
        layout.addWidget(self.name)
        layout.addWidget(W.QLabel("Description (optional)"))
        self.description = W.QPlainTextEdit()
        self.description.setPlainText(meta.get("description", ""))
        self.description.setPlaceholderText("Protocol, conditions, observations…")
        self.description.setMinimumHeight(4 * self.fontMetrics().height())
        if repeat and repeat.get("description"):
            self.include = W.QCheckBox("Include previous description")
            layout.addWidget(self.include)
            self.include.toggled.connect(self.toggle_description)
        layout.addWidget(self.description, 1)
        self.default = experiment_name({"started_utc": meta["started_utc"]}) if "started_utc" in meta else ""
        self.original = self.values()
        self.error = W.QLabel()
        self.error.setWordWrap(True)
        self.error.setTextFormat(C.Qt.PlainText)
        layout.addWidget(self.error)
        row = W.QHBoxLayout()
        layout.addLayout(row)
        row.addStretch()
        self.submit = W.QPushButton(objectName="primary", clicked=self.accept)
        self.submit.setMinimumWidth(self.fontMetrics().horizontalAdvance("Save changes") + 40)
        self.submit.setDefault(True)
        row.addWidget(self.submit)
        cancel = W.QPushButton("Cancel", clicked=self.reject)
        policy = cancel.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        cancel.setSizePolicy(policy)
        cancel.setAutoDefault(False)
        row.addWidget(cancel)

        def changed():
            done = bool(folder and self.values() == self.original)
            self.submit.setText(
                "Done" if done else "Use setup" if repeat else "Save changes" if folder else "Apply"
            )
            cancel.setVisible(not done)

        self.name.textChanged.connect(changed)
        self.description.textChanged.connect(changed)
        changed()
        self.name.setFocus()

    def toggle_description(self, include):
        if include:
            self.previous_text = self.description.toPlainText()
            self.description.setPlainText(getattr(self, "included_text", self.repeat["description"]))
        else:
            self.included_text = self.description.toPlainText()
            self.description.setPlainText(self.previous_text)

    def values(self):
        return self.name.text().strip() or self.default, self.description.toPlainText()

    def commit(self):
        try:
            self.save(*self.values())
            return True
        except (OSError, ValueError) as exc:
            self.error.setText(f"Details not saved. Your edits are still here. {exc}")
            self.description.setFocus()
            return False

    def accept(self):
        if (not self.repeat and self.values() == self.original) or self.commit():
            super().accept()

    def can_leave(self):
        if self.values() == self.original:
            return True
        box = W.QMessageBox
        answer = box.question(
            self,
            "Unsaved details",
            "Save changes to the experiment details?",
            box.Save | box.Discard | box.Cancel,
            box.Save,
        )
        return answer == box.Discard or (answer == box.Save and self.commit())

    def reject(self):
        if self.can_leave():
            super().reject()


TOPICS = {
    "Connect": [
        (
            "Connect a headband",
            "Turn on your Mendi and fit it snugly above your eyebrows. Choose Find headbands, check its identifier, then Connect.",
        ),
        (
            "Prepare an experiment",
            "Enter an optional name. Check Save to before Calibrate and record. Repeat setup copies a name. Include the previous description only if appropriate.",
        ),
    ],
    "Record": [
        (
            "Calibrate",
            "Stay still for at least 20 seconds. Six valid optical pairs on each side are required. Stopping now saves available samples without completed calibration.",
        ),
        (
            "Mark a block",
            "Start Rest, then alternate with Start Task (Ctrl+Space). During rest, type an optional task name or choose a recent one. If a marker is pending use Retry save, not a second marker.",
        ),
        (
            "Read the graphs",
            "HbO (solid) and HbR (dashed) are relative estimates for each side. Check the vertical scales. Motion shows raw counts and temperature is in °C. Gaps may reflect missing samples.",
        ),
        ("Finish", "Stop and save closes the recording. Check its summary before starting the next one."),
    ],
    "Playback": [
        (
            "Find a recording",
            "Search Library by name or description. Browse folder changes only the view. Settings changes the destination of future recordings. Keep frames.csv and session.json together.",
        ),
        (
            "Review a block",
            "Choose a marker, drag the slider or jump to an event. The overview covers the full recording even when graphs show 60 seconds. Space toggles playback on the slider.",
        ),
    ],
    "Troubleshooting": [
        (
            "Why is my headband missing?",
            "1. Check Bluetooth and turn on the headband.\n2. Close other apps connected to it.\n3. Return to Record and choose Search again.",
        ),
        (
            "Calibration takes longer than expected",
            "Keep still and check contact on the indicated side. Move hair away from the sensors.",
        ),
        (
            "Recording was interrupted",
            "Reconnect to the same headband and repeat calibration, or stop and save the available data.",
        ),
        (
            "Saving failed",
            "Restore access to the original drive and check permissions. Retry save preserves marker times. Keep the app open until saving succeeds.",
        ),
    ],
    "Shortcuts": [
        (
            "Keyboard shortcuts",
            "Ctrl+Space   Start the next block in Record\nCtrl+F   Search Library\nCtrl+O   Open session\nSpace   Play or pause on the timeline\n← / →   Move one second\nF1   Help for this view",
        )
    ],
    "About": [("fNIRS Session Recorder", "Version 2.1.0 · Mendi V4 · Recording format 2")],
}


class HelpWindow(W.QDialog):
    def sync_navigation(self):
        compact = self.width() < self.tabs.sizeHint().width() + 48 or self.topics.currentIndex() >= 4
        self.tabs.setVisible(not compact)
        self.topics.setVisible(compact)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.sync_navigation()


def show_help(parent, section="record"):
    existing = getattr(parent, "help_window", None)
    if existing is None:
        dialog = HelpWindow(parent)
        parent.help_window = dialog
        dialog.setWindowTitle("FSR Help")
        dialog.resize(600, 415)
        layout = W.QVBoxLayout(dialog)
        tabs = W.QTabBar()
        for topic in list(TOPICS)[:4]:
            tabs.addTab(topic)
        layout.addWidget(tabs)
        topics = W.QComboBox()
        topics.addItems(list(TOPICS))
        topics.setAccessibleName("Topic")
        layout.addWidget(topics)
        scroll = W.QScrollArea()
        scroll.setWidgetResizable(True)
        layout.addWidget(scroll, 1)
        row = W.QHBoxLayout()
        layout.addLayout(row)
        for key in ("Shortcuts", "About"):
            row.addWidget(W.QPushButton(key, flat=True, clicked=lambda _, k=key: topics.setCurrentText(k)))
        row.addStretch()
        row.addWidget(W.QPushButton("Close", clicked=dialog.close))

        def render(topic, selected=0):
            body = W.QWidget()
            column = W.QVBoxLayout(body)
            for i, (title, text) in enumerate(TOPICS[topic]):
                toggle = disclosure(title)
                label = W.QLabel(text)
                label.setWordWrap(True)
                label.setTextInteractionFlags(C.Qt.TextSelectableByMouse)
                column.addWidget(toggle)
                column.addWidget(label)
                toggle.toggled.connect(label.setVisible)
                toggle.setChecked(i == selected)
                label.setVisible(i == selected)
            column.addStretch()
            scroll.setWidget(body)

        def sync(topic):
            with C.QSignalBlocker(tabs):
                tabs.setCurrentIndex(topics.currentIndex() if topics.currentIndex() < 4 else -1)
            render(topic)

        topics.currentTextChanged.connect(sync)
        tabs.currentChanged.connect(topics.setCurrentIndex)
        dialog.tabs = tabs
        topics.currentIndexChanged.connect(dialog.sync_navigation)
        dialog.topics = topics
        dialog.render_topic = render
    dialog = parent.help_window
    topic, index = {
        "baseline": ("Record", 0),
        "recording": ("Record", 1),
        "library": ("Playback", 0),
        "player": ("Playback", 1),
        "lost": ("Troubleshooting", 2),
        "missing": ("Troubleshooting", 0),
        "retry": ("Troubleshooting", 3),
        "waiting": ("Troubleshooting", 1),
    }.get(section, ("Connect", 0))
    dialog.topics.setCurrentText(topic)
    dialog.render_topic(topic, index)
    dialog.show()
    dialog.raise_()
    dialog.activateWindow()
