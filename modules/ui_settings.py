# -*- coding: utf-8 -*-
"""
設定ダイアログモジュール
ショートカットキーキャプチャ機能付きの設定ウィンドウを提供する。
偽装名「システム設定」でウィンドウタイトルを表示。
"""

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QCheckBox, QLabel,
    QLineEdit, QPushButton, QGroupBox, QWidget, QTabWidget,
    QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView,
    QSpinBox, QDoubleSpinBox, QFormLayout, QMessageBox, QCompleter
)
from PySide6.QtCore import Signal, Qt, QThread, QStringListModel, QTimer
from PySide6.QtGui import QKeyEvent
import urllib.request
import urllib.parse
import json
import re


# ============================================================
# キー名マッピング（Qt.Key → 文字列）
# ============================================================
_KEY_NAME_MAP: dict[int, str] = {
    Qt.Key.Key_Space: "space",
    Qt.Key.Key_Return: "enter",
    Qt.Key.Key_Enter: "enter",
    Qt.Key.Key_Tab: "tab",
    Qt.Key.Key_Backspace: "backspace",
    Qt.Key.Key_Delete: "delete",
    Qt.Key.Key_Insert: "insert",
    Qt.Key.Key_Home: "home",
    Qt.Key.Key_End: "end",
    Qt.Key.Key_PageUp: "pageup",
    Qt.Key.Key_PageDown: "pagedown",
    Qt.Key.Key_Up: "up",
    Qt.Key.Key_Down: "down",
    Qt.Key.Key_Left: "left",
    Qt.Key.Key_Right: "right",
    Qt.Key.Key_F1: "f1",
    Qt.Key.Key_F2: "f2",
    Qt.Key.Key_F3: "f3",
    Qt.Key.Key_F4: "f4",
    Qt.Key.Key_F5: "f5",
    Qt.Key.Key_F6: "f6",
    Qt.Key.Key_F7: "f7",
    Qt.Key.Key_F8: "f8",
    Qt.Key.Key_F9: "f9",
    Qt.Key.Key_F10: "f10",
    Qt.Key.Key_F11: "f11",
    Qt.Key.Key_F12: "f12",
}

# 修飾キーのみのキーコード一覧（単体押しでは無視する）
_MODIFIER_KEYS: set[int] = {
    Qt.Key.Key_Control,
    Qt.Key.Key_Shift,
    Qt.Key.Key_Alt,
    Qt.Key.Key_Meta,
    Qt.Key.Key_AltGr,
}


def _key_to_string(key: int) -> str:
    """Qt.Key の値をショートカット文字列のキー部分に変換する。"""
    if key in _KEY_NAME_MAP:
        return _KEY_NAME_MAP[key]
    # ASCII文字の場合は小文字で返す
    if 0x20 <= key <= 0x7E:
        return chr(key).lower()
    return ""


