from __future__ import annotations

import os
import re
from typing import Any

from aqt import mw
from aqt.qt import (
    QAbstractItemView,
    QBuffer,
    QByteArray,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QIcon,
    QImage,
    QIODevice,
    QKeySequence,
    QLabel,
    QLineEdit,
    QListView,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QMimeData,
    QPixmap,
    QPlainTextEdit,
    QPushButton,
    QShortcut,
    QSize,
    QSplitter,
    Qt,
    QThread,
    QVBoxLayout,
    QWidget,
    pyqtSignal,
)
from aqt.utils import tooltip

from .card_importer import (
    has_unhinted_cloze,
    has_valid_cloze,
    import_cards_to_collection,
    split_and_clean_tags,
)
from .config_store import get_config
from .history_log import LogViewerDialog
from .llm_client import CardDraft, ImageAttachment, generate_cards, is_known_text_only_model
from .settings_dialog import SettingsDialog

AUTO_DECK_SENTINEL = "__AUTO__"
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}
MAX_IMAGE_EDGE = 2048


def _encode_qimage(qimg: QImage, name: str) -> ImageAttachment | None:
    if qimg.isNull():
        return None
    w, h = qimg.width(), qimg.height()
    if max(w, h) > MAX_IMAGE_EDGE:
        qimg = qimg.scaled(
            MAX_IMAGE_EDGE,
            MAX_IMAGE_EDGE,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )

    # Try PNG first (best for screenshots with sharp text)
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    qimg.save(buf, "PNG")
    buf.close()
    raw_png = bytes(ba)

    # If PNG is quite large (> 900 KB), re-encode as high-quality JPEG to keep API payload fast
    if len(raw_png) > 900 * 1024:
        ba_jpg = QByteArray()
        buf_jpg = QBuffer(ba_jpg)
        buf_jpg.open(QIODevice.OpenModeFlag.WriteOnly)
        qimg.save(buf_jpg, "JPEG", 88)
        buf_jpg.close()
        raw_jpg = bytes(ba_jpg)
        if raw_jpg and len(raw_jpg) < len(raw_png):
            return ImageAttachment(name=name, mime_type="image/jpeg", data=raw_jpg)

    return ImageAttachment(name=name, mime_type="image/png", data=raw_png)


def _load_image_from_path(path: str) -> ImageAttachment | None:
    qimg = QImage(path)
    if qimg.isNull():
        return None
    return _encode_qimage(qimg, os.path.basename(path))


class _PasteableTextEdit(QPlainTextEdit):
    """QPlainTextEdit that intercepts pasted/dropped images and forwards them."""

    images_added = pyqtSignal(list)  # list[ImageAttachment]

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self._paste_counter = 0

    def canInsertFromMimeData(self, source: QMimeData) -> bool:
        if source.hasImage():
            return True
        if source.hasUrls():
            for url in source.urls():
                if url.isLocalFile():
                    ext = os.path.splitext(url.toLocalFile())[1].lower()
                    if ext in IMAGE_EXTS:
                        return True
        return super().canInsertFromMimeData(source)

    def insertFromMimeData(self, source: QMimeData) -> None:
        collected: list[ImageAttachment] = []

        if source.hasUrls():
            non_image_urls = []
            for url in source.urls():
                if url.isLocalFile():
                    fpath = url.toLocalFile()
                    ext = os.path.splitext(fpath)[1].lower()
                    if ext in IMAGE_EXTS:
                        att = _load_image_from_path(fpath)
                        if att is not None:
                            collected.append(att)
                            continue
                non_image_urls.append(url)
            if collected:
                self.images_added.emit(collected)
                if not non_image_urls and not source.hasText():
                    return

        if not collected and source.hasImage():
            img_data = source.imageData()
            qimg: QImage | None = None
            if isinstance(img_data, QImage):
                qimg = img_data
            elif isinstance(img_data, QPixmap):
                qimg = img_data.toImage()
            if qimg is not None and not qimg.isNull():
                self._paste_counter += 1
                att = _encode_qimage(qimg, f"截图_{self._paste_counter}.png")
                if att is not None:
                    self.images_added.emit([att])
                    return

        super().insertFromMimeData(source)


