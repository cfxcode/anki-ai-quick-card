from __future__ import annotations

import datetime
import json
import os
from typing import Any

from aqt import mw
from aqt.qt import (
    QAbstractItemView,
    QDesktopServices,
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    Qt,
    QUrl,
    QVBoxLayout,
    QWidget,
)

MAX_LOG_ENTRIES = 100


def get_log_dir() -> str:
    addon_dir = os.path.dirname(os.path.abspath(__file__))
    log_dir = os.path.join(addon_dir, "user_files", "logs")
    os.makedirs(log_dir, exist_ok=True)
    return log_dir


def get_log_file_path() -> str:
    return os.path.join(get_log_dir(), "history.jsonl")


def append_log(entry: dict[str, Any]) -> None:
    """Append a generation record to local JSONL log (never stores API keys)."""
    try:
        record = {
            "timestamp": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            **entry,
        }
        path = get_log_file_path()
        lines: list[str] = []
        if os.path.exists(path):
            with open(path, encoding="utf-8", errors="replace") as f:
                lines = [ln.rstrip("\n") for ln in f if ln.strip()]
        lines.append(json.dumps(record, ensure_ascii=False))
        if len(lines) > MAX_LOG_ENTRIES:
            lines = lines[-MAX_LOG_ENTRIES:]
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    except Exception:
        # Logging must never break card generation
        pass


def load_logs() -> list[dict[str, Any]]:
    path = get_log_file_path()
    if not os.path.exists(path):
        return []
    records: list[dict[str, Any]] = []
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                    if isinstance(obj, dict):
                        records.append(obj)
                except Exception:
                    continue
    except Exception:
        return []
    records.reverse()  # newest first
    return records


def clear_logs() -> None:
    path = get_log_file_path()
    if os.path.exists(path):
        os.remove(path)


class LogViewerDialog(QDialog):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent or mw)
        self.setWindowTitle("AI 智能制卡 — 生成日志")
        self.resize(920, 620)
        self._records: list[dict[str, Any]] = []
        self._build_ui()
        self._reload()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)

        top = QHBoxLayout()
        self.info_label = QLabel("")
        top.addWidget(self.info_label)
        top.addStretch()

        refresh_btn = QPushButton("刷新")
        refresh_btn.clicked.connect(self._reload)
        open_dir_btn = QPushButton("打开日志目录")
        open_dir_btn.clicked.connect(self._open_log_dir)
        clear_btn = QPushButton("清空日志")
        clear_btn.clicked.connect(self._on_clear)
        top.addWidget(refresh_btn)
        top.addWidget(open_dir_btn)
        top.addWidget(clear_btn)
        root.addLayout(top)

        split = QSplitter(Qt.Orientation.Horizontal)

        self.record_list = QListWidget()
        self.record_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.record_list.currentRowChanged.connect(self._on_select)
        split.addWidget(self.record_list)

        self.detail_view = QPlainTextEdit()
        self.detail_view.setReadOnly(True)
        split.addWidget(self.detail_view)
        split.setSizes([310, 590])
        root.addWidget(split, 1)

        footer = QHBoxLayout()
        footer.addStretch()
        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(self.close)
        footer.addWidget(close_btn)
        root.addLayout(footer)

    def _reload(self) -> None:
        self._records = load_logs()
        self.record_list.clear()
        self.detail_view.clear()
        self.info_label.setText(f"共 {len(self._records)} 条本地生成记录（最多保留最近 {MAX_LOG_ENTRIES} 条）")

        status_icon = {"ok": "✅", "empty": "ℹ️", "error": "❌"}
        for rec in self._records:
            ts = str(rec.get("timestamp") or "")
            st = str(rec.get("status") or "")
            icon = status_icon.get(st, "•")
            model = str(rec.get("model") or "")
            cnt = len(rec.get("cards") or [])
            snippet = str(rec.get("user_text") or "").replace("\n", " ").strip()
            if len(snippet) > 26:
                snippet = snippet[:26] + "…"
            if not snippet and rec.get("image_count"):
                snippet = f"[{rec.get('image_count')} 张图片]"
            label = f"{icon} {ts} | {model} ({cnt}张)\n   {snippet}"
            self.record_list.addItem(QListWidgetItem(label))

        if self._records:
            self.record_list.setCurrentRow(0)
        else:
            self.detail_view.setPlainText("暂无生成日志。使用 AI 解析/生成卡片后会自动记录在这里。")

    def _on_select(self, row: int) -> None:
        if row < 0 or row >= len(self._records):
            self.detail_view.clear()
            return
        rec = self._records[row]
        lines = [
            f"时间：{rec.get('timestamp', '')}",
            f"状态：{rec.get('status', '')}",
            f"模型：{rec.get('model', '')} ({rec.get('protocol', '')})",
            f"模式：{rec.get('mode', '')} | 默认牌组：{rec.get('target_deck', '')} | 附加标签：{rec.get('extra_tags', [])}",
        ]
        if rec.get("image_count"):
            lines.append(f"附带图片：{rec.get('image_count')} 张 ({', '.join(rec.get('image_names') or [])})")
        if rec.get("error"):
            lines.append(f"\n=== 错误信息 ===\n{rec.get('error')}")
        lines.append(f"\n=== 用户输入 ===\n{rec.get('user_text', '')}")
        if rec.get("raw_response"):
            lines.append(f"\n=== 模型原始返回 ===\n{rec.get('raw_response', '')}")
        cards = rec.get("cards") or []
        if cards:
            lines.append(f"\n=== 解析结果（{len(cards)} 张）===")
            for idx, c in enumerate(cards, 1):
                lines.append(
                    f"[{idx}] ({c.get('notetype')}) deck={c.get('deck')!r} tags={c.get('tags')}\n"
                    f"  正面/文字: {c.get('front')}\n"
                    f"  背面/额外: {c.get('back')}"
                )
        self.detail_view.setPlainText("\n".join(lines))

    def _open_log_dir(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(get_log_dir()))

    def _on_clear(self) -> None:
        ans = QMessageBox.question(self, "确认清空", "确定要清空全部本地生成日志吗？")
        if ans == QMessageBox.StandardButton.Yes:
            clear_logs()
            self._reload()
