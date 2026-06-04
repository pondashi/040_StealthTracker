# -*- coding: utf-8 -*-
"""
テスト用シミュレーター コントロールパネル
main.py --mock で起動した場合にのみ表示される独立ウィンドウ。
MockDataFetcher のデータを操作してUI動作を検証する。
"""

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QSlider, QComboBox, QGroupBox, QFrame
)
from PySide6.QtCore import Qt


# ============================================================
# ダークテーマスタイルシート
# ============================================================
_DARK_STYLE = """
    QWidget#SimulatorPanel {
        background-color: #2b2b2b;
        color: #cccccc;
    }
    QLabel {
        color: #cccccc;
        font-size: 13px;
    }
    QPushButton {
        background-color: #3c3c3c;
        color: #cccccc;
        border: 1px solid #555555;
        border-radius: 3px;
        padding: 6px 12px;
        font-size: 13px;
    }
    QPushButton:hover {
        background-color: #4a4a4a;
    }
    QPushButton:pressed {
        background-color: #333333;
    }
    QSlider::groove:horizontal {
        border: 1px solid #555555;
        height: 6px;
        background: #3c3c3c;
        border-radius: 3px;
    }
    QSlider::handle:horizontal {
        background: #888888;
        border: 1px solid #555555;
        width: 14px;
        margin: -4px 0;
        border-radius: 7px;
    }
    QComboBox {
        background-color: #3c3c3c;
        color: #cccccc;
        border: 1px solid #555555;
        border-radius: 3px;
        padding: 4px 8px;
        font-size: 13px;
    }
    QComboBox QAbstractItemView {
        background-color: #2b2b2b;
        color: #cccccc;
        selection-background-color: #3c3c3c;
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
"""