class _GenerateWorker(QThread):
    succeeded = pyqtSignal(list)
    failed = pyqtSignal(str)

    def __init__(
        self,
        cfg: dict[str, Any],
        user_text: str,
        images: list[ImageAttachment],
        mode: str,
        target_deck: str,
        extra_tags: list[str],
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._cfg = cfg
        self._user_text = user_text
        self._images = list(images)
        self._mode = mode
        self._target_deck = target_deck
        self._extra_tags = extra_tags

    def run(self) -> None:
        try:
            drafts = generate_cards(
                self._cfg,
                self._user_text,
                images=self._images,
                mode=self._mode,
                target_deck=self._target_deck,
                extra_tags=self._extra_tags,
            )
            self.succeeded.emit(drafts)
        except Exception as exc:
            self.failed.emit(str(exc))


class MainCardDialog(QDialog):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent or mw)
        self.setWindowTitle("AI 智能制卡 (AI Quick Card)")
        self.resize(980, 760)
        self._drafts: list[CardDraft] = []
        self._images: list[ImageAttachment] = []
        self._current_index: int = -1
        self._updating_editor: bool = False
        self._worker: _GenerateWorker | None = None
        self._build_ui()
        self._load_defaults()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)

        # Top control bar
        top_bar = QHBoxLayout()
        top_bar.addWidget(QLabel("默认牌组："))
        self.deck_combo = QComboBox()
        self.deck_combo.setMinimumWidth(160)
        self.deck_combo.setToolTip(
            "单张卡片未单独指定牌组时默认写入此处；若卡片已指定子牌组（如 English::Grammar），将优先写入并自动创建。"
        )
        self._populate_decks()
        top_bar.addWidget(self.deck_combo)

        top_bar.addSpacing(8)
        top_bar.addWidget(QLabel("附加标签："))
        self.tags_edit = QLineEdit()
        self.tags_edit.setPlaceholderText("空格分隔，如：口语")
        self.tags_edit.setMinimumWidth(130)
        self.tags_edit.setMaximumWidth(240)
        top_bar.addWidget(self.tags_edit)

        top_bar.addSpacing(8)
        top_bar.addWidget(QLabel("模式："))
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("自动判断", "auto")
        self.mode_combo.addItem("仅忠实解析", "parse")
        self.mode_combo.addItem("从素材提炼", "generate")
        top_bar.addWidget(self.mode_combo)

        top_bar.addStretch()
        self.model_info_label = QLabel("")
        top_bar.addWidget(self.model_info_label)

        self.logs_btn = QPushButton("📋 日志")
        self.logs_btn.setToolTip("查看本地 AI 生成历史与模型原始输出")
        self.logs_btn.clicked.connect(self._open_logs)
        top_bar.addWidget(self.logs_btn)

        self.settings_btn = QPushButton("⚙️ 模型设置")
        self.settings_btn.clicked.connect(self._open_settings)
        top_bar.addWidget(self.settings_btn)
        root.addLayout(top_bar)

        # Main vertical splitter: Input (top) + Preview/Edit (bottom)
        vsplit = QSplitter(Qt.Orientation.Vertical)

        # --- Top panel: Input + Image attachments ---
        input_widget = QWidget()
        input_layout = QVBoxLayout(input_widget)
        input_layout.setContentsMargins(0, 4, 0, 4)

        self.input_edit = _PasteableTextEdit()
        self.input_edit.setPlaceholderText(
            "直接输入/粘贴文字，或直接 Cmd+V 粘贴截图 / 拖入图片（支持图文结合，如粘贴截图后写“把图里的生词做成填空卡”）…\n"
            "按 Cmd+Enter（或点击下方按钮）调用大模型解析并生成卡片预览。"
        )
        self.input_edit.images_added.connect(self._append_images)
        input_layout.addWidget(self.input_edit)

        # Collapsible image attachment strip (visible only when images are attached)
        self.image_strip = QWidget()
        strip_layout = QVBoxLayout(self.image_strip)
        strip_layout.setContentsMargins(0, 2, 0, 2)

        strip_header = QHBoxLayout()
        self.image_count_label = QLabel("已附图片（0 张）")
        self.attach_to_card_check = QCheckBox("将图片一并附在卡片背面")
        self.attach_to_card_check.setToolTip("勾选后会将所附图片写入 Anki 媒体库并显示在生成卡片的背面")
        rm_img_btn = QPushButton("移除选中图")
        rm_img_btn.clicked.connect(self._remove_selected_image)
        clr_img_btn = QPushButton("清空图片")
        clr_img_btn.clicked.connect(self._clear_images)
        strip_header.addWidget(self.image_count_label)
        strip_header.addSpacing(12)
        strip_header.addWidget(self.attach_to_card_check)
        strip_header.addStretch()
        strip_header.addWidget(rm_img_btn)
        strip_header.addWidget(clr_img_btn)
        strip_layout.addLayout(strip_header)

        self.image_list = QListWidget()
        self.image_list.setViewMode(QListView.ViewMode.IconMode)
        self.image_list.setFlow(QListView.Flow.LeftToRight)
        self.image_list.setWrapping(False)
        self.image_list.setResizeMode(QListView.ResizeMode.Adjust)
        self.image_list.setIconSize(QSize(64, 64))
        self.image_list.setFixedHeight(92)
        self.image_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        strip_layout.addWidget(self.image_list)

        self.image_strip.setVisible(False)
        input_layout.addWidget(self.image_strip)

        action_row = QHBoxLayout()
        self.generate_btn = QPushButton("✨ AI 解析 / 生成卡片 (Cmd+Enter)")
        self.generate_btn.clicked.connect(self._on_generate_clicked)
        self.add_img_btn = QPushButton("🖼️ 添加图片")
        self.add_img_btn.setToolTip("选择本地图片（也可以直接在上方输入框按 Cmd+V 粘贴截图或拖入图片）")
        self.add_img_btn.clicked.connect(self._on_pick_images)
        self.clear_btn = QPushButton("清空全部")
        self.clear_btn.clicked.connect(self._on_clear_input_all)
        self.status_label = QLabel("")
        action_row.addWidget(self.generate_btn)
        action_row.addWidget(self.add_img_btn)
        action_row.addWidget(self.clear_btn)
        action_row.addSpacing(12)
        action_row.addWidget(self.status_label, 1)
        input_layout.addLayout(action_row)

        vsplit.addWidget(input_widget)

        # --- Bottom panel: Card list + Card editor ---
        preview_widget = QWidget()
        preview_layout = QVBoxLayout(preview_widget)
        preview_layout.setContentsMargins(0, 4, 0, 0)

        hsplit = QSplitter(Qt.Orientation.Horizontal)

        # Left: list of generated cards
        left_widget = QWidget()
        left_layout = QVBoxLayout(left_widget)
        left_layout.setContentsMargins(0, 0, 4, 0)

        list_header = QHBoxLayout()
        self.list_title_label = QLabel("待添加卡片（0 张）")
        list_header.addWidget(self.list_title_label)
        list_header.addStretch()
        sel_all_btn = QPushButton("全选")
        sel_all_btn.setFixedWidth(52)
        sel_all_btn.clicked.connect(lambda: self._set_all_selected(True))
        sel_none_btn = QPushButton("全不选")
        sel_none_btn.setFixedWidth(60)
        sel_none_btn.clicked.connect(lambda: self._set_all_selected(False))
        del_btn = QPushButton("删除")
        del_btn.setFixedWidth(52)
        del_btn.clicked.connect(self._delete_current_card)
        list_header.addWidget(sel_all_btn)
        list_header.addWidget(sel_none_btn)
        list_header.addWidget(del_btn)
        left_layout.addLayout(list_header)

        self.card_list = QListWidget()
        self.card_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.card_list.currentRowChanged.connect(self._on_card_selected)
        self.card_list.itemChanged.connect(self._on_item_check_changed)
        left_layout.addWidget(self.card_list)
        hsplit.addWidget(left_widget)

        # Right: card detail editor
        right_widget = QWidget()
        right_layout = QFormLayout(right_widget)
        right_layout.setContentsMargins(6, 0, 0, 0)
        right_layout.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)

        meta_row = QHBoxLayout()
        self.card_type_combo = QComboBox()
        self.card_type_combo.addItem("Basic (基础模板)", "Basic")
        self.card_type_combo.addItem("Cloze (填空模板)", "Cloze")
        self.card_type_combo.setMinimumWidth(150)
        self.card_type_combo.currentIndexChanged.connect(self._on_editor_changed)

        self.card_deck_edit = QLineEdit()
        self.card_deck_edit.setPlaceholderText("留空用上方默认牌组（支持子牌组如 English::Grammar）")
        self.card_deck_edit.textEdited.connect(self._on_editor_changed)

        meta_row.addWidget(self.card_type_combo)
        meta_row.addSpacing(10)
        meta_row.addWidget(QLabel("牌组："))
        meta_row.addWidget(self.card_deck_edit, 1)
        right_layout.addRow("模板：", meta_row)

        self.card_tags_edit = QLineEdit()
        self.card_tags_edit.setPlaceholderText("空格分隔多个标签，例如：口语 时间表达 易错")
        self.card_tags_edit.textEdited.connect(self._on_editor_changed)
        right_layout.addRow("标签：", self.card_tags_edit)

        self.front_label = QLabel("正面 (Front)：")
        self.front_edit = QPlainTextEdit()
        self.front_edit.setMinimumHeight(80)
        self.front_edit.textChanged.connect(self._on_editor_changed)
        right_layout.addRow(self.front_label, self.front_edit)

        self.back_label = QLabel("背面 (Back)：")
        self.back_edit = QPlainTextEdit()
        self.back_edit.setMinimumHeight(110)
        self.back_edit.textChanged.connect(self._on_editor_changed)
        right_layout.addRow(self.back_label, self.back_edit)

        self.card_warning_label = QLabel("")
        self.card_warning_label.setWordWrap(True)
        self.card_warning_label.setStyleSheet("color: #c77700; font-size: 12px;")
        self.card_warning_label.setVisible(False)
        right_layout.addRow("", self.card_warning_label)

        self._set_editor_enabled(False)
        hsplit.addWidget(right_widget)
        hsplit.setSizes([340, 600])

        preview_layout.addWidget(hsplit)

        # Footer buttons
        footer = QHBoxLayout()
        self.skip_dup_check = QCheckBox("跳过同模板首字段已存在的重复卡片")
        footer.addWidget(self.skip_dup_check)
        footer.addStretch()

        self.import_btn = QPushButton("✅ 添加选中卡片到 Anki (0 张)")
        self.import_btn.setEnabled(False)
        self.import_btn.clicked.connect(self._on_import_clicked)
        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(self.close)
        footer.addWidget(self.import_btn)
        footer.addWidget(close_btn)
        preview_layout.addLayout(footer)

        vsplit.addWidget(preview_widget)
        vsplit.setSizes([280, 400])
        root.addWidget(vsplit)

        # Shortcut Cmd+Return / Ctrl+Return to generate
        sc = QShortcut(QKeySequence("Ctrl+Return"), self)
        sc.activated.connect(self._on_generate_clicked)

    def _populate_decks(self) -> None:
        current_data = self.deck_combo.currentData()
        self.deck_combo.clear()
        self.deck_combo.addItem("自动（按文本指定，未指定用默认牌组）", AUTO_DECK_SENTINEL)
        if mw is not None and mw.col is not None:
            try:
                for d in mw.col.decks.all_names_and_ids():
                    self.deck_combo.addItem(d.name, d.name)
            except Exception:
                pass
        if current_data:
            idx = self.deck_combo.findData(current_data)
            if idx >= 0:
                self.deck_combo.setCurrentIndex(idx)

    def _load_defaults(self) -> None:
        cfg = get_config()
        default_deck = str(cfg.get("default_deck") or "English").strip()
        idx = self.deck_combo.findData(default_deck)
        if idx >= 0:
            self.deck_combo.setCurrentIndex(idx)
        else:
            self.deck_combo.setCurrentIndex(0)

        self.tags_edit.setText(str(cfg.get("default_tags") or ""))
        midx = self.mode_combo.findData(str(cfg.get("default_mode") or "auto"))
        if midx >= 0:
            self.mode_combo.setCurrentIndex(midx)
        self.skip_dup_check.setChecked(bool(cfg.get("skip_duplicates", True)))
        self._refresh_model_badge(cfg)

    def _refresh_model_badge(self, cfg: dict[str, Any] | None = None) -> None:
        c = cfg or get_config()
        model = str(c.get("model") or "").strip()
        has_key = bool(str(c.get("api_key") or "").strip())
        base = str(c.get("base_url") or "")
        is_local = any(h in base for h in ("localhost", "127.0.0.1", "0.0.0.0"))
        if model and (has_key or is_local):
            self.model_info_label.setText(f"当前模型：{model}")
        else:
            self.model_info_label.setText("⚠️ 未配置 API Key")

    def _open_settings(self) -> None:
        dlg = SettingsDialog(self)
        if dlg.exec():
            self._populate_decks()
            self._load_defaults()

    def _open_logs(self) -> None:
        dlg = LogViewerDialog(self)
        dlg.exec()

    # --- Image attachment handling ---

    def _append_images(self, attachments: list[ImageAttachment]) -> None:
        if not attachments:
            return
        self._images.extend(attachments)
        self._refresh_image_strip()
        self.status_label.setText(f"🖼️ 已添加 {len(attachments)} 张图片（当前共 {len(self._images)} 张），可继续补充文字说明。")

    def _refresh_image_strip(self) -> None:
        self.image_list.clear()
        for img in self._images:
            pix = QPixmap()
            pix.loadFromData(img.data)
            kb = max(1, len(img.data) // 1024)
            label = f"{img.name}\n({kb} KB)"
            item = QListWidgetItem(QIcon(pix), label)
            item.setToolTip(f"{img.name} ({img.mime_type}, {kb} KB)")
            self.image_list.addItem(item)
        self.image_count_label.setText(f"已附图片（{len(self._images)} 张）")
        self.image_strip.setVisible(bool(self._images))

    def _on_pick_images(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "选择图片",
            "",
            "图片文件 (*.png *.jpg *.jpeg *.webp *.gif *.bmp);;所有文件 (*)",
        )
        if not files:
            return
        loaded: list[ImageAttachment] = []
        for path in files:
            att = _load_image_from_path(path)
            if att is not None:
                loaded.append(att)
        if loaded:
            self._append_images(loaded)
        else:
            QMessageBox.warning(self, "无法读取图片", "未能读取所选图片文件，请检查格式。")

    def _remove_selected_image(self) -> None:
        row = self.image_list.currentRow()
        if 0 <= row < len(self._images):
            del self._images[row]
            self._refresh_image_strip()

    def _clear_images(self) -> None:
        self._images.clear()
        self._refresh_image_strip()

    def _on_clear_input_all(self) -> None:
        self.input_edit.clear()
        self._clear_images()

    # --- LLM generation ---

    def _parse_extra_tags(self) -> list[str]:
        return split_and_clean_tags(self.tags_edit.text())

    def _on_generate_clicked(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return

        cfg = get_config()
        base = str(cfg.get("base_url") or "").strip()
        key = str(cfg.get("api_key") or "").strip()
        model = str(cfg.get("model") or "").strip()
        is_local = any(h in base for h in ("localhost", "127.0.0.1", "0.0.0.0"))

        if not base or not model or (not key and not is_local):
            ans = QMessageBox.question(
                self,
                "需要先配置大模型",
                "尚未配置大模型接口信息（Base URL / API Key / Model），现在打开设置吗？",
            )
            if ans == QMessageBox.StandardButton.Yes:
                self._open_settings()
            return

        user_text = self.input_edit.toPlainText().strip()
        if not user_text and not self._images:
            QMessageBox.information(self, "提示", "请先输入文字，或粘贴/添加至少一张图片。")
            return

        if self._images and is_known_text_only_model(model):
            ans = QMessageBox.question(
                self,
                "当前模型不支持图片输入",
                f"当前配置的模型「{model}」为纯文本模型，无法识别图片。\n\n"
                "请切换为支持视觉的多模态模型（如 gemini-2.5-flash、gpt-4o-mini、claude-sonnet、qwen-vl-plus 等），"
                "或移除图片后仅用文字制卡。\n\n现在打开「模型设置」切换模型吗？",
            )
            if ans == QMessageBox.StandardButton.Yes:
                self._open_settings()
            return

        deck_data = str(self.deck_combo.currentData() or AUTO_DECK_SENTINEL)
        target_deck = "" if deck_data == AUTO_DECK_SENTINEL else deck_data
        mode = str(self.mode_combo.currentData() or "auto")
        extra_tags = self._parse_extra_tags()

        self.generate_btn.setEnabled(False)
        self.import_btn.setEnabled(False)
        img_note = f"（含 {len(self._images)} 张图片）" if self._images else ""
        self.status_label.setText(f"⏳ 正在调用 {model}{img_note} 解析/生成卡片，请稍候...")

        self._worker = _GenerateWorker(
            cfg, user_text, self._images, mode, target_deck, extra_tags, self
        )
        self._worker.succeeded.connect(self._on_generate_succeeded)
        self._worker.failed.connect(self._on_generate_failed)
        self._worker.start()

    def _on_generate_succeeded(self, drafts: list[CardDraft]) -> None:
        self.generate_btn.setEnabled(True)
        self._drafts = drafts
        self._rebuild_list()
        if not drafts:
            self.status_label.setText("ℹ️ 未识别到可制卡内容。")
            msg = "未从输入内容中识别到可制卡的有效知识点。"
            if self._images:
                msg += "\n\n提示：本次附带了图片，如果图片中有文字内容却未识别出来，请确认所选模型支持视觉/多模态输入。"
            QMessageBox.information(self, "未生成卡片", msg)
            return
        self.status_label.setText(f"✅ 成功解析出 {len(drafts)} 张卡片，可在下方逐条核对或直接添加。")
        self.card_list.setCurrentRow(0)

    def _on_generate_failed(self, err: str) -> None:
        self.generate_btn.setEnabled(True)
        self._update_counts()
        self.status_label.setText("❌ 调用失败")
        QMessageBox.critical(self, "AI 解析失败", err)

    # --- Preview list & editor ---

    def _format_list_label(self, idx: int, d: CardDraft) -> str:
        snippet = d.front.replace("\n", " ").strip()
        if len(snippet) > 40:
            snippet = snippet[:40] + "…"
        badge = d.notetype
        if d.notetype == "Cloze":
            if not has_valid_cloze(d.front):
                badge = "Cloze ⚠️缺填空"
            elif has_unhinted_cloze(d.front):
                badge = "Cloze ⚠️无提示"
        return f"{idx + 1}. [{badge}] {snippet}"

    def _rebuild_list(self) -> None:
        self.card_list.blockSignals(True)
        self.card_list.clear()
        for idx, d in enumerate(self._drafts):
            item = QListWidgetItem(self._format_list_label(idx, d))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if d.selected else Qt.CheckState.Unchecked)
            self.card_list.addItem(item)
        self.card_list.blockSignals(False)
        self._current_index = -1
        if not self._drafts:
            self._set_editor_enabled(False)
            self._clear_editor()
        self._update_counts()

    def _update_counts(self) -> None:
        total = len(self._drafts)
        selected = sum(1 for d in self._drafts if d.selected)
        self.list_title_label.setText(f"待添加卡片（已选 {selected} / 共 {total} 张）")
        self.import_btn.setText(f"✅ 添加选中卡片到 Anki ({selected} 张)")
        self.import_btn.setEnabled(selected > 0)

    def _set_editor_enabled(self, enabled: bool) -> None:
        for w in (
            self.card_type_combo,
            self.card_deck_edit,
            self.card_tags_edit,
            self.front_edit,
            self.back_edit,
        ):
            w.setEnabled(enabled)

    def _clear_editor(self) -> None:
        self._updating_editor = True
        self.card_deck_edit.clear()
        self.card_tags_edit.clear()
        self.front_edit.clear()
        self.back_edit.clear()
        self.card_warning_label.setVisible(False)
        self._updating_editor = False

    def _update_card_warning(self, d: CardDraft) -> None:
        if d.notetype == "Cloze":
            if not has_valid_cloze(d.front):
                self.card_warning_label.setText(
                    "⚠️ 当前模板为 Cloze，但缺少有效填空标记（如 {{c1::答案::中文提示}}），入库时会被拦截。"
                )
                self.card_warning_label.setVisible(True)
                return
            if has_unhinted_cloze(d.front):
                self.card_warning_label.setText(
                    "⚠️ 检测到存在不带中文提示的裸挖空，建议改为 {{c1::答案::中文提示}}，以免复习时猜不出要填什么。"
                )
                self.card_warning_label.setVisible(True)
                return
        self.card_warning_label.setVisible(False)

    def _on_card_selected(self, row: int) -> None:
        self._current_index = row
        if row < 0 or row >= len(self._drafts):
            self._set_editor_enabled(False)
            self._clear_editor()
            return
        d = self._drafts[row]
        self._set_editor_enabled(True)
        self._updating_editor = True
        idx = self.card_type_combo.findData(d.notetype)
        self.card_type_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self._update_field_labels(d.notetype)
        self.card_deck_edit.setText(d.deck)
        self.card_tags_edit.setText(" ".join(d.tags))
        self.front_edit.setPlainText(d.front)
        self.back_edit.setPlainText(d.back)
        self._update_card_warning(d)
        self._updating_editor = False

    def _update_field_labels(self, notetype: str) -> None:
        if notetype == "Cloze":
            self.front_label.setText("文字 (Text)：")
            self.back_label.setText("背面额外 (Back Extra)：")
        else:
            self.front_label.setText("正面 (Front)：")
            self.back_label.setText("背面 (Back)：")

    def _on_editor_changed(self) -> None:
        if self._updating_editor:
            return
        if self._current_index < 0 or self._current_index >= len(self._drafts):
            return
        d = self._drafts[self._current_index]
        d.notetype = str(self.card_type_combo.currentData() or "Basic")
        self._update_field_labels(d.notetype)
        d.deck = self.card_deck_edit.text().strip()
        d.tags = split_and_clean_tags(self.card_tags_edit.text())
        d.front = self.front_edit.toPlainText()
        d.back = self.back_edit.toPlainText()
        self._update_card_warning(d)

        item = self.card_list.item(self._current_index)
        if item is not None:
            self.card_list.blockSignals(True)
            item.setText(self._format_list_label(self._current_index, d))
            self.card_list.blockSignals(False)

    def _on_item_check_changed(self, item: QListWidgetItem) -> None:
        row = self.card_list.row(item)
        if 0 <= row < len(self._drafts):
            self._drafts[row].selected = item.checkState() == Qt.CheckState.Checked
            self._update_counts()

    def _set_all_selected(self, selected: bool) -> None:
        self.card_list.blockSignals(True)
        for i, d in enumerate(self._drafts):
            d.selected = selected
            item = self.card_list.item(i)
            if item is not None:
                item.setCheckState(Qt.CheckState.Checked if selected else Qt.CheckState.Unchecked)
        self.card_list.blockSignals(False)
        self._update_counts()

    def _delete_current_card(self) -> None:
        row = self._current_index
        if row < 0 or row >= len(self._drafts):
            return
        del self._drafts[row]
        self._rebuild_list()
        if self._drafts:
            self.card_list.setCurrentRow(min(row, len(self._drafts) - 1))

    def _on_import_clicked(self) -> None:
        if mw is None or mw.col is None:
            QMessageBox.warning(self, "错误", "当前没有打开任何 Anki 集合。")
            return

        cfg = get_config()
        deck_data = str(self.deck_combo.currentData() or AUTO_DECK_SENTINEL)
        override_deck = None if deck_data == AUTO_DECK_SENTINEL else deck_data
        default_deck = str(cfg.get("default_deck") or "English").strip()
        extra_tags = self._parse_extra_tags()
        skip_dup = self.skip_dup_check.isChecked()
        imgs_to_attach = list(self._images) if self.attach_to_card_check.isChecked() else None

        summary = import_cards_to_collection(
            mw.col,
            self._drafts,
            default_deck=default_deck,
            override_deck=override_deck,
            extra_tags=extra_tags,
            skip_duplicates=skip_dup,
            attach_images=imgs_to_attach,
        )
        mw.reset()

        msg_parts = [f"成功添加：{summary.added} 张"]
        if summary.skipped:
            msg_parts.append(f"跳过重复：{summary.skipped} 张")
        if summary.errors:
            msg_parts.append("错误信息：\n" + "\n".join(summary.errors))

        if summary.errors:
            QMessageBox.warning(self, "添加完成（有部分异常）", "\n".join(msg_parts))
        else:
            tooltip(
                f"AI 智能制卡：已添加 {summary.added} 张卡片"
                + (f"（跳过 {summary.skipped} 张重复）" if summary.skipped else "")
            )
            QMessageBox.information(self, "添加完成", "\n".join(msg_parts))

        if summary.added > 0:
            added_set = set(summary.added_indices)
            self._drafts = [d for i, d in enumerate(self._drafts) if i not in added_set]
            self._rebuild_list()
            self.status_label.setText(f"✅ 已写入 Anki（新增 {summary.added} 张）。")
