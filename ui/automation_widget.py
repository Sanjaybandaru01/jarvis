"""Computer Automation, Internet Search, File Management, and Productivity UI panels."""

from __future__ import annotations

import html
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QTabWidget,
    QTextBrowser,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from core.assistant import JarvisAssistant
from core.command_handler import safe_calculate
from ui.widgets import GlassCard, SectionHeader, ask_action_confirmation


class SearchWorker(QThread):
    """Background worker for live web search and Wikipedia lookups."""

    finished_result = Signal(object, str)

    def __init__(self, assistant: JarvisAssistant, query: str, mode: str) -> None:
        super().__init__()
        self.assistant = assistant
        self.query = query
        self.mode = mode

    def run(self) -> None:
        if self.mode == "wiki":
            res = self.assistant.browser.search_wikipedia(self.query)
        else:
            res = self.assistant.browser.search_web(self.query)
        self.finished_result.emit(res, self.mode)


class AutomationWidget(QWidget):
    """Safe allowlisted automation control center."""

    action_logged = Signal(str)

    def __init__(self, assistant: JarvisAssistant, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.assistant = assistant
        self._search_worker: SearchWorker | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(10)

        root.addWidget(
            SectionHeader(
                "Computer Automation & Web Intelligence",
                "Validated allowlisted actions only. Consequential operations require confirmation.",
            )
        )

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_apps_tab(), "Apps & Websites")
        self.tabs.addTab(self._build_search_tab(), "Internet Search")
        self.tabs.addTab(self._build_files_tab(), "File Manager")
        self.tabs.addTab(self._build_diagnostics_tab(), "System Info")
        root.addWidget(self.tabs, stretch=1)

        self.status_banner = QLabel("Ready. All actions are validated against the allowlist.")
        self.status_banner.setObjectName("MutedLabel")
        root.addWidget(self.status_banner)

        self.refresh_diagnostics()

    def _set_status(self, msg: str) -> None:
        self.status_banner.setText(msg)
        self.action_logged.emit(msg)

    # ------------------------------------------------------------------
    # Tab 1: Apps & Websites
    # ------------------------------------------------------------------
    def _build_apps_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(12)

        # Allowlisted Applications
        apps_card = GlassCard()
        apps_layout = QVBoxLayout(apps_card)
        apps_layout.setContentsMargins(12, 12, 12, 12)
        apps_layout.addWidget(QLabel("Allowlisted Desktop Applications"))

        grid = QGridLayout()
        apps = self.assistant.app_launcher.list_supported_apps()
        for idx, app in enumerate(apps):
            btn = QPushButton(app["name"])
            btn.clicked.connect(lambda checked=False, key=app["key"]: self._launch_app(key))
            grid.addWidget(btn, idx // 3, idx % 3)
        apps_layout.addLayout(grid)
        layout.addWidget(apps_card)

        # Websites & URLs
        web_card = GlassCard()
        web_layout = QVBoxLayout(web_card)
        web_layout.setContentsMargins(12, 12, 12, 12)
        web_layout.addWidget(QLabel("Quick Websites & Custom URL"))

        quick_row = QHBoxLayout()
        for label, target in [("Google", "google"), ("YouTube", "youtube"), ("GitHub", "github"), ("Wikipedia", "wikipedia")]:
            btn = QPushButton(f"Open {label}")
            btn.clicked.connect(lambda checked=False, t=target: self._open_site(t))
            quick_row.addWidget(btn)
        web_layout.addLayout(quick_row)

        url_row = QHBoxLayout()
        self.custom_url_input = QLineEdit()
        self.custom_url_input.setPlaceholderText("Enter website URL (e.g., https://docs.python.org)...")
        self.custom_url_input.returnPressed.connect(lambda: self._open_site(self.custom_url_input.text()))
        url_row.addWidget(self.custom_url_input, stretch=1)
        open_url_btn = QPushButton("Open URL")
        open_url_btn.setObjectName("PrimaryButton")
        open_url_btn.clicked.connect(lambda: self._open_site(self.custom_url_input.text()))
        url_row.addWidget(open_url_btn)
        web_layout.addLayout(url_row)
        layout.addWidget(web_card)

        # Confirmed Screenshot Card
        shot_card = GlassCard()
        shot_layout = QHBoxLayout(shot_card)
        shot_layout.setContentsMargins(12, 12, 12, 12)
        shot_lbl = QLabel("Capture Desktop Screenshot (requires confirmation before saving)")
        shot_layout.addWidget(shot_lbl, stretch=1)
        shot_btn = QPushButton("Take Screenshot")
        shot_btn.setObjectName("PrimaryButton")
        shot_btn.clicked.connect(self._take_screenshot)
        shot_layout.addWidget(shot_btn)
        layout.addWidget(shot_card)

        layout.addStretch()
        return tab

    def _launch_app(self, key: str) -> None:
        res = self.assistant.app_launcher.launch(key)
        self._set_status(res.message)

    def _open_site(self, target: str) -> None:
        res = self.assistant.browser.open_website(target)
        self._set_status(res.message)

    def _take_screenshot(self) -> None:
        confirm_needed = bool(self.assistant.config.get("confirm_consequential_actions", True))
        if confirm_needed:
            ok = ask_action_confirmation(
                self,
                "Confirm Screenshot",
                "Capture a screenshot of your screen and save it to Pictures/JARVIS_Screenshots?",
            )
            if not ok:
                self._set_status("Screenshot cancelled by user.")
                return
        res = self.assistant.screenshot_manager.take_screenshot(confirmed=True)
        self._set_status(res.message)

    # ------------------------------------------------------------------
    # Tab 2: Internet Search & Wikipedia
    # ------------------------------------------------------------------
    def _build_search_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        bar = QHBoxLayout()
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search the web or Wikipedia...")
        self.search_input.returnPressed.connect(lambda: self._run_search("web"))
        bar.addWidget(self.search_input, stretch=1)

        self.web_search_btn = QPushButton("Search Web")
        self.web_search_btn.setObjectName("PrimaryButton")
        self.web_search_btn.clicked.connect(lambda: self._run_search("web"))
        bar.addWidget(self.web_search_btn)

        self.wiki_search_btn = QPushButton("Wikipedia")
        self.wiki_search_btn.clicked.connect(lambda: self._run_search("wiki"))
        bar.addWidget(self.wiki_search_btn)

        google_btn = QPushButton("Open in Google")
        google_btn.clicked.connect(
            lambda: self._set_status(self.assistant.browser.open_google_search(self.search_input.text()).message)
        )
        bar.addWidget(google_btn)
        layout.addLayout(bar)

        self.search_results_view = QTextBrowser()
        self.search_results_view.setOpenExternalLinks(True)
        self.search_results_view.setHtml(
            "<p style='color:#7FA3C7;'>Enter a query above to search live web sources or Wikipedia. Links can be clicked directly.</p>"
        )
        layout.addWidget(self.search_results_view, stretch=1)
        return tab

    def _run_search(self, mode: str) -> None:
        query = self.search_input.text().strip()
        if not query:
            return
        self.web_search_btn.setEnabled(False)
        self.wiki_search_btn.setEnabled(False)
        self.search_results_view.setHtml(f"<p style='color:#00E5FF;'>Searching for '{html.escape(query)}'...</p>")

        self._search_worker = SearchWorker(self.assistant, query, mode)
        self._search_worker.finished_result.connect(self._on_search_complete)
        self._search_worker.start()

    def _on_search_complete(self, res: Any, mode: str) -> None:
        self.web_search_btn.setEnabled(True)
        self.wiki_search_btn.setEnabled(True)
        self._set_status(f"Search completed ({mode}).")

        if mode == "wiki":
            data = res.data or {}
            if res.success and data:
                url = html.escape(data.get("url", ""))
                title = html.escape(data.get("title", "Wikipedia"))
                summary = html.escape(data.get("summary", ""))
                self.search_results_view.setHtml(
                    f"<h3 style='color:#00E5FF;'>{title}</h3>"
                    f"<p style='color:#EAF6FF;'>{summary}</p>"
                    f"<p>Source: <a href='{url}' style='color:#38BDF8;'>{url}</a></p>"
                )
            else:
                self.search_results_view.setHtml(f"<p style='color:#FFB74D;'>{html.escape(res.message)}</p>")
            return

        # Web search rendering with clickable source links
        data = res.data or {}
        items = data.get("results") or []
        fallback_url = html.escape(data.get("fallback_url", "https://www.google.com"))
        if not items:
            self.search_results_view.setHtml(
                f"<p style='color:#FFB74D;'>{html.escape(res.message)}</p>"
                f"<p>Fallback: <a href='{fallback_url}' style='color:#38BDF8;'>Open Google Search in Browser</a></p>"
            )
            return

        blocks = [f"<h3 style='color:#00E5FF;'>Results for: {html.escape(data.get('query', ''))}</h3>"]
        for item in items:
            t = html.escape(item.get("title", "Untitled"))
            u = html.escape(item.get("url", ""))
            s = html.escape(item.get("snippet", ""))
            blocks.append(
                f"<div style='margin-bottom:12px;'>"
                f"<div style='font-weight:bold; color:#EAF6FF;'>{t}</div>"
                f"<div style='color:#B8D4EE;'>{s}</div>"
                f"<div><a href='{u}' style='color:#38BDF8;'>{u}</a></div>"
                f"</div>"
            )
        blocks.append(f"<p><a href='{fallback_url}' style='color:#7CE8FF;'>Open full query in Google Browser</a></p>")
        self.search_results_view.setHtml("".join(blocks))

    # ------------------------------------------------------------------
    # Tab 3: Safe File Manager
    # ------------------------------------------------------------------
    def _build_files_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        folder_row = QHBoxLayout()
        self.folder_input = QLineEdit(str(Path.home() / "Documents"))
        folder_row.addWidget(self.folder_input, stretch=1)

        browse_btn = QPushButton("Browse")
        browse_btn.clicked.connect(self._browse_folder)
        folder_row.addWidget(browse_btn)

        list_btn = QPushButton("List Files")
        list_btn.setObjectName("PrimaryButton")
        list_btn.clicked.connect(self._list_folder)
        folder_row.addWidget(list_btn)

        open_exp_btn = QPushButton("Open Folder")
        open_exp_btn.clicked.connect(
            lambda: self._set_status(self.assistant.file_manager.open_folder(self.folder_input.text()).message)
        )
        folder_row.addWidget(open_exp_btn)
        layout.addLayout(folder_row)

        search_row = QHBoxLayout()
        self.file_query_input = QLineEdit()
        self.file_query_input.setPlaceholderText("Search filename inside selected folder...")
        self.file_query_input.returnPressed.connect(self._search_files)
        search_row.addWidget(self.file_query_input, stretch=1)

        search_btn = QPushButton("Search Files")
        search_btn.clicked.connect(self._search_files)
        search_row.addWidget(search_btn)

        open_file_btn = QPushButton("Open Selected")
        open_file_btn.clicked.connect(self._open_selected_file)
        search_row.addWidget(open_file_btn)

        del_file_btn = QPushButton("Delete Selected")
        del_file_btn.setObjectName("DangerButton")
        del_file_btn.clicked.connect(self._delete_selected_file)
        search_row.addWidget(del_file_btn)
        layout.addLayout(search_row)

        self.files_list = QListWidget()
        self.files_list.itemDoubleClicked.connect(lambda _item: self._open_selected_file())
        layout.addWidget(self.files_list, stretch=1)
        return tab

    def _browse_folder(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Select Folder", self.folder_input.text())
        if chosen:
            self.folder_input.setText(chosen)
            self._list_folder()

    def _populate_file_list(self, entries: list[dict[str, Any]]) -> None:
        self.files_list.clear()
        for entry in entries:
            tag = "[DIR]" if entry["is_dir"] else f"{entry['size_bytes']} B"
            item = QListWidgetItem(f"{entry['name']}   ({tag} • {entry['modified']})")
            item.setData(Qt.ItemDataRole.UserRole, entry)
            self.files_list.addItem(item)

    def _list_folder(self) -> None:
        res = self.assistant.file_manager.list_files(self.folder_input.text())
        self._set_status(res.message.splitlines()[0] if res.message else "Listed files.")
        if res.success and res.data:
            self._populate_file_list(res.data.get("entries", []))

    def _search_files(self) -> None:
        res = self.assistant.file_manager.search_files(
            self.folder_input.text(), self.file_query_input.text()
        )
        self._set_status(res.message.splitlines()[0] if res.message else "File search finished.")
        if res.success and res.data:
            self._populate_file_list(res.data.get("entries", []))

    def _open_selected_file(self) -> None:
        item = self.files_list.currentItem()
        if item is None:
            return
        entry = item.data(Qt.ItemDataRole.UserRole)
        if entry["is_dir"]:
            self.folder_input.setText(entry["path"])
            self._list_folder()
            return
        res = self.assistant.file_manager.open_file(entry["path"], confirmed_executable=False)
        if not res.success and isinstance(res.data, dict) and res.data.get("requires_confirmation"):
            if ask_action_confirmation(self, "Confirm Executable", f"Open executable/script '{entry['name']}'?"):
                res = self.assistant.file_manager.open_file(entry["path"], confirmed_executable=True)
        self._set_status(res.message)

    def _delete_selected_file(self) -> None:
        item = self.files_list.currentItem()
        if item is None:
            return
        entry = item.data(Qt.ItemDataRole.UserRole)
        if entry["is_dir"]:
            self._set_status("Directory deletion is disabled here for safety.")
            return
        if not ask_action_confirmation(
            self,
            "Confirm File Deletion",
            f"Permanently delete '{entry['path']}'?",
        ):
            self._set_status("File deletion cancelled.")
            return
        res = self.assistant.file_manager.delete_file(entry["path"], confirmed=True)
        self._set_status(res.message)
        if res.success:
            self._list_folder()

    # ------------------------------------------------------------------
    # Tab 4: System Diagnostics
    # ------------------------------------------------------------------
    def _build_diagnostics_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        top = QHBoxLayout()
        top.addWidget(QLabel("Live System Diagnostics"))
        top.addStretch()
        refresh_btn = QPushButton("Refresh Telemetry")
        refresh_btn.clicked.connect(self.refresh_diagnostics)
        top.addWidget(refresh_btn)
        layout.addLayout(top)

        self.diag_text = QTextEdit()
        self.diag_text.setReadOnly(True)
        layout.addWidget(self.diag_text, stretch=1)
        return tab

    def refresh_diagnostics(self) -> None:
        res = self.assistant.system_info.get_system_info_result()
        self.diag_text.setPlainText(res.message)


class RemindersProductivityWidget(QWidget):
    """Personal productivity hub: Reminders, To-Do Tasks, Notes, and Calculator."""

    def __init__(self, assistant: JarvisAssistant, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.assistant = assistant

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(10)

        root.addWidget(
            SectionHeader(
                "Personal Productivity Suite",
                "Manage scheduled SQLite reminders, to-do tasks, notes, and quick calculations.",
            )
        )

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_reminders_tab(), "Reminders")
        self.tabs.addTab(self._build_tasks_tab(), "To-Do List")
        self.tabs.addTab(self._build_notes_tab(), "Notes")
        self.tabs.addTab(self._build_calc_tab(), "Calculator")
        root.addWidget(self.tabs, stretch=1)

        self.refresh_all()

    # ------------------------------------------------------------------
    # Reminders
    # ------------------------------------------------------------------
    def _build_reminders_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(10)

        form = QHBoxLayout()
        self.rem_title = QLineEdit()
        self.rem_title.setPlaceholderText("Reminder title (e.g., Stand up & stretch)...")
        form.addWidget(self.rem_title, stretch=2)

        self.rem_when = QLineEdit()
        self.rem_when.setPlaceholderText("When (e.g., 'in 10 minutes', 'at 6:30 pm', 'tomorrow at 9:00 am')")
        form.addWidget(self.rem_when, stretch=2)

        add_btn = QPushButton("Add Reminder")
        add_btn.setObjectName("PrimaryButton")
        add_btn.clicked.connect(self._add_reminder)
        form.addWidget(add_btn)
        layout.addLayout(form)

        self.rem_list = QListWidget()
        layout.addWidget(self.rem_list, stretch=1)

        actions = QHBoxLayout()
        done_btn = QPushButton("Mark Completed")
        done_btn.clicked.connect(self._complete_reminder)
        del_btn = QPushButton("Delete Selected")
        del_btn.setObjectName("DangerButton")
        del_btn.clicked.connect(self._delete_reminder)
        actions.addStretch()
        actions.addWidget(done_btn)
        actions.addWidget(del_btn)
        layout.addLayout(actions)
        return tab

    def _add_reminder(self) -> None:
        title = self.rem_title.text().strip()
        if not title:
            return
        when = self.rem_when.text().strip() or "in 10 minutes"
        self.assistant.reminder_manager.create_reminder(title=title, when_text=when)
        self.rem_title.clear()
        self.rem_when.clear()
        self.refresh_reminders()

    def _complete_reminder(self) -> None:
        item = self.rem_list.currentItem()
        if item is None:
            return
        self.assistant.reminder_manager.complete_reminder(int(item.data(Qt.ItemDataRole.UserRole)), True)
        self.refresh_reminders()

    def _delete_reminder(self) -> None:
        item = self.rem_list.currentItem()
        if item is None:
            return
        self.assistant.reminder_manager.delete_reminder(int(item.data(Qt.ItemDataRole.UserRole)))
        self.refresh_reminders()

    def refresh_reminders(self) -> None:
        rows = self.assistant.reminder_manager.list_reminders(include_completed=True)
        self.rem_list.clear()
        for r in rows:
            status = "[DONE]" if r["is_completed"] else "[ACTIVE]"
            when = str(r["remind_at"])[:19].replace("T", " ")
            item = QListWidgetItem(f"{status} {r['title']}  —  {when}")
            item.setData(Qt.ItemDataRole.UserRole, int(r["id"]))
            self.rem_list.addItem(item)

    # ------------------------------------------------------------------
    # To-Do Tasks
    # ------------------------------------------------------------------
    def _build_tasks_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(10)

        form = QHBoxLayout()
        self.task_input = QLineEdit()
        self.task_input.setPlaceholderText("New to-do task...")
        self.task_input.returnPressed.connect(self._add_task)
        form.addWidget(self.task_input, stretch=1)

        self.task_priority = QComboBox()
        self.task_priority.addItems(["normal", "high", "low"])
        form.addWidget(self.task_priority)

        add_btn = QPushButton("Add Task")
        add_btn.setObjectName("PrimaryButton")
        add_btn.clicked.connect(self._add_task)
        form.addWidget(add_btn)
        layout.addLayout(form)

        self.task_list = QListWidget()
        layout.addWidget(self.task_list, stretch=1)

        actions = QHBoxLayout()
        toggle_btn = QPushButton("Toggle Done / Pending")
        toggle_btn.clicked.connect(self._toggle_task)
        del_btn = QPushButton("Delete Selected")
        del_btn.setObjectName("DangerButton")
        del_btn.clicked.connect(self._delete_task)
        actions.addStretch()
        actions.addWidget(toggle_btn)
        actions.addWidget(del_btn)
        layout.addLayout(actions)
        return tab

    def _add_task(self) -> None:
        title = self.task_input.text().strip()
        if not title:
            return
        self.assistant.db.add_task(title=title, priority=self.task_priority.currentText())
        self.task_input.clear()
        self.refresh_tasks()

    def _toggle_task(self) -> None:
        item = self.task_list.currentItem()
        if item is None:
            return
        row = item.data(Qt.ItemDataRole.UserRole)
        new_status = "pending" if row["status"] == "completed" else "completed"
        self.assistant.db.set_task_status(int(row["id"]), new_status)
        self.refresh_tasks()

    def _delete_task(self) -> None:
        item = self.task_list.currentItem()
        if item is None:
            return
        row = item.data(Qt.ItemDataRole.UserRole)
        self.assistant.db.delete_task(int(row["id"]))
        self.refresh_tasks()

    def refresh_tasks(self) -> None:
        rows = self.assistant.db.get_tasks()
        self.task_list.clear()
        for t in rows:
            mark = "✓" if t["status"] == "completed" else "○"
            item = QListWidgetItem(f"{mark} [{t['priority'].upper()}] {t['title']}")
            item.setData(Qt.ItemDataRole.UserRole, t)
            self.task_list.addItem(item)

    # ------------------------------------------------------------------
    # Personal Notes
    # ------------------------------------------------------------------
    def _build_notes_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(10)

        top = QHBoxLayout()
        self.note_title_input = QLineEdit()
        self.note_title_input.setPlaceholderText("Note title...")
        top.addWidget(self.note_title_input, stretch=1)

        new_btn = QPushButton("New")
        new_btn.clicked.connect(self._new_note)
        save_btn = QPushButton("Save Note")
        save_btn.setObjectName("PrimaryButton")
        save_btn.clicked.connect(self._save_note)
        del_btn = QPushButton("Delete")
        del_btn.setObjectName("DangerButton")
        del_btn.clicked.connect(self._delete_note)
        top.addWidget(new_btn)
        top.addWidget(save_btn)
        top.addWidget(del_btn)
        layout.addLayout(top)

        body = QHBoxLayout()
        self.notes_list = QListWidget()
        self.notes_list.currentItemChanged.connect(self._on_note_selected)
        self.note_editor = QTextEdit()
        self.note_editor.setPlaceholderText("Write your note here...")
        body.addWidget(self.notes_list, stretch=1)
        body.addWidget(self.note_editor, stretch=2)
        layout.addLayout(body, stretch=1)
        self._current_note_id: int | None = None
        return tab

    def _new_note(self) -> None:
        self._current_note_id = None
        self.note_title_input.clear()
        self.note_editor.clear()

    def _save_note(self) -> None:
        title = self.note_title_input.text().strip() or "Untitled Note"
        content = self.note_editor.toPlainText()
        if self._current_note_id is None:
            self._current_note_id = self.assistant.db.add_note(title, content)
        else:
            self.assistant.db.update_note(self._current_note_id, title, content)
        self.refresh_notes()

    def _delete_note(self) -> None:
        if self._current_note_id is None:
            return
        self.assistant.db.delete_note(self._current_note_id)
        self._new_note()
        self.refresh_notes()

    def _on_note_selected(self, item: QListWidgetItem | None, _prev: QListWidgetItem | None) -> None:
        if item is None:
            return
        note = item.data(Qt.ItemDataRole.UserRole)
        self._current_note_id = int(note["id"])
        self.note_title_input.setText(note["title"])
        self.note_editor.setPlainText(note["content"])

    def refresh_notes(self) -> None:
        rows = self.assistant.db.get_notes()
        self.notes_list.clear()
        for n in rows:
            item = QListWidgetItem(n["title"])
            item.setData(Qt.ItemDataRole.UserRole, n)
            self.notes_list.addItem(item)

    # ------------------------------------------------------------------
    # Built-in Safe Calculator
    # ------------------------------------------------------------------
    def _build_calc_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(10)

        row = QHBoxLayout()
        self.calc_input = QLineEdit()
        self.calc_input.setPlaceholderText("Enter arithmetic expression (e.g., (25 * 4) + 18 / 3)...")
        self.calc_input.returnPressed.connect(self._evaluate_calc)
        row.addWidget(self.calc_input, stretch=1)

        eval_btn = QPushButton("Calculate")
        eval_btn.setObjectName("PrimaryButton")
        eval_btn.clicked.connect(self._evaluate_calc)
        row.addWidget(eval_btn)
        layout.addLayout(row)

        self.calc_result_label = QLabel("Result: —")
        self.calc_result_label.setStyleSheet("font-size: 18px; font-weight: 700; color: #00E5FF;")
        layout.addWidget(self.calc_result_label)

        self.calc_history = QListWidget()
        layout.addWidget(self.calc_history, stretch=1)
        return tab

    def _evaluate_calc(self) -> None:
        expr = self.calc_input.text().strip()
        if not expr:
            return
        try:
            val = safe_calculate(expr)
            formatted = int(val) if val.is_integer() else round(val, 6)
            self.calc_result_label.setText(f"Result: {formatted}")
            self.calc_history.insertItem(0, f"{expr} = {formatted}")
        except Exception as exc:
            self.calc_result_label.setText(f"Error: {exc}")

    def refresh_all(self) -> None:
        self.refresh_reminders()
        self.refresh_tasks()
        self.refresh_notes()
