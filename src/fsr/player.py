from bisect import bisect_right
import time
import numpy as np
from datetime import datetime
from fsr.recordings import numbered, outcome
from fsr.ui import icon

import pyqtgraph as pg
from PySide6 import QtCore as C, QtGui as G, QtWidgets as W

from fsr.dialogs import duration, show_help
from fsr.plots import Graphs


class Timeline(W.QWidget):
    jumped = C.Signal(float)

    def __init__(self, length, events, regions):
        super().__init__()
        self.pad = 0
        self.position = 0
        self.window_range = None
        self.length = max(length, 0.001)
        changes = {0: []}
        for t, label in numbered(events):
            if label != "Gap":
                changes.setdefault(t, []).append(("block", "Signal" if label == "Calibration" else label))
        for start, end, label in regions:
            if end > start:
                changes.setdefault(start, []).append((label, 1))
                changes.setdefault(end, []).append((label, -1))
        self.starts = []
        self.labels = []
        self.display = []
        blocks = ("Rest", "Task")
        display = "Signal"
        active = {"Calibration": 0, "Gap": 0}
        block = "Signal"
        for t in sorted(changes):
            if t >= self.length:
                break
            for key, value in changes[t]:
                if key == "block":
                    display = value
                    block = value.partition(" ")[0]
                else:
                    active[key] += value
            self.starts.append(t)
            self.labels.append("Gap" if active["Gap"] else "Calibration" if active["Calibration"] else block)
            self.display.append(display if self.labels[-1] in blocks else self.labels[-1])
        self.setMinimumHeight(self.fontMetrics().height() + 12)
        self.setMouseTracking(True)
        self.setCursor(C.Qt.PointingHandCursor)
        self.setAccessibleName("Recording blocks · use Jump to for keyboard navigation")

    def index(self, t):
        return max(0, bisect_right(self.starts, t) - 1)

    def at(self, event):
        return self.index(
            (event.position().x() - self.pad) * self.length / max(1, self.width() - 2 * self.pad)
        )

    def mousePressEvent(self, event):
        if event.button() == C.Qt.LeftButton:
            self.jumped.emit(self.starts[self.at(event)])

    def mouseMoveEvent(self, event):
        i = self.at(event)
        self.setToolTip(f"{duration(self.starts[i])} · {self.display[i]}")

    def paintEvent(self, event):
        painter = G.QPainter(self)
        pal = self.palette()
        painter.translate(self.pad, 0)
        scale = (self.width() - 2 * self.pad) / self.length
        for start, end, label, caption in zip(
            self.starts, self.starts[1:] + [self.length], self.labels, self.display
        ):
            rect = C.QRect(
                round(start * scale), 0, max(1, round(end * scale) - round(start * scale)), self.height()
            )
            color = {"Task": pal.highlight(), "Rest": pal.base(), "Calibration": pal.midlight()}.get(
                label, pal.alternateBase()
            )
            painter.fillRect(rect, color)
            painter.setPen(pal.highlightedText().color() if label == "Task" else pal.text().color())
            if label == "Gap":
                painter.fillRect(rect, G.QBrush(pal.text().color(), C.Qt.BDiagPattern))
            painter.drawLine(rect.topLeft(), rect.bottomLeft())
            if rect.width() > self.fontMetrics().horizontalAdvance(caption.partition(" · ")[0]) + 6:
                text = self.fontMetrics().elidedText(caption, C.Qt.ElideRight, rect.width() - 6)
                painter.drawText(rect, C.Qt.AlignCenter, text)
        if self.window_range:
            left, right = self.window_range
            painter.setPen(G.QPen(pal.text().color(), 2))
            painter.drawRect(C.QRectF(left * scale, 1, (right - left) * scale, self.height() - 2))
        x = round(self.position * scale)
        for brush, width in [(pal.base(), 4), (pal.text(), 2)]:
            painter.setPen(G.QPen(brush, width))
            painter.drawLine(x, 0, x, 6)
            painter.drawLine(x, self.height() - 6, x, self.height())
        painter.end()


