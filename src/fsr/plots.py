import pyqtgraph as pg
from PySide6 import QtCore as C, QtWidgets as W
from fsr.dialogs import duration
from fsr.ui import disclosure


class TimeAxis(pg.AxisItem):
    def tickStrings(self, values, scale, spacing):
        return [duration(t) if spacing >= 1 else f"{duration(t)}.{int(t * 10) % 10}" for t in values]


class SignalPlot(pg.PlotWidget):
    def set_heading(self, title, legend, ink):
        self.heading = title
        self.legend = legend
        self.ink = ink
        self.compact = None
        self.update_heading()

    def update_heading(self):
        compact = self.width() < 450
        if compact == self.compact:
            return
        self.compact = compact
        labels = self.legend.replace("Estimated ", "") if compact else self.legend
        title = self.heading.replace(" forehead", "") if compact else self.heading
        self.setTitle(f"<b>{title}</b> &nbsp; {labels}", color=self.ink, size=f"{self.font().pointSize()}pt")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if "heading" in self.__dict__:
            self.update_heading()


class Graphs(W.QWidget):
    def __init__(self):
        super().__init__()
        outer = W.QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.toolbar = W.QHBoxLayout()
        outer.addLayout(self.toolbar)
        self.legend = W.QLabel()
        self.toolbar.addWidget(self.legend, 1)
        self.motion = disclosure("Motion && temperature")
        self.toolbar.addWidget(self.motion)
        self.scroll = W.QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(W.QFrame.NoFrame)
        outer.addWidget(self.scroll, 1)
        body = W.QWidget()
        self.scroll.setWidget(body)
        self.body = body
        main = W.QVBoxLayout(body)
        main.setContentsMargins(0, 0, 0, 0)
        self.curves = []
        self.plots = []
        self.lines = []
        ink = self.palette().text().color().name()
        base = self.palette().base().color()
        colors = (
            ("#ae3948", "#146787", "#7154aa") if base.lightness() > 128 else ("#ff99aa", "#79daff", "#d9aaff")
        )
        self.hints = W.QApplication.styleHints()
        if self.hints.accessibility().contrastPreference().name == "HighContrast":
            colors = (ink,) * 3
        styles = (C.Qt.SolidLine, C.Qt.DashLine, C.Qt.DotLine)
        pg.setConfigOptions(antialias=True, foreground=ink, background=base)
        for title, names, unit, height in [
            ("Left forehead", ["Estimated ΔHbO", "Estimated ΔHbR"], "relative units", 3),
            ("Right forehead", ["Estimated ΔHbO", "Estimated ΔHbR"], "relative units", 3),
            ("Acceleration", ["X", "Y", "Z"], "raw counts", 2),
            ("Gyroscope", ["X", "Y", "Z"], "raw counts", 2),
            ("Temperature", ["Temperature"], "°C", 2),
        ]:
            graph = SignalPlot(axisItems={"bottom": TimeAxis("bottom")})
            graph.setFocusPolicy(C.Qt.NoFocus)
            graph.setMinimumHeight(90 if len(self.plots) < 2 else 115)
            legend = (
                " &nbsp; ".join(
                    f'<span style="color:{color}">{symbol} {name}</span>'
                    for symbol, color, name in zip(("━", "┄", "··"), colors, names)
                )
                if len(names) > 1
                else ""
            )
            if len(names) == 2:
                self.legend.setText(legend.replace("Estimated ", ""))
                self.legend.setToolTip("Estimated changes in HbO and HbR · relative units")
                legend = ""
            graph.set_heading(title, legend, ink)
            if not self.plots:
                graph.getAxis("bottom").setStyle(showValues=False)
                graph.getAxis("bottom").setHeight(6)
            graph.setLabel("left", unit)
            graph.getAxis("left").setWidth(70)
            graph.getAxis("left").enableAutoSIPrefix(False)
            graph.showGrid(x=True, y=True, alpha=0.12)
            graph.setMouseEnabled(x=False, y=False)
            graph.hideButtons()
            graph.setMenuEnabled(False)
            for idx, name in enumerate(names):
                self.curves.append(
                    graph.plot(
                        name=name, pen=pg.mkPen(colors[idx], width=1.8, style=styles[idx]), connect="finite"
                    )
                )

            self.plots.append(graph)
            main.addWidget(graph, height)
        self.motion.toggled.connect(self.show_motion)
        self.availability(True)
        self.set_range(0, 60)

    def verticalScrollBar(self):
        return self.scroll.verticalScrollBar()

    def set_range(self, left, right):
        self.limits = (left, right)
        self.axis.setXRange(left, right, padding=0)

    def availability(self, optical, aux=None):
        self.optical = optical
        self.aux = [True] * 3 if aux is None else aux
        self.legend.setVisible(optical)
        self.axis = (
            self.plots[0]
            if optical
            else next((p for p, available in zip(self.plots[2:], self.aux) if available), self.plots[0])
        )
        for graph in self.plots:
            graph.setXLink(None)
        for graph in self.plots:
            if graph is not self.axis:
                graph.setXLink(self.axis)
        self.motion.setVisible(optical and any(self.aux))
        for plot in self.plots[:2]:
            plot.setVisible(optical)
        self.show_motion(self.motion.isChecked())

    def show_motion(self, visible):
        for plot, available in zip(self.plots[2:], self.aux):
            plot.setVisible(available and (visible or not self.optical))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.motion.setText("Motion" if self.width() < 510 else "Motion && temperature")

    def marker(self, stamp, label):
        line = pg.InfiniteLine(
            pos=stamp,
            angle=90,
            pen=pg.mkPen(
                self.palette().text().color(), style=C.Qt.DotLine if label == "Rest" else C.Qt.DashLine
            ),
        )
        line.setToolTip(f"{label} · {duration(stamp)}")
        self.plots[0].addItem(line, ignoreBounds=True)
        self.lines.append(line)
        return line

    def reset(self):
        for line in self.lines:
            self.plots[0].removeItem(line)
        self.lines.clear()
        for curve in self.curves:
            curve.clear()
        self.set_range(0, 60)
