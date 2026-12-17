from __future__ import annotations

from typing import Any

from aqt import mw
from aqt.qt import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QThread,
    QVBoxLayout,
    QWidget,
    pyqtSignal,
)

from .config_store import (
    DEFAULT_SYSTEM_PROMPT,
    PROVIDER_PRESETS,
    get_config,
    save_config,
)
from .llm_client import test_connection


class _TestWorker(QThread):
    succeeded = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, cfg: dict[str, Any], parent: QWidget | None = None):
        super().__init__(parent)
        self._cfg = cfg

    def run(self) -> None:
        try:
            reply = test_connection(self._cfg)
            self.succeeded.emit(reply)
        except Exception as exc:
            self.failed.emit(str(exc))


class SettingsDialog(QDialog):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent or mw)
        self.setWindowTitle("AI 智能制卡 — 模型设置")
        self.resize(620, 620)
        self._worker: _TestWorker | None = None
        self._cfg = get_config()
        self._build_ui()
        self._load_values()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)

        # Provider preset
        self.preset_combo = QComboBox()
        for name in PROVIDER_PRESETS:
            self.preset_combo.addItem(name)
        self.preset_combo.currentTextChanged.connect(self._on_preset_changed)
        form.addRow("常用服务商预设：", self.preset_combo)

        # Protocol
        self.protocol_combo = QComboBox()
        self.protocol_combo.addItem("OpenAI 兼容 (Chat Completions)", "openai")
        self.protocol_combo.addItem("Anthropic (Claude Messages API)", "anthropic")
        form.addRow("接口协议：", self.protocol_combo)

        # Base URL
        self.base_url_edit = QLineEdit()
        self.base_url_edit.setPlaceholderText("例如：https://api.deepseek.com/v1 或 https://api.openai.com/v1")
        form.addRow("Base URL：", self.base_url_edit)

        # API Key + reveal button
        key_row = QHBoxLayout()
        self.api_key_edit = QLineEdit()
        self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key_edit.setPlaceholderText("sk-...（本地 Ollama 可留空）")
        self.toggle_key_btn = QPushButton("显示")
        self.toggle_key_btn.setFixedWidth(64)
        self.toggle_key_btn.setCheckable(True)
        self.toggle_key_btn.toggled.connect(self._on_toggle_key)
        key_row.addWidget(self.api_key_edit)
        key_row.addWidget(self.toggle_key_btn)
        form.addRow("API Key：", key_row)

        # Model
        self.model_edit = QLineEdit()
        self.model_edit.setPlaceholderText("例如：deepseek-chat / gpt-4o-mini / gemini-2.5-flash")
        form.addRow("模型名称 (Model)：", self.model_edit)

        # Temperature & Timeout
        param_row = QHBoxLayout()
        self.temp_spin = QDoubleSpinBox()
        self.temp_spin.setRange(0.0, 2.0)
        self.temp_spin.setSingleStep(0.1)
        self.temp_spin.setDecimals(2)
        self.timeout_spin = QSpinBox()
        self.timeout_spin.setRange(10, 600)
        self.timeout_spin.setSuffix(" 秒")
        param_row.addWidget(QLabel("温度："))
        param_row.addWidget(self.temp_spin)
        param_row.addSpacing(16)
        param_row.addWidget(QLabel("超时："))
        param_row.addWidget(self.timeout_spin)
        param_row.addStretch()
        form.addRow("推理参数：", param_row)

        # Default deck
        self.deck_combo = QComboBox()
        self.deck_combo.setEditable(True)
        self._populate_decks()
        form.addRow("默认牌组：", self.deck_combo)

        # Default tags
        self.tags_edit = QLineEdit()
        self.tags_edit.setPlaceholderText("多个标签用空格分隔，例如：口语")
        form.addRow("默认标签：", self.tags_edit)

        # Default mode
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("自动判断（已整理清单则忠实解析，零散素材则提炼制卡）", "auto")
        self.mode_combo.addItem("仅忠实解析已有卡片", "parse")
        self.mode_combo.addItem("从素材主动提炼新卡", "generate")
        form.addRow("默认模式：", self.mode_combo)

        # Skip duplicates
        self.skip_dup_check = QCheckBox("默认跳过同模板首字段已存在的重复卡片")
        form.addRow("", self.skip_dup_check)

        root.addLayout(form)

        # Custom System Prompt
        prompt_header = QHBoxLayout()
        prompt_header.addWidget(QLabel("自定义系统提示词（留空则使用内置提示词）："))
        prompt_header.addStretch()
        self.reset_prompt_btn = QPushButton("填入/恢复默认提示词")
        self.reset_prompt_btn.clicked.connect(self._on_fill_default_prompt)
        prompt_header.addWidget(self.reset_prompt_btn)
        root.addLayout(prompt_header)

        self.prompt_edit = QPlainTextEdit()
        self.prompt_edit.setPlaceholderText("留空即可使用内置提示词；如需定制出卡风格，点击右上角按钮可基于默认提示词修改。")
        self.prompt_edit.setMinimumHeight(130)
        root.addWidget(self.prompt_edit)

        # Status & Buttons
        self.status_label = QLabel("")
        self.status_label.setWordWrap(True)
        root.addWidget(self.status_label)

        btn_row = QHBoxLayout()
        self.test_btn = QPushButton("测试连接")
        self.test_btn.clicked.connect(self._on_test_clicked)
        btn_row.addWidget(self.test_btn)
        btn_row.addStretch()

        cancel_btn = QPushButton("取消")
        cancel_btn.clicked.connect(self.reject)
        save_btn = QPushButton("保存设置")
        save_btn.setDefault(True)
        save_btn.clicked.connect(self._on_save_clicked)
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(save_btn)
        root.addLayout(btn_row)

    def _populate_decks(self) -> None:
        self.deck_combo.clear()
        deck_names: list[str] = []
        if mw is not None and mw.col is not None:
            try:
                deck_names = [d.name for d in mw.col.decks.all_names_and_ids()]
            except Exception:
                deck_names = []
        for name in deck_names:
            self.deck_combo.addItem(name)

    def _load_values(self) -> None:
        preset = str(self._cfg.get("provider_preset") or "OpenAI 兼容 (自定义)")
        self.preset_combo.blockSignals(True)
        idx = self.preset_combo.findText(preset)
        if idx >= 0:
            self.preset_combo.setCurrentIndex(idx)
        self.preset_combo.blockSignals(False)

        proto = str(self._cfg.get("api_protocol") or "openai")
        pidx = self.protocol_combo.findData(proto)
        if pidx >= 0:
            self.protocol_combo.setCurrentIndex(pidx)

        self.base_url_edit.setText(str(self._cfg.get("base_url") or ""))
        self.api_key_edit.setText(str(self._cfg.get("api_key") or ""))
        self.model_edit.setText(str(self._cfg.get("model") or ""))
        self.temp_spin.setValue(float(self._cfg.get("temperature", 0.2)))
        self.timeout_spin.setValue(int(self._cfg.get("timeout", 90)))
        self.deck_combo.setCurrentText(str(self._cfg.get("default_deck") or "English"))
        self.tags_edit.setText(str(self._cfg.get("default_tags") or ""))

        mode = str(self._cfg.get("default_mode") or "auto")
        midx = self.mode_combo.findData(mode)
        if midx >= 0:
            self.mode_combo.setCurrentIndex(midx)

        self.skip_dup_check.setChecked(bool(self._cfg.get("skip_duplicates", True)))
        self.prompt_edit.setPlainText(str(self._cfg.get("system_prompt") or ""))

    def _collect_config(self) -> dict[str, Any]:
        return {
            "provider_preset": self.preset_combo.currentText(),
            "api_protocol": str(self.protocol_combo.currentData() or "openai"),
            "base_url": self.base_url_edit.text().strip(),
            "api_key": self.api_key_edit.text().strip(),
            "model": self.model_edit.text().strip(),
            "temperature": round(self.temp_spin.value(), 2),
            "timeout": int(self.timeout_spin.value()),
            "default_deck": self.deck_combo.currentText().strip() or "English",
            "default_tags": self.tags_edit.text().strip(),
            "default_mode": str(self.mode_combo.currentData() or "auto"),
            "skip_duplicates": self.skip_dup_check.isChecked(),
            "system_prompt": self.prompt_edit.toPlainText().strip(),
        }

    def _on_preset_changed(self, preset_name: str) -> None:
        preset = PROVIDER_PRESETS.get(preset_name)
        if not preset:
            return
        pidx = self.protocol_combo.findData(preset["api_protocol"])
        if pidx >= 0:
            self.protocol_combo.setCurrentIndex(pidx)
        if preset["base_url"]:
            self.base_url_edit.setText(preset["base_url"])
        if preset["model"]:
            self.model_edit.setText(preset["model"])

    def _on_toggle_key(self, checked: bool) -> None:
        if checked:
            self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Normal)
            self.toggle_key_btn.setText("隐藏")
        else:
            self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
            self.toggle_key_btn.setText("显示")

    def _on_fill_default_prompt(self) -> None:
        self.prompt_edit.setPlainText(DEFAULT_SYSTEM_PROMPT)

    def _on_test_clicked(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        cfg = self._collect_config()
        self.test_btn.setEnabled(False)
        self.status_label.setText("正在测试模型连接...")
        self._worker = _TestWorker(cfg, self)
        self._worker.succeeded.connect(self._on_test_ok)
        self._worker.failed.connect(self._on_test_fail)
        self._worker.start()

    def _on_test_ok(self, reply: str) -> None:
        self.test_btn.setEnabled(True)
        self.status_label.setText(f"✅ 连接成功！模型回复：{reply}")

    def _on_test_fail(self, err: str) -> None:
        self.test_btn.setEnabled(True)
        self.status_label.setText(f"❌ 连接失败：{err}")

    def _on_save_clicked(self) -> None:
        cfg = self._collect_config()
        if not cfg["base_url"] or not cfg["model"]:
            QMessageBox.warning(self, "配置不完整", "请填写 Base URL 和 模型名称（Model）。")
            return
        save_config(cfg)
        self.accept()