class Player(W.QDialog):
    def __init__(self, parent, meta, data, events, regions, summary=False):
        super().__init__(parent)
        self.setWindowTitle(meta["name"] + " — Playback — FSR")
        self.resize(parent.window().size())
        self.length = meta["elapsed_seconds"]
        self.position = 0.0
        self.timer = C.QTimer(self)
        self.timer.setInterval(33)
        self.timer.timeout.connect(self.tick)
        self.finished.connect(lambda: self.timer.stop())
        layout = W.QVBoxLayout(self)
        top = W.QHBoxLayout()
        layout.addLayout(top)
        top.addWidget(W.QPushButton("‹ Summary" if summary else "‹ Library", clicked=self.close))
        self.view = W.QComboBox()
        self.view.addItems(["Full session", "60 seconds"])

        title = W.QLabel(objectName="title")
        title.setTextFormat(C.Qt.PlainText)
        date = (
            datetime.fromisoformat(meta["started_utc"]).astimezone().strftime(" · %d %b %H:%M:%S")
            if "started_utc" in meta
            else ""
        )
        title.setText(meta["name"] + date)
        title.setToolTip(meta["name"])
        title.setSizePolicy(W.QSizePolicy.Ignored, W.QSizePolicy.Preferred)
        top.addWidget(title, 1)
        top.addWidget(W.QLabel("Jump to"))
        self.events = W.QComboBox()
        self.events.setMinimumContentsLength(19)
        self.events.setSizeAdjustPolicy(W.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.events.setPlaceholderText("Timeline events")
        self.blocks = []
        for stamp, label in numbered(events):
            if label.startswith(("Task ", "Rest ")):
                self.blocks.append((stamp, label))
            self.events.addItem(f"{duration(stamp)}   {label}", stamp)
        self.events.setCurrentIndex(-1)
        self.events.setEnabled(bool(events))
        self.events.activated.connect(lambda i: self.seek(self.events.itemData(i)))
        top.addWidget(self.events)
        self.status = W.QLabel()
        self.status.setWordWrap(True)
        if "segments" in meta:
            self.status.setText(outcome(meta))
        self.overview = W.QLabel("Full recording · highlighted range is the graph window")
        layout.addWidget(self.status)
        self.graphs = Graphs()
        self.graphs.toolbar.addWidget(self.view, 0, C.Qt.AlignRight)
        self.graphs.layout().setContentsMargins(0, 0, 10, 0)
        optical = np.isfinite(data[:, 1:5]).any()
        auxiliary = [np.isfinite(data[:, a:b]).any() for a, b in [(5, 8), (8, 11), (11, 12)]]
        self.graphs.availability(bool(optical), auxiliary)
        if not optical:
            if "No optical estimates" not in self.status.text():
                self.status.setText(self.status.text() + " · No HbO or HbR estimates available.")
        layout.addWidget(self.graphs, 1)
        self.settings = getattr(parent, "settings", None)
        if self.settings is not None:
            self.graphs.motion.setChecked(self.settings.value("playerMotion", False, type=bool))
            self.graphs.motion.toggled.connect(lambda on: self.settings.setValue("playerMotion", on))
        for column, curve in enumerate(self.graphs.curves, 1):
            curve.setData(data[:, 0], data[:, column])
        self.cursors = []
        for graph in self.graphs.plots:
            for start, end, label in regions:
                color = "#c788512b" if label == "Gap" else "#75889922"
                band = pg.LinearRegionItem((start, end), movable=False, brush=color, pen=None)
                band.setZValue(-5)
                graph.addItem(band, ignoreBounds=True)
            cursor = pg.InfiniteLine(pos=0, angle=90, pen=pg.mkPen(self.palette().text().color(), width=2))
            graph.addItem(cursor, ignoreBounds=True)
            self.cursors.append(cursor)
        for stamp, label in events:
            label = label.partition(" · ")[0]
            if label in ("Rest", "Task"):
                line = self.graphs.marker(stamp, label)
                line.sigClicked.connect(lambda *args, t=stamp: self.seek(t))
        self.timeline = Timeline(self.length, events, regions)
        self.timeline.jumped.connect(self.seek)
        layout.addWidget(self.overview)
        self.track = W.QVBoxLayout()
        layout.addLayout(self.track)
        self.track.addWidget(self.timeline)
        self.slider = W.QSlider(C.Qt.Horizontal)
        self.slider.setSingleStep(1000)
        self.slider.setRange(0, round(self.length * 1000))
        self.slider.setAccessibleName("Recording position")
        self.slider.valueChanged.connect(lambda value: self.seek(value / 1000))
        self.track.addWidget(self.slider)
        for plot in self.graphs.plots:
            plot.getViewBox().sigResized.connect(self.align_tracks)
        controls = W.QHBoxLayout()
        layout.addLayout(controls)
        self.play = W.QPushButton("Play", objectName="primary", clicked=self.toggle)
        self.play.setIcon(icon(self, "\ue768", "SP_MediaPlay"))
        controls.addWidget(self.play)
        controls.addWidget(W.QPushButton("Restart", clicked=lambda: self.seek(0)))
        self.clock = W.QLabel()
        controls.addWidget(self.clock)
        self.block = W.QLabel()
        controls.addWidget(self.block)
        self.since = W.QLabel()
        self.since.setTextFormat(C.Qt.PlainText)
        controls.addWidget(self.since)
        controls.addStretch()
        self.speed = W.QComboBox()
        for factor in (0.5, 1, 2, 4):
            self.speed.addItem(f"{factor}×", factor)
        self.speed.setCurrentIndex(1)
        self.speed.setAccessibleName("Playback speed")
        controls.addWidget(self.speed)
        self.view.currentIndexChanged.connect(lambda: self.seek(self.position))
        G.QShortcut(G.QKeySequence("F1"), self, activated=lambda: show_help(self, "player"))
        self.slider.setFocus()
        self.seek(0)

    def align_tracks(self, *_):
        graph = next((p for p in self.graphs.plots if not p.isHidden()), None)
        if graph is None:
            return
        rect = graph.getViewBox().sceneBoundingRect()
        offset = graph.viewport().mapTo(self, C.QPoint(0, 0)).x()
        margin = self.layout().contentsMargins().left()
        left = max(0, round(offset + rect.left()) - margin)
        right = max(0, self.width() - margin - round(offset + rect.right()))
        knob = self.slider.style().pixelMetric(W.QStyle.PM_SliderLength, None, self.slider) // 2
        self.track.setContentsMargins(max(0, left - knob), 0, max(0, right - knob), 0)

        self.timeline.pad = knob

    def showEvent(self, event):
        super().showEvent(event)
        C.QTimer.singleShot(0, self, self.align_tracks)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.since.setVisible(self.width() >= 540)
        C.QTimer.singleShot(0, self, self.align_tracks)

    def keyPressEvent(self, event):
        if event.key() == C.Qt.Key_Space and not event.isAutoRepeat():
            self.toggle()
        else:
            super().keyPressEvent(event)

    def toggle(self):
        if self.timer.isActive():
            self.timer.stop()
            self.play.setText("Play")
            self.play.setIcon(icon(self, "\ue768", "SP_MediaPlay"))
        else:
            if self.position >= self.length:
                self.seek(0)
            self.last_tick = time.perf_counter()
            self.timer.start()
            self.play.setText("Pause")
            self.play.setIcon(icon(self, "\ue769", "SP_MediaPause"))

    def tick(self):
        now = time.perf_counter()
        self.seek(self.position + (now - self.last_tick) * self.speed.currentData())

    def seek(self, position):
        self.last_tick = time.perf_counter()
        self.position = max(0, min(position, self.length))
        if self.position >= self.length and self.timer.isActive():
            self.toggle()
        with C.QSignalBlocker(self.slider):
            self.slider.setValue(round(self.position * 1000))
        self.clock.setText(f"{duration(self.position)} / {duration(self.length)}")
        current = self.timeline.labels[self.timeline.index(self.position)]
        self.block.setText(current)
        self.block.setToolTip(self.timeline.display[self.timeline.index(self.position)])
        self.since.clear()
        if current in ("Rest", "Task"):
            index = bisect_right(self.blocks, (self.position, chr(0x10FFFF))) - 1
            if index >= 0:
                stamp, label = self.blocks[index]
                numbered_label, separator, name = label.partition(" · ")
                short_name = self.since.fontMetrics().elidedText(name, C.Qt.ElideRight, 130)
                self.since.setText(
                    numbered_label.split()[1] + separator + short_name
                    + " · " + duration(self.position - stamp) + " elapsed"
                )
        for cursor in self.cursors:
            cursor.setValue(self.position)
        width = min(self.length, 60) if self.view.currentIndex() else self.length
        left = max(0, min(self.position - width / 2, self.length - width))
        limits = (left, left + max(0.1, width))
        self.overview.setVisible(bool(self.view.currentIndex()))
        self.timeline.window_range = limits if self.view.currentIndex() else None
        self.timeline.position = self.position
        self.timeline.update()
        if limits != getattr(self, "limits", None):
            self.graphs.set_range(*limits)
            self.limits = limits