# ============================================================
# 会社名自動取得スレッド
# ============================================================
class FetchNameThread(QThread):
    name_fetched = Signal(str)
    
    def __init__(self, code: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.code = code
        
    def run(self) -> None:
        url = f"https://finance.yahoo.co.jp/quote/{self.code}.T"
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
            with urllib.request.urlopen(req, timeout=3) as response:
                html = response.read().decode('utf-8', errors='ignore')
                m = re.search(r'<title>(.*?)(?:【\d+】|：)', html)
                if m:
                    name = m.group(1).replace("(株)", "").strip()
                    if name:
                        self.name_fetched.emit(name)
        except Exception:
            pass

class SuggestThread(QThread):
    suggestions_ready = Signal(list)
    def __init__(self, query: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.query = query

    def run(self) -> None:
        url = f"https://www.google.com/complete/search?client=finance-immersive&hl=ja&q={urllib.parse.quote(self.query)}"
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
            with urllib.request.urlopen(req, timeout=3) as response:
                text = response.read().decode('utf-8')
                m = re.search(r'window\.google\.ac\.h\((.*)\)', text)
                if m:
                    data = json.loads(m.group(1))
                    results = data[1]
                    suggs = []
                    for item in results:
                        if len(item) > 3 and isinstance(item[3], dict):
                            meta = item[3]
                            if meta.get("x") == "TYO":
                                code = meta.get("t")
                                name = meta.get("c") or meta.get("nq")
                                if code and name:
                                    suggs.append(f"{code}: {name}")
                    self.suggestions_ready.emit(suggs)
        except Exception:
            pass


# ============================================================
# StockEditDialog — 銘柄登録・編集用のサブダイアログ
# ============================================================
class StockEditDialog(QDialog):
    """銘柄の追加・編集を行うためのモーダルダイアログ。"""

    def __init__(self, stock_data: dict | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("銘柄の編集" if stock_data else "銘柄の追加")
        self.setFixedSize(320, 280)
        
        # ダークテーマスタイル（SettingsDialogと統一）
        self.setStyleSheet(
            "QDialog { background-color: #2b2b2b; color: #cccccc; }"
            "QLabel { color: #cccccc; font-size: 13px; }"
            "QLineEdit, QSpinBox, QDoubleSpinBox { "
            "  background-color: #1e1e1e; color: #cccccc; "
            "  border: 1px solid #555555; padding: 4px; border-radius: 2px; "
            "  font-size: 13px; "
            "}"
            "QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus { "
            "  border: 1px solid #007acc; "
            "}"
            "QCheckBox { color: #cccccc; font-size: 13px; }"
            "QPushButton { "
            "  background-color: #3c3c3c; color: #cccccc; "
            "  border: 1px solid #555555; border-radius: 3px; "
            "  padding: 6px 16px; font-size: 13px; "
            "  min-width: 60px; "
            "}"
            "QPushButton:hover { background-color: #4a4a4a; }"
            "QPushButton:pressed { background-color: #333333; }"
        )
        
        self._fetch_thread: FetchNameThread | None = None
        self._init_ui(stock_data)

    def _init_ui(self, stock_data: dict | None) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)
        
        form_layout = QFormLayout()
        form_layout.setSpacing(8)
        form_layout.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        
        # 銘柄コード
        self._txt_code = QLineEdit()
        self._txt_code.setPlaceholderText("例: 7203")
        # 編集時はコード変更不可
        if stock_data:
            self._txt_code.setText(stock_data.get("code", ""))
            self._txt_code.setEnabled(False)
        
        # 銘柄名
        self._txt_name = QLineEdit()
        self._txt_name.setPlaceholderText("例: トヨタ自動車")
        if stock_data:
            self._txt_name.setText(stock_data.get("name", ""))
            
        # サジェスト機能 (QCompleter)
        self._completer_model = QStringListModel()
        
        self._completer_name = QCompleter(self._completer_model, self)
        self._completer_name.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._completer_name.setFilterMode(Qt.MatchFlag.MatchContains)
        self._txt_name.setCompleter(self._completer_name)
        
        self._completer_code = QCompleter(self._completer_model, self)
        self._completer_code.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._completer_code.setFilterMode(Qt.MatchFlag.MatchContains)
        self._txt_code.setCompleter(self._completer_code)
        
        self._txt_name.textEdited.connect(self._on_text_edited)
        self._txt_code.textEdited.connect(self._on_text_edited)
        
        self._completer_name.activated.connect(self._on_completer_activated)
        self._completer_code.activated.connect(self._on_completer_activated)
        
        self._suggest_timer = QTimer(self)
        self._suggest_timer.setSingleShot(True)
        self._suggest_timer.setInterval(300)
        self._suggest_timer.timeout.connect(self._trigger_suggest)
        self._current_suggest_thread: SuggestThread | None = None
        
        # コード入力完了時に会社名を自動取得
        if not stock_data:
            self._txt_code.editingFinished.connect(self._on_code_editing_finished)
            
        # 保有数量
        self._spin_quantity = QSpinBox()
        self._spin_quantity.setRange(1, 99999999)
        self._spin_quantity.setSingleStep(100)
        self._spin_quantity.setValue(stock_data.get("quantity", 100) if stock_data else 100)
        
        # 平均取得単価
        self._spin_acquisition = QDoubleSpinBox()
        self._spin_acquisition.setRange(0.1, 99999999.0)
        self._spin_acquisition.setDecimals(1)
        self._spin_acquisition.setSingleStep(10.0)
        self._spin_acquisition.setValue(stock_data.get("acquisition_price", 1000.0) if stock_data else 1000.0)
        
        # 目標価格（チェックボックス + スピンボックス）
        self._chk_target = QCheckBox("目標価格:")
        self._spin_target = QDoubleSpinBox()
        self._spin_target.setRange(0.1, 99999999.0)
        self._spin_target.setDecimals(1)
        self._spin_target.setSingleStep(10.0)
        self._spin_target.setEnabled(False)
        self._chk_target.toggled.connect(self._spin_target.setEnabled)
        
        if stock_data and stock_data.get("target_price") is not None:
            self._chk_target.setChecked(True)
            self._spin_target.setEnabled(True)
            self._spin_target.setValue(stock_data["target_price"])
        else:
            self._chk_target.setChecked(False)
            self._spin_target.setValue(1200.0)
            
        # ロスカット価格（チェックボックス + スピンボックス）
        self._chk_losscut = QCheckBox("ロスカット:")
        self._spin_losscut = QDoubleSpinBox()
        self._spin_losscut.setRange(0.1, 99999999.0)
        self._spin_losscut.setDecimals(1)
        self._spin_losscut.setSingleStep(10.0)
        self._spin_losscut.setEnabled(False)
        self._chk_losscut.toggled.connect(self._spin_losscut.setEnabled)
        
        if stock_data and stock_data.get("losscut_price") is not None:
            self._chk_losscut.setChecked(True)
            self._spin_losscut.setEnabled(True)
            self._spin_losscut.setValue(stock_data["losscut_price"])
        else:
            self._chk_losscut.setChecked(False)
            self._spin_losscut.setValue(800.0)
            
        form_layout.addRow("銘柄コード:", self._txt_code)
        form_layout.addRow("銘柄名:", self._txt_name)
        form_layout.addRow("保有数量:", self._spin_quantity)
        form_layout.addRow("取得単価:", self._spin_acquisition)
        form_layout.addRow(self._chk_target, self._spin_target)
        form_layout.addRow(self._chk_losscut, self._spin_losscut)
        
        layout.addLayout(form_layout)
        layout.addStretch()
        
        # ボタン
        btn_layout = QHBoxLayout()
        btn_layout.addStretch()
        btn_ok = QPushButton("OK")
        btn_cancel = QPushButton("キャンセル")
        btn_ok.clicked.connect(self._on_ok)
        btn_cancel.clicked.connect(self.reject)
        btn_layout.addWidget(btn_ok)
        btn_layout.addWidget(btn_cancel)
        
        layout.addLayout(btn_layout)

    def _on_code_editing_finished(self) -> None:
        code = self._txt_code.text().strip()
        if not code or len(code) < 4:
            return
        # 既に銘柄名が入力されている場合はスキップ
        if self._txt_name.text().strip():
            return
            
        self._fetch_thread = FetchNameThread(code, self)
        self._fetch_thread.name_fetched.connect(self._on_name_fetched)
        self._fetch_thread.start()

    def _on_name_fetched(self, name: str) -> None:
        if not self._txt_name.text().strip():
            self._txt_name.setText(name)

    def _on_text_edited(self, text: str) -> None:
        if len(text) >= 1:
            self._suggest_timer.start()

    def _trigger_suggest(self) -> None:
        text = ""
        if self._txt_name.hasFocus():
            text = self._txt_name.text().strip()
        elif self._txt_code.hasFocus():
            text = self._txt_code.text().strip()
            
        if not text:
            return
        self._current_suggest_thread = SuggestThread(text, self)
        self._current_suggest_thread.suggestions_ready.connect(self._on_suggestions_ready)
        self._current_suggest_thread.start()

    def _on_suggestions_ready(self, suggs: list) -> None:
        self._completer_model.setStringList(suggs)
        if self._txt_name.hasFocus():
            self._completer_name.complete()
        elif self._txt_code.hasFocus():
            self._completer_code.complete()

    def _on_completer_activated(self, text: str) -> None:
        parts = text.split(":", 1)
        if len(parts) == 2:
            self._txt_code.setText(parts[0].strip())
            self._txt_name.setText(parts[1].strip())

    def _on_ok(self) -> None:
        code = self._txt_code.text().strip()
        name = self._txt_name.text().strip()
        
        if not code:
            QMessageBox.warning(self, "エラー", "銘柄コードを入力してください。")
            return
            
        if not name:
            # 同期的に取得を試みる
            url = f"https://finance.yahoo.co.jp/quote/{code}.T"
            try:
                req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
                with urllib.request.urlopen(req, timeout=3) as response:
                    html = response.read().decode('utf-8', errors='ignore')
                    m = re.search(r'<title>(.*?)(?:【\d+】|：)', html)
                    if m:
                        name = m.group(1).replace("(株)", "").strip()
                        self._txt_name.setText(name)
            except Exception:
                pass
                
        name = self._txt_name.text().strip()
        if not name:
            self._txt_name.setText(code)
            
        self.accept()

    def get_data(self) -> dict:
        """入力されたデータを辞書で返す"""
        return {
            "code": self._txt_code.text().strip(),
            "name": self._txt_name.text().strip(),
            "quantity": self._spin_quantity.value(),
            "acquisition_price": self._spin_acquisition.value(),
            "target_price": self._spin_target.value() if self._chk_target.isChecked() else None,
            "losscut_price": self._spin_losscut.value() if self._chk_losscut.isChecked() else None,
        }


# ============================================================
# KeyCaptureEdit — ショートカットキーキャプチャ用カスタム QLineEdit
# ============================================================
class KeyCaptureEdit(QLineEdit):
    """
    クリックしてキーを押すと、そのキー組み合わせを 'ctrl+shift+h' 形式で
    テキストにセットするカスタム入力フィールド。
    """

    # キーが変更されたときに文字列を通知するシグナル
    key_changed = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setReadOnly(True)
        self.setPlaceholderText("クリックしてキーを押してください")
        # 読み取り専用に見えるスタイル（背景色を少し暗く）
        self.setStyleSheet(
            "QLineEdit {"
            "  background-color: #1e1e1e;"
            "  color: #cccccc;"
            "  border: 1px solid #555555;"
            "  padding: 4px 8px;"
            "  font-size: 13px;"
            "}"
            "QLineEdit:focus {"
            "  border: 1px solid #007acc;"
            "}"
        )

    # ----------------------------------------------------------
    # キーイベントのオーバーライド
    # ----------------------------------------------------------
    def keyPressEvent(self, event: QKeyEvent) -> None:  # type: ignore[override]
        """キー入力を検出し 'ctrl+shift+h' 形式の文字列を生成する。"""
        key: int = event.key()

        # Escape でキャプチャをキャンセル（フォーカスを外す）
        if key == Qt.Key.Key_Escape:
            self.clearFocus()
            return

        # 修飾キー単体の押下は無視する
        if key in _MODIFIER_KEYS:
            return

        # 修飾キーの検出
        modifiers = event.modifiers()
        parts: list[str] = []
        if modifiers & Qt.KeyboardModifier.ControlModifier:
            parts.append("ctrl")
        if modifiers & Qt.KeyboardModifier.ShiftModifier:
            parts.append("shift")
        if modifiers & Qt.KeyboardModifier.AltModifier:
            parts.append("alt")

        # メインキーの検出
        key_str = _key_to_string(key)
        if not key_str:
            return  # 認識できないキーは無視

        parts.append(key_str)
        combo = "+".join(parts)

        # テキストにセットしてシグナルを発火
        self.setText(combo)
        self.key_changed.emit(combo)

    def focusInEvent(self, event) -> None:  # type: ignore[override]
        """フォーカス取得時にテキストを選択状態にして視覚的フィードバック。"""
        super().focusInEvent(event)
        self.selectAll()


# ============================================================
# SettingsDialog — システム設定ダイアログ
# ============================================================
class SettingsDialog(QDialog):
    """
    偽装名「システム設定」の設定ダイアログ。
    常に最前面フラグ、隠蔽ショートカット変更、保有銘柄の追加・編集・削除機能を提供する。
    """

    # 保存時に変更後の設定を通知するシグナル
    config_changed = Signal(dict)

    # ダークテーマスタイルシート
    _DARK_STYLE = """
        QDialog {
            background-color: #2b2b2b;
            color: #cccccc;
        }
        QLabel {
            color: #cccccc;
            font-size: 13px;
        }
        QCheckBox {
            color: #cccccc;
            font-size: 13px;
            spacing: 8px;
        }
        QCheckBox::indicator {
            width: 16px;
            height: 16px;
        }
        QGroupBox {
            color: #cccccc;
            border: 1px solid #555555;
            border-radius: 4px;
            margin-top: 12px;
            padding-top: 16px;
            font-size: 13px;
        }
        QGroupBox::title {
            subcontrol-origin: margin;
            left: 10px;
            padding: 0 4px;
        }
        QPushButton {
            background-color: #3c3c3c;
            color: #cccccc;
            border: 1px solid #555555;
            border-radius: 3px;
            padding: 6px 20px;
            font-size: 13px;
            min-width: 70px;
        }
        QPushButton:hover {
            background-color: #4a4a4a;
        }
        QPushButton:pressed {
            background-color: #333333;
        }
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("システム設定")  # 偽装名
        self.setFixedSize(520, 420)
        self.setStyleSheet(self._DARK_STYLE)

        self._stocks_data: list[dict] = []
        self._init_ui()

    # ----------------------------------------------------------
    # UI構築
    # ----------------------------------------------------------
    def _init_ui(self) -> None:
        """UIレイアウトを組み立てる。"""
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.setContentsMargins(12, 12, 12, 12)

        # タブウィジェットの作成
        self._tab_widget = QTabWidget()
        self._tab_widget.setStyleSheet(
            "QTabWidget::pane { border: 1px solid #555555; background-color: #2b2b2b; }"
            "QTabBar::tab { "
            "  background-color: #3c3c3c; color: #cccccc; "
            "  border: 1px solid #555555; border-bottom: none; "
            "  padding: 8px 16px; border-top-left-radius: 4px; border-top-right-radius: 4px; "
            "}"
            "QTabBar::tab:selected { background-color: #2b2b2b; color: #ffffff; }"
            "QTabBar::tab:hover { background-color: #4a4a4a; }"
        )

        # ----------------------------------------------------
        # タブ1: 全般設定
        # ----------------------------------------------------
        tab_general = QWidget()
        gen_layout = QVBoxLayout(tab_general)
        gen_layout.setSpacing(12)
        gen_layout.setContentsMargins(16, 16, 16, 16)

        # 1. 常に最前面に表示 チェックボックス
        self._chk_always_on_top = QCheckBox("常に最前面に表示")
        self._chk_always_on_top.setChecked(True)  # デフォルトON
        gen_layout.addWidget(self._chk_always_on_top)

        # 2. 隠蔽ショートカット
        hotkey_layout = QHBoxLayout()
        hotkey_label = QLabel("隠蔽ショートカット:")
        self._key_edit = KeyCaptureEdit()
        self._key_edit.setText("ctrl+shift+h")  # デフォルト値
        hotkey_layout.addWidget(hotkey_label)
        hotkey_layout.addWidget(self._key_edit, 1)
        gen_layout.addLayout(hotkey_layout)

        # 3. ヘルプ QGroupBox
        help_group = QGroupBox("ヘルプ")
        help_layout = QVBoxLayout()
        help_layout.setSpacing(4)
        help_layout.setContentsMargins(10, 8, 10, 8)

        help_texts = [
            "マウスホバー: 詳細表示（不透明度1.0にフェード）",
            "マウスアウト: 0.5秒でステルス復帰（不透明度0.2にフェード）",
            "隠蔽キー: ウィンドウ完全非表示",
            "トレイアイコン左クリック: 表示切替",
        ]
        for text in help_texts:
            lbl = QLabel(f"・{text}")
            lbl.setStyleSheet("color: #aaaaaa; font-size: 12px;")
            lbl.setWordWrap(True)
            help_layout.addWidget(lbl)

        help_group.setLayout(help_layout)
        gen_layout.addWidget(help_group)
        
        gen_layout.addStretch()
        self._tab_widget.addTab(tab_general, "全般設定")

        # ----------------------------------------------------
        # タブ2: 保有銘柄
        # ----------------------------------------------------
        tab_stocks = QWidget()
        stocks_layout = QVBoxLayout(tab_stocks)
        stocks_layout.setSpacing(10)
        stocks_layout.setContentsMargins(12, 12, 12, 12)

        # テーブルとボタンの配置レイアウト
        table_btn_layout = QHBoxLayout()
        table_btn_layout.setSpacing(10)

        # QTableWidget による一覧表示
        self._table = QTableWidget()
        self._table.setColumnCount(6)
        self._table.setHorizontalHeaderLabels([
            "コード", "銘柄名", "保有数", "取得単価", "目標値", "ロスカット"
        ])
        self._table.setStyleSheet(
            "QTableWidget { "
            "  background-color: #1e1e1e; color: #cccccc; "
            "  gridline-color: #3c3c3c; border: 1px solid #555555; "
            "}"
            "QHeaderView::section { "
            "  background-color: #2b2b2b; color: #cccccc; "
            "  border: 1px solid #3c3c3c; padding: 4px; "
            "}"
            "QTableWidget::item:selected { background-color: #335577; color: #ffffff; }"
        )
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        
        header = self._table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)  # 銘柄名を引き伸ばす

        table_btn_layout.addWidget(self._table, 1)

        # 操作ボタン
        btn_stock_layout = QVBoxLayout()
        btn_stock_layout.setSpacing(8)
        
        self._btn_add_stock = QPushButton("追加")
        self._btn_edit_stock = QPushButton("編集")
        self._btn_del_stock = QPushButton("削除")
        
        # ボタンの横幅を調整
        btn_width = 80
        self._btn_add_stock.setFixedWidth(btn_width)
        self._btn_edit_stock.setFixedWidth(btn_width)
        self._btn_del_stock.setFixedWidth(btn_width)

        btn_stock_layout.addWidget(self._btn_add_stock)
        btn_stock_layout.addWidget(self._btn_edit_stock)
        btn_stock_layout.addWidget(self._btn_del_stock)
        btn_stock_layout.addStretch()

        table_btn_layout.addLayout(btn_stock_layout)
        stocks_layout.addLayout(table_btn_layout)

        # ボタンの接続
        self._btn_add_stock.clicked.connect(self._on_add_stock)
        self._btn_edit_stock.clicked.connect(self._on_edit_stock)
        self._btn_del_stock.clicked.connect(self._on_del_stock)
        self._table.doubleClicked.connect(self._on_edit_stock)

        self._tab_widget.addTab(tab_stocks, "保有銘柄")
        layout.addWidget(self._tab_widget)

        # ----------------------------------------------------
        # 保存 / キャンセル ボタン (共通)
        # ----------------------------------------------------
        btn_layout = QHBoxLayout()
        btn_layout.addStretch()

        self._btn_save = QPushButton("保存")
        self._btn_cancel = QPushButton("キャンセル")

        self._btn_save.clicked.connect(self._on_save)
        self._btn_cancel.clicked.connect(self.reject)

        btn_layout.addWidget(self._btn_save)
        btn_layout.addWidget(self._btn_cancel)
        layout.addLayout(btn_layout)

    # ----------------------------------------------------------
    # 保有銘柄のテーブル表示・操作
    # ----------------------------------------------------------
    def _update_table_view(self) -> None:
        """内部の _stocks_data を用いて QTableWidget の表示を更新する。"""
        self._table.setRowCount(0)
        self._table.setRowCount(len(self._stocks_data))
        
        for row, s in enumerate(self._stocks_data):
            item_code = QTableWidgetItem(s["code"])
            item_name = QTableWidgetItem(s.get("name", s["code"]))
            item_qty = QTableWidgetItem(f"{s.get('quantity', 100):,}")
            item_acq = QTableWidgetItem(f"{s['acquisition_price']:,.1f}")
            
            target = s.get("target_price")
            target_str = f"{target:,.1f}" if target is not None else "-"
            item_target = QTableWidgetItem(target_str)
            
            losscut = s.get("losscut_price")
            losscut_str = f"{losscut:,.1f}" if losscut is not None else "-"
            item_losscut = QTableWidgetItem(losscut_str)
            
            # 右寄せ設定
            item_qty.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            item_acq.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            item_target.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            item_losscut.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            
            self._table.setItem(row, 0, item_code)
            self._table.setItem(row, 1, item_name)
            self._table.setItem(row, 2, item_qty)
            self._table.setItem(row, 3, item_acq)
            self._table.setItem(row, 4, item_target)
            self._table.setItem(row, 5, item_losscut)

    def _on_add_stock(self) -> None:
        """新規銘柄の追加ダイアログを開く。"""
        dialog = StockEditDialog(parent=self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            new_stock = dialog.get_data()
            # 重複チェック（コードで判定）
            for s in self._stocks_data:
                if s["code"] == new_stock["code"]:
                    QMessageBox.warning(self, "エラー", f"銘柄コード {new_stock['code']} はすでに登録されています。")
                    return
            self._stocks_data.append(new_stock)
            self._update_table_view()

    def _on_edit_stock(self) -> None:
        """選択中銘柄の編集ダイアログを開く。"""
        selected_row = self._table.currentRow()
        if selected_row < 0:
            QMessageBox.warning(self, "警告", "編集する銘柄を選択してください。")
            return
            
        stock_data = self._stocks_data[selected_row]
        dialog = StockEditDialog(stock_data, parent=self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            updated_stock = dialog.get_data()
            self._stocks_data[selected_row] = updated_stock
            self._update_table_view()

    def _on_del_stock(self) -> None:
        """選択中銘柄を削除する。"""
        selected_row = self._table.currentRow()
        if selected_row < 0:
            QMessageBox.warning(self, "警告", "削除する銘柄を選択してください。")
            return
            
        stock_data = self._stocks_data[selected_row]
        code = stock_data["code"]
        name = stock_data.get("name", code)
        
        reply = QMessageBox.question(
            self, "確認",
            f"銘柄 {code} {name} を削除しますか？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        
        if reply == QMessageBox.StandardButton.Yes:
            self._stocks_data.pop(selected_row)
            self._update_table_view()

    # ----------------------------------------------------------
    # 設定の読み込み / 保存
    # ----------------------------------------------------------
    def load_config(self, config: dict) -> None:
        """設定辞書の値をUIに反映する。"""
        self._chk_always_on_top.setChecked(config.get("always_on_top", True))
        self._key_edit.setText(config.get("boss_key", "ctrl+shift+h"))
        
        # 銘柄情報の読み込み
        self._stocks_data = [dict(s) for s in config.get("stocks", [])]
        self._update_table_view()

    def save_config(self) -> dict:
        """現在のUI状態を設定辞書として返す。"""
        return {
            "always_on_top": self._chk_always_on_top.isChecked(),
            "boss_key": self._key_edit.text(),
            "stocks": self._stocks_data,
        }

    # ----------------------------------------------------------
    # 内部スロット
    # ----------------------------------------------------------
    def _on_save(self) -> None:
        """保存ボタン押下時: シグナルを発火してダイアログを閉じる。"""
        config = self.save_config()
        self.config_changed.emit(config)
        self.accept()