# ============================================================
# SimulatorPanel — テスト用コントロールパネル
# ============================================================
class SimulatorPanel(QWidget):
    """
    MockDataFetcher と連携してテストイベントを発火させるための
    独立コントロールパネルウィンドウ。
    """

    def __init__(self, mock_fetcher, parent: QWidget | None = None) -> None:
        """
        Args:
            mock_fetcher: MockDataFetcher インスタンス。
            parent: 親ウィジェット（通常は None）。
        """
        super().__init__(parent)
        self._fetcher = mock_fetcher

        self.setObjectName("SimulatorPanel")
        self.setWindowTitle("テストコントロールパネル")
        self.setFixedSize(300, 250)
        self.setStyleSheet(_DARK_STYLE)

        # 価格ラベル辞書 {銘柄コード: QLabel}
        self._price_labels: dict[str, QLabel] = {}

        self._init_ui()
        self._connect_signals()

    # ----------------------------------------------------------
    # UI構築
    # ----------------------------------------------------------
    def _init_ui(self) -> None:
        """UIレイアウトを組み立てる。"""
        layout = QVBoxLayout(self)
        layout.setSpacing(8)
        layout.setContentsMargins(12, 12, 12, 12)

        # --- 1. 現在の疑似価格表示 ---
        price_group = QGroupBox("現在の疑似価格")
        price_layout = QVBoxLayout()
        price_layout.setSpacing(4)

        # MockDataFetcher から銘柄一覧を取得して表示
        stocks = self._get_stock_list()
        for stock in stocks:
            code = stock.get("code", "----")
            name = stock.get("name", "不明")
            lbl = QLabel(f"{code} {name}: ---")
            lbl.setStyleSheet("font-family: monospace; font-size: 12px;")
            price_layout.addWidget(lbl)
            self._price_labels[code] = lbl

        price_group.setLayout(price_layout)
        layout.addWidget(price_group)

        # --- 2. 銘柄選択コンボボックス ---
        combo_layout = QHBoxLayout()
        combo_label = QLabel("対象銘柄:")
        self._combo_stock = QComboBox()
        for stock in stocks:
            code = stock.get("code", "")
            name = stock.get("name", "")
            self._combo_stock.addItem(f"{code} {name}", userData=code)
        combo_layout.addWidget(combo_label)
        combo_layout.addWidget(self._combo_stock, 1)
        layout.addLayout(combo_layout)

        # --- 3. イベント発火ボタン ---
        btn_layout = QHBoxLayout()

        self._btn_target = QPushButton("目標値到達")
        self._btn_target.setToolTip("選択銘柄の目標値到達イベントを強制発火")
        self._btn_target.clicked.connect(self._on_force_target)

        self._btn_losscut = QPushButton("ロスカット到達")
        self._btn_losscut.setToolTip("選択銘柄のロスカット到達イベントを強制発火")
        self._btn_losscut.setStyleSheet(
            "QPushButton { background-color: #4a2020; }"
            "QPushButton:hover { background-color: #5a3030; }"
        )
        self._btn_losscut.clicked.connect(self._on_force_losscut)

        btn_layout.addWidget(self._btn_target)
        btn_layout.addWidget(self._btn_losscut)
        layout.addLayout(btn_layout)

        # --- 4. 変動速度スライダー ---
        speed_layout = QHBoxLayout()
        speed_label = QLabel("変動速度:")
        self._speed_value_label = QLabel("2.0秒")
        self._slider_speed = QSlider(Qt.Orientation.Horizontal)
        self._slider_speed.setMinimum(5)    # 0.5秒 (×10)
        self._slider_speed.setMaximum(50)   # 5.0秒 (×10)
        self._slider_speed.setValue(20)     # デフォルト 2.0秒
        self._slider_speed.setTickInterval(5)
        self._slider_speed.valueChanged.connect(self._on_speed_changed)

        speed_layout.addWidget(speed_label)
        speed_layout.addWidget(self._slider_speed, 1)
        speed_layout.addWidget(self._speed_value_label)
        layout.addLayout(speed_layout)

        layout.addStretch()

    # ----------------------------------------------------------
    # シグナル接続
    # ----------------------------------------------------------
    def _connect_signals(self) -> None:
        """MockDataFetcher のシグナルに接続して価格表示を更新する。"""
        if hasattr(self._fetcher, "data_updated"):
            self._fetcher.data_updated.connect(self._on_data_updated)

    # ----------------------------------------------------------
    # 銘柄リスト取得
    # ----------------------------------------------------------
    def _get_stock_list(self) -> list[dict]:
        """MockDataFetcher から銘柄リストを取得する。"""
        # MockDataFetcher が config を保持している前提
        if hasattr(self._fetcher, "_config"):
            return self._fetcher._config.get("stocks", [])
        if hasattr(self._fetcher, "config"):
            return self._fetcher.config.get("stocks", [])
        return []

    # ----------------------------------------------------------
    # 選択中の銘柄コードを取得
    # ----------------------------------------------------------
    def _get_selected_code(self) -> str:
        """コンボボックスで選択されている銘柄コードを返す。"""
        return self._combo_stock.currentData() or ""

    # ----------------------------------------------------------
    # スロット: データ更新時の価格表示
    # ----------------------------------------------------------
    def _on_data_updated(self, stock_data: list) -> None:
        """MockDataFetcher からのデータ更新を受けて価格ラベルを更新する。"""
        for item in stock_data:
            # item is StockData object
            code = getattr(item, "code", "")
            if code in self._price_labels:
                name = getattr(item, "name", "")
                price = getattr(item, "current_price", 0.0)
                pnl = getattr(item, "pnl", 0.0)
                # 損益に応じた色
                if pnl > 0:
                    color = "#4488ff"  # 利益: 青
                elif pnl < 0:
                    color = "#ff4444"  # 損失: 赤
                else:
                    color = "#cccccc"  # 変動なし

                self._price_labels[code].setText(
                    f"{code} {name}: ¥{price:,.0f}"
                )
                self._price_labels[code].setStyleSheet(
                    f"font-family: monospace; font-size: 12px; color: {color};"
                )

    # ----------------------------------------------------------
    # スロット: 目標値到達ボタン
    # ----------------------------------------------------------
    def _on_force_target(self) -> None:
        """選択銘柄の目標値到達イベントを強制発火する。"""
        code = self._get_selected_code()
        if code and hasattr(self._fetcher, "force_target_alert"):
            self._fetcher.force_target_alert(code)

    # ----------------------------------------------------------
    # スロット: ロスカット到達ボタン
    # ----------------------------------------------------------
    def _on_force_losscut(self) -> None:
        """選択銘柄のロスカット到達イベントを強制発火する。"""
        code = self._get_selected_code()
        if code and hasattr(self._fetcher, "force_losscut_alert"):
            self._fetcher.force_losscut_alert(code)

    # ----------------------------------------------------------
    # スロット: 変動速度スライダー
    # ----------------------------------------------------------
    def _on_speed_changed(self, value: int) -> None:
        """スライダー変更時に MockDataFetcher の更新間隔を調整する。"""
        interval_sec = value / 10.0  # 0.5〜5.0秒
        self._speed_value_label.setText(f"{interval_sec:.1f}秒")

        # MockDataFetcher の更新間隔を変更
        if hasattr(self._fetcher, "set_update_interval"):
            self._fetcher.set_update_interval(interval_sec)
