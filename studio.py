import sys
import time
from collections import deque
from pathlib import Path

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore as C, QtGui as G, QtWidgets as W
from acquisition import Acquisition
from session import PLOTS

INK = "#263b3b"
PALETTE = ("#ad4952","#216e90","#8674af")


def duration(seconds):
    m,s = divmod(int(max(0,seconds)),60)
    return f"{m:02}:{s:02}"


class Window(W.QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("fNIRS Session Recorder")
        self.resize(1240,805)
        self.setMinimumSize(900,600)
        self.state = "starting"
        self.last = self.folder = self.began = self.last_segment = None
        self.closing = False
        self.points = deque(maxlen=4096)
        self.curves = []
        self.plots = []
        root = Path(C.QStandardPaths.writableLocation(C.QStandardPaths.DocumentsLocation))
        self.worker = Acquisition(root/"fNIRS Session Recorder"/"Recordings")
        self.worker.event.connect(self.on_event)
        self.worker.finished.connect(self.worker_finished)
        body=W.QWidget()
        self.setCentralWidget(body)
        layout=W.QHBoxLayout(body)
        layout.setContentsMargins(0,0,0,0)
        layout.setSpacing(0)
        sidebar=W.QFrame(objectName="rail")
        sidebar.setFixedWidth(255)
        layout.addWidget(sidebar)
        side=W.QVBoxLayout(sidebar)
        side.setContentsMargins(22,28,22,22)
        side.setSpacing(12)
        side.addWidget(W.QLabel("fNIRS\nSession Recorder",objectName="brand"))
        side.addSpacing(15)
        side.addWidget(W.QLabel("HEADBAND",objectName="caption"))
        self.device=W.QComboBox()
        self.device.setPlaceholderText("Select a headband")
        side.addWidget(self.device)
        self.connection=W.QLabel("Disconnected")
        self.power=W.QLabel("Battery   —")
        side.addWidget(self.connection)
        side.addWidget(self.power)
        self.find=W.QPushButton("Find headbands")
        self.primary=W.QPushButton("Connect",objectName="primary")
        self.find.clicked.connect(lambda: self.command("scan"))
        self.primary.clicked.connect(self.primary_action)
        side.addWidget(self.find)
        side.addWidget(self.primary)
        side.addSpacing(12)
        side.addWidget(W.QLabel("SESSION",objectName="caption"))
        self.stage=W.QLabel("Ready",objectName="stage")
        self.hint=W.QLabel()
        self.hint.setWordWrap(True)
        self.baseline=W.QLabel()
        self.baseline.setWordWrap(True)
        side.addWidget(self.stage)
        side.addWidget(self.hint)
        side.addWidget(self.baseline)
        side.addStretch()
        self.stop=W.QPushButton("Stop and save",objectName="save")
        self.stop.clicked.connect(lambda: self.command("finish"))
        self.open=W.QPushButton("Open session folder")
        self.open.clicked.connect(lambda: G.QDesktopServices.openUrl(C.QUrl.fromLocalFile(str(self.folder))))
        side.addWidget(self.stop)
        side.addWidget(self.open)
        panel=W.QWidget()
        layout.addWidget(panel,1)
        main=W.QVBoxLayout(panel)
        main.setContentsMargins(24,18,24,16)
        main.setSpacing(10)
        head=W.QHBoxLayout()
        head.addWidget(W.QLabel("Session recorder",objectName="title"))
        head.addStretch()
        self.stats=W.QLabel("00:00   ·   0 frames")
        head.addWidget(self.stats)
        main.addLayout(head)
        self.age=W.QLabel("Last frame   —",objectName="muted")
        main.addWidget(self.age)
        pg.setConfigOptions(antialias=True,foreground=INK,background="#fbfbf8")
        for title,names,unit,height in [
            ("Left forehead",["Estimated ΔHbO","Estimated ΔHbR"],"relative units",3),
            ("Right forehead",["Estimated ΔHbO","Estimated ΔHbR"],"relative units",3),
            ("Acceleration",["X","Y","Z"],"raw counts",2),
            ("Gyroscope",["X","Y","Z"],"raw counts",2),
            ("Temperature",["Temperature"],"°C",2)]:
            graph=pg.PlotWidget()
            graph.setMinimumHeight(60)
            graph.setTitle(title,color=INK,size="10pt")
            graph.setLabel("left",unit)
            graph.getAxis("left").setWidth(70)
            graph.showGrid(x=True,y=True,alpha=.12)
            graph.setMouseEnabled(x=False,y=False)
            graph.hideButtons()
            graph.setMenuEnabled(False)
            if len(names)>1:
                graph.addLegend(offset=(-8,0),colCount=len(names),labelTextSize="8pt")
            for idx,name in enumerate(names):
                self.curves.append(graph.plot(name=name,pen=pg.mkPen(PALETTE[idx],width=1.8),
                                              symbol="o",symbolSize=3,symbolBrush=PALETTE[idx],symbolPen=None,connect="finite"))
            if self.plots:
                graph.setXLink(self.plots[0])
            self.plots.append(graph)
            main.addWidget(graph,height)
        self.plots[-1].setLabel("bottom","Elapsed time (s)")
        self.plots[0].setXRange(0,60,padding=0)
        self.setStyleSheet("""
            QWidget {font: 10pt 'Segoe UI'; color:#263b3b; background:#f3f4ef}
            QFrame#rail, #rail QLabel {background:#193c3a;color:#eff4e9}
            QLabel#brand {font:600 17pt 'Segoe UI';color:#dcf4df}
            QLabel#caption {font:600 9pt 'Segoe UI';color:#a6d2c7}
            QLabel#stage {font:600 15pt 'Segoe UI'}
            QLabel#title {font:600 22pt 'Segoe UI'}
            QLabel#muted {color:#576b68}
            QPushButton,QComboBox {padding:8px;border:1px solid #97ada6;border-radius:6px;background:#eff4ef}
            QPushButton:hover {background:#d6e8df} QPushButton#primary {background:#b4e8ce}
            QPushButton#save {background:#ffdfbe}
            QPushButton:disabled,QPushButton#primary:disabled,QPushButton#save:disabled {background:#34534f;color:#aabbb5}
        """)
        self.choose_state("starting")
        self.timer=C.QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(34)
        self.worker.start()

    def command(self,name,arg=None):
        self.choose_state("working")
        self.worker.send(name,arg)

    def primary_action(self):
        if self.state=="connected":
            self.command("baseline")
        elif self.state=="lost":
            self.command("reconnect")
        else:
            self.command("connect",self.device.currentData())

    def choose_state(self,state):
        self.state=state
        self.find.setEnabled(state in ("idle","select"))
        self.device.setEnabled(state=="select")
        self.primary.setText({"connected":"Calibrate and record","lost":"Reconnect"}.get(state,"Connect"))
        self.primary.setEnabled(state in ("select","connected","lost"))
        self.stop.setEnabled(state in ("baseline","recording","lost","connected"))
        self.stop.setText("Disconnect" if state=="connected" else "Stop and save")
        self.open.setEnabled(self.folder is not None)
        self.stage.setText({"idle":"Ready","select":"Select device","connected":"Ready to calibrate","baseline":"Resting baseline",
                            "recording":"Recording","lost":"Interrupted","working":"Working…"}.get(state,"Starting…"))
        if state in ("idle","lost","select"):
            self.connection.setText("Disconnected")
            self.power.setText("Battery   —")
        elif state in ("connected","baseline","recording"):
            self.connection.setText("Connected")

    @C.Slot(str,object)
    def on_event(self,kind,data):
        if kind=="state":
            self.choose_state(data[0])
            self.hint.setText(data[1])
            if data[0]!="baseline":
                self.baseline.clear()
        elif kind=="devices":
            self.device.clear()
            for name,address in data:
                self.device.addItem(f"{name} · {address}",address)
            if data:
                self.device.setCurrentIndex(0)
        elif kind=="battery":
            self.power.setText(f"Battery   {data['percentage']}%   ·   "+("Charging" if data["charging"] else "On battery"))
        elif kind=="baseline":
            self.segment_start=data
            self.pairs=(0,0)
        elif kind=="pairs":
            self.pairs=data
        elif kind=="new":
            self.folder=data
            self.points.clear()
            self.last=None
            self.began=time.monotonic()
            self.frames=0
            self.last_segment=None
            for curve in self.curves: curve.clear()
        elif kind=="saved":
            self.folder,n,seconds=data
            self.began=None
            self.stats.setText(f"{duration(seconds)}   ·   {n} frames saved")

    def refresh(self):
        now=time.monotonic()
        changed=False
        while self.worker.pending:
            stamp,n,row=self.worker.pending.popleft()
            if self.last_segment is not None and row["segment"]!=self.last_segment:
                self.points.append([row["elapsed_seconds"],*([float("nan")]*len(PLOTS))])
            self.last_segment=row["segment"]
            self.last=stamp
            self.frames=n
            self.points.append([row["elapsed_seconds"],*(row.get(k,float("nan")) for k in PLOTS)])
            changed=True
        if changed:
            end=self.points[-1][0]
            while len(self.points)>1 and self.points[1][0]<end-60:
                self.points.popleft()
            data=np.array(self.points)
            for i,curve in enumerate(self.curves):
                values = data[:,i+1]
                if np.isfinite(values).any():
                    curve.setData(data[:,0],values)
                else:
                    curve.clear()
            self.plots[0].setXRange(max(0,end-60),max(60,end),padding=0)
        if self.last is not None:
            self.age.setText(f"Last frame   {now-self.last:.1f} s ago")
        if self.began is not None:
            self.stats.setText(f"{duration(now-self.began)}   ·   {self.frames:,} frames")
        if self.state=="baseline":
            remaining=max(0,20-(now-self.segment_start))
            self.baseline.setText(f"{remaining:.0f} s remaining" if remaining else "Waiting for valid pairs…")
            self.baseline.setText(self.baseline.text()+f"\nLeft  {self.pairs[0]} / 6     Right  {self.pairs[1]} / 6")

    def worker_finished(self):
        if self.closing: self.close()

    def closeEvent(self,event):
        if self.worker.isRunning():
            event.ignore()
            if not self.closing:
                self.closing=True
                self.setEnabled(False)
                self.worker.send("quit")
        else:
            event.accept()


if __name__=="__main__":
    app=W.QApplication(sys.argv)
    app.setApplicationName("fNIRS Session Recorder")
    app.setWindowIcon(G.QIcon(str(Path(__file__).parent/"assets"/"fsr.ico")))
    window=Window()
    window.show()
    sys.exit(app.exec())
