import csv
from html import escape
from datetime import datetime
from pathlib import Path

from PySide6 import QtCore as C, QtWidgets as W

from fsr.dialogs import DetailsDialog, duration, open_folder
from fsr.player import Player
from fsr.recordings import edit_details, metadata, playback_data, outcome, numbered, marker_events
from fsr.ui import disclosure, icon


class ExperimentTable(W.QTreeWidget):
    def resizeEvent(self, event):
        super().resizeEvent(event)
        # Keep names readable even when the details pane takes half the window.
        width = self.viewport().width()
        self.setColumnHidden(1, width < 585)
        for i in range(self.topLevelItemCount()):
            item = self.topLevelItem(i)
            for row in [item] + [item.child(j) for j in range(item.childCount())]:
                if row.data(0, C.Qt.UserRole + 1):
                    row.setText(0, row.data(0, C.Qt.UserRole + 1 if width >= 585 else C.Qt.UserRole + 2))
        self.setColumnHidden(3, width < 585)
        self.setColumnHidden(2, width < 585)


class Library(W.QWidget):
    edited = C.Signal(object, object)

    def __init__(self, root, settings):
        super().__init__()
        self.settings = settings
        self.root = root
        self.busy = False
        self.entries = {}
        self.external = set()
        layout = W.QVBoxLayout(self)
        layout.setContentsMargins(18, 12, 18, 16)
        folders = W.QHBoxLayout()
        layout.addLayout(folders)
        self.location = W.QLabel()
        self.location.setTextFormat(C.Qt.PlainText)
        self.location.setSizePolicy(W.QSizePolicy.Ignored, W.QSizePolicy.Preferred)
        folders.addWidget(self.location, 1)
        self.previous = W.QPushButton("Previous folder", clicked=self.switch)
        folders.addWidget(self.previous)
        folders.addWidget(W.QPushButton("Browse folder…", clicked=self.archive))
        refresh = W.QPushButton(clicked=lambda: self.refresh())
        refresh.setToolTip("Refresh")
        refresh.setAccessibleName("Refresh")
        refresh.setIcon(icon(self, "\ue72c", "SP_BrowserReload"))
        folders.addWidget(refresh)
        folders.addWidget(W.QPushButton("Open session…", clicked=self.browse))
        self.set_root(root)
        controls = W.QHBoxLayout()
        layout.addLayout(controls)
        self.search = W.QLineEdit()
        self.search.setPlaceholderText("Search name or description (Ctrl+F)")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.search_changed)
        controls.addWidget(self.search, 1)
        self.order = W.QComboBox()
        self.order.addItems(["Newest first", "Oldest first"])
        self.order.setCurrentIndex(settings.value("sort", 0, type=int))
        self.order.currentIndexChanged.connect(self.render)
        controls.addWidget(self.order)
        split = W.QSplitter(C.Qt.Horizontal)
        self.split = split
        split.setChildrenCollapsible(False)
        layout.addWidget(split, 1)
        self.table = ExperimentTable()
        self.table.setRootIsDecorated(True)
        self.table.setIndentation(15)
        self.table.setHeaderLabels(["Experiment", "Recorded", "Length", "Status"])
        self.table.header().setStretchLastSection(False)
        self.table.header().setMinimumSectionSize(60)
        self.table.header().setSectionResizeMode(0, W.QHeaderView.Stretch)
        for index, width in enumerate((158, 70, 105), 1):
            self.table.setColumnWidth(index, width)
        self.table.setSelectionMode(W.QAbstractItemView.SingleSelection)
        self.table.currentItemChanged.connect(self.details)
        self.table.itemActivated.connect(
            lambda *_: self.play.click() if self.play.isEnabled() else self.compact(True)
        )
        self.table.setAccessibleName("Experiments")
        split.addWidget(self.table)
        self.table.setContextMenuPolicy(C.Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self.context_menu)
        detail = W.QWidget()
        self.pane = detail
        self.detail = W.QVBoxLayout(detail)
        self.heading = W.QLabel(objectName="title")
        self.heading.setTextFormat(C.Qt.PlainText)
        self.heading.setSizePolicy(W.QSizePolicy.Ignored, W.QSizePolicy.Preferred)
        self.subtitle = W.QLabel()
        self.subtitle.setWordWrap(True)
        self.detail.addWidget(self.heading)
        self.detail.addWidget(self.subtitle)
        actions = W.QHBoxLayout()
        self.detail.addLayout(actions)
        self.remove = W.QPushButton("Remove from list", clicked=self.unlink_entry)
        self.detail.addWidget(self.remove)
        self.back = W.QPushButton("‹ Results", flat=True, clicked=lambda: self.compact(False))
        self.detail.insertWidget(0, self.back, 0, C.Qt.AlignLeft)
        self.back.hide()
        self.info = W.QTextBrowser()
        self.info.setMinimumHeight(36)
        self.info.setSizePolicy(W.QSizePolicy.Expanding, W.QSizePolicy.Ignored)
        self.info.setOpenLinks(False)
        self.info.anchorClicked.connect(self.jump)
        self.detail.addWidget(self.info, 1)
        self.blocks = W.QListWidget()
        self.blocks.setAccessibleName("Jump to block")
        self.blocks.itemClicked.connect(self.jump_item)
        self.blocks.itemActivated.connect(self.jump_item)
        self.blocks.setMinimumHeight(42)
        self.blocks.setMaximumHeight(148)
        self.detail.addWidget(self.blocks, 1)
        self.tech = disclosure("Technical details")
        self.detail.addWidget(self.tech)
        self.tech.toggled.connect(self.details)
        self.copy = W.QPushButton(
            "Copy path", clicked=lambda: W.QApplication.clipboard().setText(str(self.selected()))
        )
        self.detail.addWidget(self.copy)
        split.addWidget(detail)
        split.setSizes([650, 310])
        if settings.contains("split"):
            split.restoreState(settings.value("split"))
            self.table.header().restoreState(settings.value("columns"))
        self.notice = W.QLabel()
        self.notice.setWordWrap(True)
        self.notice.setTextFormat(C.Qt.PlainText)
        layout.addWidget(self.notice)

        self.open = W.QPushButton("Open folder", clicked=lambda: open_folder(self, self.selected()))
        self.edit = W.QPushButton("Edit details", clicked=self.edit_selected)
        self.play = W.QPushButton(
            "Play", objectName="primary", clicked=lambda: self.play_folder(self.selected())
        )
        self.edit.setText("Edit…")
        self.open.setText("Folder")
        self.open.setIcon(icon(self, "\ue8b7", "SP_DirOpenIcon"))
        actions.addWidget(self.play)
        actions.addWidget(self.edit)
        actions.addWidget(self.open)
        actions.addStretch()
        self.narrow = W.QWidget()
        strip = W.QHBoxLayout(self.narrow)
        self.quick = W.QPushButton("Play", objectName="primary", clicked=self.play.click)
        strip.addWidget(self.quick)
        strip.addWidget(W.QPushButton("Details", clicked=lambda: self.compact(True)))
        layout.addWidget(self.narrow)
        self.narrow.hide()

        self.error = ""
        self.details()

    def search_changed(self):
        self.compact(False)
        self.render()

    def compact(self, details):
        small = self.width() < 740
        self.table.setVisible(not small or not details)

        self.pane.setVisible(not small or details)
        self.back.setVisible(small and details)
        self.narrow.setVisible(small and not details)
        if small and details:
            self.back.setFocus()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.compact(self.table.isHidden())

    def archive(self):
        path = W.QFileDialog.getExistingDirectory(self, "Browse recordings", str(self.root))
        if path:
            self.set_root(Path(path))
            self.compact(False)
            self.search.clear()
            self.refresh()

    def unlink_entry(self):
        self.external.discard(self.selected())
        self.refresh()

    def save_layout(self):
        self.settings.setValue("split", self.split.saveState())
        self.settings.setValue("columns", self.table.header().saveState())
        self.settings.setValue("sort", self.order.currentIndex())

    def set_root(self, root):
        self.root = root
        self.location.setText(root.name or str(root))
        self.location.setToolTip(str(root))
        self.previous.setToolTip(
            str(self.settings.value("previousFolder") if root == self.window().root else self.window().root)
        )
        self.previous.setVisible(root != self.window().root or bool(self.settings.value("previousFolder")))
        self.previous.setText("Previous folder" if root == self.window().root else "Recording folder")

    def switch(self):
        root = self.window().root
        self.set_root(Path(self.settings.value("previousFolder")) if self.root == root else root)
        self.compact(False)
        self.search.clear()
        self.refresh()

    def context_menu(self, point):
        item = self.table.itemAt(point)
        if not item or not item.data(0, C.Qt.UserRole):
            return
        self.table.setCurrentItem(item)
        menu = W.QMenu(self)
        for button in (self.play, self.edit, self.open, self.copy):
            action = menu.addAction(button.text())
            action.setEnabled(button.isEnabled())
            action.triggered.connect(button.click)
        if item.data(0, C.Qt.UserRole) in self.external:
            menu.addAction("Remove from list", self.unlink_entry)
        menu.exec(self.table.viewport().mapToGlobal(point))
        menu.deleteLater()

    def jump_item(self, item):
        if self.play.isEnabled() and not getattr(self, "opening", False):
            self.opening = True
            self.play_folder(self.selected(), item.data(C.Qt.UserRole))
            C.QTimer.singleShot(0, self, lambda: setattr(self, "opening", False))

    def jump(self, url):
        if url.scheme() == "marker" and self.play.isEnabled():
            self.play_folder(self.selected(), float(url.path()))

    def selected(self):
        item = self.table.currentItem()
        return item.data(0, C.Qt.UserRole) if item else None

    def browse(self):
        path = W.QFileDialog.getExistingDirectory(self, "Select a session folder", str(self.root))
        if path:
            folder = Path(path)
            self.external.add(folder)
            self.search.clear()
            self.refresh(folder)
            if self.width() < 740:
                self.compact(True)

    def refresh(self, select=None):
        self.entries.clear()
        self.error = ""
        folders = self.external.copy()
        try:
            if self.root.exists():
                folders.update(
                    p
                    for p in self.root.iterdir()
                    if p.is_dir() and ((p / "session.json").exists() or (p / "frames.csv").exists())
                )
            else:
                self.error = "Folder unavailable. Check Settings or use Open session…"
        except OSError as exc:
            self.error = f"Cannot read {self.root}. Check Settings. {exc}"
        for folder in folders:
            try:
                meta = metadata(folder)
                if not (folder / "frames.csv").is_file():
                    raise ValueError("Missing frames.csv. Check the original folder.")
                self.entries[folder] = (meta, "")
            except (OSError, ValueError) as exc:
                self.entries[folder] = (None, str(exc))
        self.render(select=select)

    def render(self, *_args, select=None):
        select = select or self.selected()
        needle = self.search.text().strip().casefold()
        rows = []
        unsupported = []
        external = []
        from collections import Counter

        names = Counter(m["name"] for m, e in self.entries.values() if m)
        for folder, (meta, error) in self.entries.items():
            name = meta["name"] if meta else folder.name
            description = meta.get("description", "") if meta else ""
            if needle not in (name + "\n" + description).casefold():
                continue
            date = datetime.fromisoformat(meta["started_utc"]).astimezone() if meta else None
            if meta:
                status = outcome(meta) if meta["status"] == "finished" else "Incomplete"
            else:
                status = "Unsupported" if error.startswith("Unsupported") else "Damaged"
            length = duration(meta["elapsed_seconds"]) if meta and "elapsed_seconds" in meta else "—"
            date_text = date.strftime("%Y-%m-%d %H:%M:%S") if date else "—"
            if names[name] > 1:
                name += f" · {folder.name[-8:]}"
            short = name + "\n" + date_text + " · " + length + " · " + status
            item = W.QTreeWidgetItem(
                [
                    short if self.table.viewport().width() < 585 else name,
                    date_text,
                    length,
                    "Calibrated" if status == "Calibration complete" else status,
                ]
            )
            item.setToolTip(3, status)
            item.setData(0, C.Qt.UserRole + 1, name)
            item.setData(0, C.Qt.UserRole + 2, short)
            item.setData(0, C.Qt.UserRole, folder)
            item.setToolTip(0, str(folder))
            if folder in self.external and folder.parent != self.root:
                external.append(item)
                continue
            if status == "Unsupported" and not needle:
                unsupported.append(item)
                continue
            rows.append((date.timestamp() if date else 0, item))
        rows.sort(key=lambda row: row[0], reverse=self.order.currentIndex() == 0)
        with C.QSignalBlocker(self.table):
            self.table.clear()
            items = [item for _, item in rows]
            if unsupported:
                group = W.QTreeWidgetItem([f"Unsupported folders ({len(unsupported)})"])
                group.addChildren(unsupported)
                items.append(group)
            if external:
                group = W.QTreeWidgetItem([f"Opened separately ({len(external)})"])
                group.addChildren(external)
                items.append(group)
            self.table.addTopLevelItems(items)
            if external:
                group.setExpanded(True)
            if items:
                chosen = next(
                    (
                        i
                        for i in items + unsupported + external
                        if select is not None and i.data(0, C.Qt.UserRole) == select
                    ),
                    items[0],
                )
                if chosen.parent():
                    chosen.parent().setExpanded(True)
                self.table.setCurrentItem(chosen)
        self.details()

    def details(self, *_):
        self.blocks.clear()
        self.blocks.hide()
        folder = self.selected()
        meta, error = self.entries.get(folder, (None, ""))
        finished = bool(meta and meta["status"] == "finished")
        self.open.setEnabled(bool(folder))
        self.edit.setEnabled(finished)
        self.play.setEnabled(finished and bool(meta["frames"]) and not self.busy)
        self.quick.setEnabled(self.play.isEnabled())
        self.heading.setText(meta["name"] if meta else folder.name if folder else "Library")
        self.heading.setToolTip(self.heading.text())
        self.subtitle.clear()
        self.remove.setVisible(folder in self.external and folder.parent != self.root)
        self.notice.setText(
            "Stop and save the active session to enable playback." if self.busy else self.error
        )
        self.notice.setVisible(bool(self.notice.text()))
        self.tech.setVisible(finished)
        self.copy.setEnabled(bool(folder))
        self.copy.setVisible(bool(folder) and self.tech.isChecked())
        if not folder and self.table.currentItem():
            text = (
                "Sessions opened from other locations."
                if self.table.currentItem().child(0)
                and self.table.currentItem().child(0).data(0, C.Qt.UserRole) in self.external
                else (
                    "These folders use an unsupported format. Expand the group to open a folder in File Explorer."
                )
            )
        elif not folder:
            text = (
                "No matches. Clear the search or try another name."
                if self.search.text()
                else ("No recordings yet. Start in Record, change the library folder or open a session.")
            )
        elif error:
            text = f"{error}\n\n{folder}\n\nCheck the files and refresh the library."
        elif not finished:
            text = "Incomplete session. Finish recording or check the files in the session folder."
        else:
            rates = [f"{s['rate_hz']:.2f} Hz" if s.get("rate_hz") else "—" for s in meta["segments"]]
            date = datetime.fromisoformat(meta["started_utc"]).astimezone()
            self.subtitle.setText(
                f"{date:%Y-%m-%d %H:%M:%S} · {duration(meta['elapsed_seconds'])}\n{outcome(meta)}"
            )
            marks = list(numbered(marker_events(meta)))
            description = escape(meta.get("description") or "No description").replace("\n", "<br>")
            text = f"<p>{description}</p>"
            if folder.parent != self.root:
                text = f"<p>{escape(str(folder))}</p>" + text
            if meta.get("gaps"):
                text += f'<p><a href="marker:{meta["gaps"][0]}">Show first gap</a></p>'
            if marks:
                self.blocks.show()
                for stamp, label in marks:
                    item = W.QListWidgetItem(f"{duration(stamp)}    {label}   ›")
                    item.setData(C.Qt.UserRole, stamp)
                    item.setToolTip(label)
                    item.setSizeHint(C.QSize(0, self.fontMetrics().height() + 12))
                    self.blocks.addItem(item)
            else:
                text += "<p>No markers</p>"
            if not meta["frames"]:
                text += "<p>Empty recording. Check the headset and record again.</p>"
            if self.tech.isChecked():
                text += f"<hr>{meta['frames']:,} frames · {len(rates)} segments<br>{', '.join(rates)}<p>{escape(str(folder))}</p>"
            self.info.setHtml(text)
            return
        self.info.setPlainText(text)

    def edit_selected(self):
        folder = self.selected()
        meta, _ = self.entries[folder]

        def save(*args):
            self.edited.emit(folder, edit_details(folder, *args))

        dialog = DetailsDialog(self, meta, save, folder)
        if dialog.exec():
            self.refresh(folder)
        dialog.deleteLater()

    def play_folder(self, folder, position=0, summary=False):
        if self.busy:
            return
        try:
            meta = metadata(folder)
            if meta["status"] != "finished":
                raise ValueError("Finish the recording first.")
            data = playback_data(folder, meta)
        except (OSError, ValueError, TypeError, csv.Error, OverflowError) as exc:
            W.QMessageBox.warning(
                self, "Cannot play recording", f"{folder}\n{exc}\nCheck both session files."
            )
            return
        player = Player(self.window() if summary else self, meta, *data, summary=summary)
        player.seek(position)
        player.exec()
        player.deleteLater()
