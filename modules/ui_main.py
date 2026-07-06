"""
ステルス型メインウィジェット

マウスホバーで表示/非表示を切り替えるステルスUIを提供する。
- SparklineWidget: QPainterによる超軽量スパークライン描画
- StockRowWidget: 1銘柄分の情報行（コード、現在値、損益、スパークライン）
- StealthWidget: ステルスウィンドウ本体（透明度制御、ドラッグ移動、アラート）
"""

from __future__ import annotations

from PySide6.QtWidgets import QWidget, QLabel, QHBoxLayout, QVBoxLayout
from PySide6.QtCore import (
    Qt, QPointF, QTimer, Property, QPropertyAnimation,
    QEasingCurve, QPoint, Slot, QSize, QEvent, Signal,
)
from PySide6.QtGui import (
    QPainter, QColor, QFont, QPen, QPolygonF, QMouseEvent,
    QPaintEvent, QEnterEvent,
)

from modules.data_fetcher import StockData


# ---------------------------------------------------------------------------
# フォント設定ヘルパー
# ---------------------------------------------------------------------------
_cached_fonts: dict[int, QFont] = {}

def _create_font(point_size: int = 9) -> QFont:
    """システムフォントを返す (Yu Gothic UI 優先、フォールバック Meiryo UI)。キャッシュ付き。"""
    if point_size in _cached_fonts:
        return _cached_fonts[point_size]

    font = QFont("Yu Gothic UI", point_size)
    if not font.exactMatch():
        font = QFont("Meiryo UI", point_size)
        
    _cached_fonts[point_size] = font
    return font


# ===========================================================================
# SparklineWidget — 超軽量スパークライン描画
# ===========================================================================
class SparklineWidget(QWidget):
    """QPainterでシンプルな折れ線チャートを描画する超軽量ウィジェット。

    固定サイズ 60×16px。テキスト行と同じ高さに収まる。
    """

    _FIXED_WIDTH: int = 108
    _FIXED_HEIGHT: int = 30

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(self._FIXED_WIDTH, self._FIXED_HEIGHT)

        self._prices: list[float] = []
        self._color: QColor = QColor("#888888")

    # ---- public API ----

    def set_data(self, prices: list[float]) -> None:
        """価格データをセットして再描画をスケジュールする。"""
        self._prices = list(prices)
        self.update()

    def set_color(self, color: QColor) -> None:
        """スパークラインの線色を変更する。"""
        if self._color != color:
            self._color = color
            self.update()

    # ---- サイズヒント ----

    def sizeHint(self) -> QSize:
        return QSize(self._FIXED_WIDTH, self._FIXED_HEIGHT)

    def minimumSizeHint(self) -> QSize:
        return QSize(self._FIXED_WIDTH, self._FIXED_HEIGHT)

    # ---- 描画 ----

    def paintEvent(self, event: QPaintEvent) -> None:
        """価格データをウィジェット領域に正規化して折れ線を描画する。"""
        if len(self._prices) < 2:
            return  # 2点未満なら何も描画しない

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        pen = QPen(self._color, 1.0)
        painter.setPen(pen)

        w = self.width()
        h = self.height()
        n = len(self._prices)

        min_p = min(self._prices)
        max_p = max(self._prices)
        price_range = max_p - min_p

        if price_range == 0:
            price_range = 1.0

        margin_y = 1.0
        draw_h = h - margin_y * 2

        points = QPolygonF()
        for i, price in enumerate(self._prices):
            x = (i / (n - 1)) * w
            y = margin_y + draw_h * (1.0 - (price - min_p) / price_range)
            points.append(QPointF(x, y))

        painter.drawPolyline(points)
        painter.end()


# ===========================================================================
# StockHeaderWidget — 項目名ヘッダー行
# ===========================================================================
class StockHeaderWidget(QWidget):
    """項目名を表示するヘッダーウィジェット。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        font = _create_font(9)
        font.setBold(True)
        
        self._label_code = QLabel("銘柄名", self)
        self._label_code.setFont(font)
        self._label_code.setFixedWidth(190)
        
        self._label_price = QLabel("株価", self)
        self._label_price.setFont(font)
        self._label_price.setFixedWidth(55)
        self._label_price.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        
        self._label_quantity = QLabel("保有数", self)
        self._label_quantity.setFont(font)
        self._label_quantity.setFixedWidth(45)
        self._label_quantity.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        
        self._label_pnl = QLabel("前日比", self)
        self._label_pnl.setFont(font)
        self._label_pnl.setFixedWidth(55)
        self._label_pnl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        
        self._label_pnl_pct = QLabel("(%)", self)
        self._label_pnl_pct.setFont(font)
        self._label_pnl_pct.setFixedWidth(50)
        self._label_pnl_pct.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        
        self._label_acquisition = QLabel("取得単価", self)
        self._label_acquisition.setFont(font)
        self._label_acquisition.setFixedWidth(60)
        self._label_acquisition.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        
        self._label_target = QLabel("目標値", self)
        self._label_target.setFont(font)
        self._label_target.setFixedWidth(60)
        self._label_target.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        
        self._label_losscut = QLabel("ロスカット", self)
        self._label_losscut.setFont(font)
        self._label_losscut.setFixedWidth(60)
        self._label_losscut.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        
        self._label_chart = QLabel("チャート", self)
        self._label_chart.setFont(font)
        self._label_chart.setFixedWidth(108)
        self._label_chart.setAlignment(Qt.AlignmentFlag.AlignCenter)
        
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        layout.addWidget(self._label_code)
        layout.addWidget(self._label_price)
        layout.addWidget(self._label_quantity)
        layout.addWidget(self._label_pnl)
        layout.addWidget(self._label_pnl_pct)
        layout.addWidget(self._label_acquisition)
        layout.addWidget(self._label_target)
        layout.addWidget(self._label_losscut)
        layout.addWidget(self._label_chart)
        self.setLayout(layout)
        
        self.set_stealth(True)
        
    def set_stealth(self, stealth: bool) -> None:
        color = "#666666" if stealth else "#aaaaaa"
        self.setStyleSheet(f"color: {color};")
        self._label_chart.setVisible(not stealth)
        
    def apply_display_settings(self, config: dict) -> None:
        self._label_quantity.setVisible(config.get("show_quantity", True))
        self._label_acquisition.setVisible(config.get("show_acquisition", True))
        self._label_target.setVisible(config.get("show_target", True))
        self._label_losscut.setVisible(config.get("show_losscut", True))
        
        # チャート期間表示の更新
        interval = config.get("chart_interval", "1m")
        interval_map = {
            "1m": "1分足",
            "60m": "60分足",
            "1d": "日足",
            "1wk": "週足"
        }
        text = interval_map.get(interval, "1分足")
        self._label_chart.setText(f"チャート ({text})")


# ===========================================================================
# StockRowWidget — 1銘柄分の情報行
# ===========================================================================
class StockRowWidget(QWidget):
    """1銘柄分の情報を1行で表示するウィジェット。

    レイアウト: [銘柄コード+名前] [現在値] [保有数量] [損益額] [損益率%] [スパークライン]
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        # self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

        self._stock_code: str = ""
        self._is_stealth: bool = True  # 起動時はステルスモード
        self._alert_color_value: QColor = QColor(0, 0, 0, 0)  # 透明

        # --- フォント ---
        font = _create_font(10)

        # --- ラベル群 ---
        self._label_code = QLabel("", self)
        self._label_code.setFont(font)
        self._label_code.setFixedWidth(190)
        self._label_code.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )

        self._label_price = QLabel("", self)
        self._label_price.setFont(font)
        self._label_price.setFixedWidth(55)
        self._label_price.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )

        self._label_quantity = QLabel("", self)
        self._label_quantity.setFont(font)
        self._label_quantity.setFixedWidth(45)
        self._label_quantity.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )

        self._label_pnl = QLabel("", self)
        self._label_pnl.setFont(font)
        self._label_pnl.setFixedWidth(55)
        self._label_pnl.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )

        self._label_pnl_pct = QLabel("", self)
        self._label_pnl_pct.setFont(font)
        self._label_pnl_pct.setFixedWidth(50)
        self._label_pnl_pct.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        
        self._label_acquisition = QLabel("", self)
        self._label_acquisition.setFont(font)
        self._label_acquisition.setFixedWidth(60)
        self._label_acquisition.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        
        self._label_target = QLabel("", self)
        self._label_target.setFont(font)
        self._label_target.setFixedWidth(60)
        self._label_target.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        
        self._label_losscut = QLabel("", self)
        self._label_losscut.setFont(font)
        self._label_losscut.setFixedWidth(60)
        self._label_losscut.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )

        self._sparkline = SparklineWidget(self)

        # --- レイアウト ---
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        layout.addWidget(self._label_code)
        layout.addWidget(self._label_price)
        layout.addWidget(self._label_quantity)
        layout.addWidget(self._label_pnl)
        layout.addWidget(self._label_pnl_pct)
        layout.addWidget(self._label_acquisition)
        layout.addWidget(self._label_target)
        layout.addWidget(self._label_losscut)
        layout.addWidget(self._sparkline)
        self.setLayout(layout)

        # --- アラートアニメーション (キャッシュ) ---
        self._alert_anim: QPropertyAnimation | None = None
        self._current_alert_type: str = ""

        # --- スタイルキャッシュ ---
        self._current_style_state: str = ""

        # 初期状態: ステルスモードの色を適用
        self._apply_stealth_colors()

    # ---- ユーティリティ ----
    def _set_label_text_if_changed(self, label: QLabel, text: str) -> None:
        """文字列が変更された場合のみsetTextを呼ぶ（再描画負荷の軽減）"""
        if label.text() != text:
            label.setText(text)

    # ---- alert_color QProperty (QPropertyAnimation 用) ----

    def _get_alert_color(self) -> QColor:
        return self._alert_color_value

    def _set_alert_color(self, color: QColor) -> None:
        self._alert_color_value = color
        self.update()  # 再描画

    alert_color = Property(
        QColor, _get_alert_color, _set_alert_color  # type: ignore[arg-type]
    )

    # ---- 描画 (アラート背景) ----

    def paintEvent(self, event: QPaintEvent) -> None:
        """アラート発動時に背景として alert_color で矩形を塗る。"""
        if self._alert_color_value.alpha() > 0:
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
            painter.fillRect(self.rect(), self._alert_color_value)
            painter.end()
        super().paintEvent(event)

    # ---- public API ----

    def update_data(self, stock: StockData) -> None:
        """StockDataに基づいてテキスト・スパークラインを更新する。差分更新による最適化。"""
        self._stock_code = stock.code

        display_name = stock.name if len(stock.name) <= 13 else stock.name[:13]
        self._set_label_text_if_changed(self._label_code, f"{stock.code} {display_name}")
        self._set_label_text_if_changed(self._label_price, f"{stock.current_price:,.0f}")
        self._set_label_text_if_changed(self._label_quantity, f"{stock.quantity:,}")

        pnl_text = f"{stock.day_change:+,.0f}"
        self._set_label_text_if_changed(self._label_pnl, pnl_text)

        pnl_pct_text = f"{stock.day_change_percent:+.1f}%"
        self._set_label_text_if_changed(self._label_pnl_pct, pnl_pct_text)
        
        self._set_label_text_if_changed(self._label_acquisition, f"{stock.acquisition_price:,.0f}")
        self._set_label_text_if_changed(self._label_target, f"{stock.target_price:,.0f}" if stock.target_price else "-")
        self._set_label_text_if_changed(self._label_losscut, f"{stock.losscut_price:,.0f}" if stock.losscut_price else "-")

        # スパークラインデータ更新
        self._sparkline.set_data(stock.price_history)

        # 色を再適用（前日比の正負が変わる可能性があるため）
        self._apply_colors(stock.day_change)

        # アラート判定
        if stock.alert_type:
            self.trigger_alert_fade(stock.alert_type)

    def set_stealth(self, stealth: bool) -> None:
        """ステルスモードの切り替え。"""
        self._is_stealth = stealth
        self._apply_stealth_colors()

    def apply_display_settings(self, config: dict) -> None:
        """設定に応じて列の表示/非表示を切り替える。"""
        self._label_quantity.setVisible(config.get("show_quantity", True))
        self._label_acquisition.setVisible(config.get("show_acquisition", True))
        self._label_target.setVisible(config.get("show_target", True))
        self._label_losscut.setVisible(config.get("show_losscut", True))

    def trigger_alert_fade(self, alert_type: str = "target") -> None:
        """アラート時の背景フェードアニメーションを開始する。アニメーションインスタンスは再利用する。"""
        if self._alert_anim is not None:
            self._alert_anim.stop()

        # アニメーションインスタンスが未生成、または種類が変わった場合は再設定
        if self._alert_anim is None or self._current_alert_type != alert_type:
            if alert_type == "target":
                base_r, base_g, base_b = 68, 136, 255
            else:
                base_r, base_g, base_b = 255, 68, 68

            color_start = QColor(base_r, base_g, base_b, 0)
            color_peak = QColor(base_r, base_g, base_b, 40)
            color_end = QColor(base_r, base_g, base_b, 0)

            if self._alert_anim is None:
                self._alert_anim = QPropertyAnimation(self, b"alert_color")
                self._alert_anim.setDuration(3000)
                self._alert_anim.setEasingCurve(QEasingCurve.Type.InOutQuad)
                
            self._alert_anim.setStartValue(color_start)
            self._alert_anim.setKeyValueAt(0.5, color_peak)
            self._alert_anim.setEndValue(color_end)
            
            self._current_alert_type = alert_type

        self._alert_anim.start()

    # ---- private ----

    def _apply_stealth_colors(self) -> None:
        """ステルスモード状態に応じて色を適用する。差分更新。"""
        if self._is_stealth:
            target_state = "stealth"
            if self._current_style_state != target_state:
                grey = "#666666"
                self._label_code.setStyleSheet(f"color: {grey};")
                self._label_price.setStyleSheet(f"color: {grey};")
                self._label_quantity.setStyleSheet(f"color: {grey};")
                self._label_pnl.setStyleSheet(f"color: {grey};")
                self._label_pnl_pct.setStyleSheet(f"color: {grey};")
                self._label_acquisition.setStyleSheet(f"color: {grey};")
                self._label_target.setStyleSheet(f"color: {grey};")
                self._label_losscut.setStyleSheet(f"color: {grey};")
                self._sparkline.setVisible(False)
                self._current_style_state = target_state
        else:
            # 表示モードへの切り替え時は、_apply_colors で設定されるためここでは状態リセットのみ
            self._sparkline.setVisible(True)
            self._current_style_state = ""
            pnl_text = self._label_pnl.text()
            if pnl_text.startswith("+"):
                self._apply_colors(1.0)
            elif pnl_text.startswith("-"):
                self._apply_colors(-1.0)
            else:
                self._apply_colors(0.0)

    def _apply_colors(self, pnl: float) -> None:
        """損益値に応じた色を適用する（差分更新）。"""
        if self._is_stealth:
            self._apply_stealth_colors()
            return

        target_state = "plus" if pnl >= 0 else "minus"
        if self._current_style_state == target_state:
            return

        self._label_code.setStyleSheet("color: #e0e0e0;")
        self._label_price.setStyleSheet("color: #e0e0e0;")
        self._label_quantity.setStyleSheet("color: #aaaaaa;")
        self._label_acquisition.setStyleSheet("color: #aaaaaa;")
        self._label_target.setStyleSheet("color: #aaaaaa;")
        self._label_losscut.setStyleSheet("color: #aaaaaa;")

        if target_state == "plus":
            self._label_pnl.setStyleSheet("color: #4488ff;")
            self._label_pnl_pct.setStyleSheet("color: #4488ff;")
            self._sparkline.set_color(QColor("#4488ff"))
        else:
            self._label_pnl.setStyleSheet("color: #ff4444;")
            self._label_pnl_pct.setStyleSheet("color: #ff4444;")
            self._sparkline.set_color(QColor("#ff4444"))
            
        self._current_style_state = target_state


# ===========================================================================
# StealthWidget — ステルスウィンドウ本体
# ===========================================================================
class StealthWidget(QWidget):
    """メインのステルスウィンドウ。

    フレームレス・常に最前面・タスクバー非表示のウィジェット。
    マウスホバーで表示、マウスアウト0.3秒後にステルスへ戻る。
    """
    
    chart_cycle_requested = Signal()  # 右クリック等によるチャート期間変更要求

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)

        # ウィンドウフラグ設定
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool  # タスクバーに表示されない
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

        # --- レイアウト ---
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(4, 4, 4, 4)
        self._layout.setSpacing(6)
        self.setLayout(self._layout)
        
        # --- ヘッダー行 ---
        self._header = StockHeaderWidget(self)
        self._layout.addWidget(self._header)

        # --- 銘柄行ウィジェットリスト ---
        self._stock_rows: list[StockRowWidget] = []

        # --- ドラッグ移動用 ---
        self._drag_pos: QPoint | None = None

        # --- ステルスタイマー ---
        self._stealth_timer = QTimer(self)
        self._stealth_timer.setSingleShot(True)
        self._stealth_timer.setInterval(500)  # 0.5秒
        self._stealth_timer.timeout.connect(self._on_stealth_timer)

        # --- 透明度アニメーション ---
        self._opacity_anim: QPropertyAnimation | None = None

        # --- 起動時はステルスモード ---
        self.setWindowOpacity(0.2)

    def paintEvent(self, event) -> None:
        """背景を黒で塗りつぶす（透明度は windowOpacity が管理）"""
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(10, 10, 10, 255))
        painter.end()
        super().paintEvent(event)

    # ---- ステルスロジック ----

    def enterEvent(self, event: QEnterEvent) -> None:
        """マウスホバー検知 → 表示モードへ遷移。"""
        self._stealth_timer.stop()
        self._fade_to_visible()
        super().enterEvent(event)

    def leaveEvent(self, event: QEvent) -> None:
        """マウスアウト検知 → 0.5秒タイマー開始。"""
        # If called with a non-QEvent (e.g., unit test), create a proper QEvent
        if not isinstance(event, QEvent):
            event = QEvent(QEvent.Type.Leave)
        self._stealth_timer.start()
        super().leaveEvent(event)

    def _on_stealth_timer(self) -> None:
        """タイマー発火: マウスがまだウィジェット外にいればステルスへ戻る。"""
        # マウス位置を確認（ウィジェット内にいる場合はステルスにしない）
        if not self.underMouse():
            self._fade_to_stealth()

    def _fade_to_visible(self) -> None:
        """表示モードへフェード遷移（opacity → 1.0）。"""
        self._animate_opacity(1.0)
        self._header.set_stealth(False)
        for row in self._stock_rows:
            row.set_stealth(False)

    def _fade_to_stealth(self) -> None:
        """ステルスモードへフェード遷移（opacity → 0.2）。"""
        self._animate_opacity(0.2)
        self._header.set_stealth(True)
        for row in self._stock_rows:
            row.set_stealth(True)

    def _animate_opacity(self, target: float) -> None:
        """windowOpacityをアニメーション付きで変更する。

        Args:
            target: 目標の透明度 (0.0〜1.0)
        """
        if self._opacity_anim is not None:
            self._opacity_anim.stop()

        self._opacity_anim = QPropertyAnimation(self, b"windowOpacity")
        self._opacity_anim.setDuration(150)
        self._opacity_anim.setStartValue(self.windowOpacity())
        self._opacity_anim.setEndValue(target)
        self._opacity_anim.setEasingCurve(QEasingCurve.Type.InOutQuad)
        self._opacity_anim.start()

    # ---- ドラッグ移動 ----

    def mousePressEvent(self, event: QMouseEvent) -> None:
        """ドラッグ開始位置を記録する。"""
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.pos()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        """ウィンドウをドラッグ移動する。"""
        if self._drag_pos is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_pos)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        """ドラッグ終了 または 右クリック判定。"""
        if event.button() == Qt.MouseButton.RightButton:
            # 右クリックでチャート期間の変更を要求
            self.chart_cycle_requested.emit()
            
        self._drag_pos = None
        super().mouseReleaseEvent(event)

    # ---- public API ----

    def update_stocks(self, stocks: list[StockData]) -> None:
        """銘柄データリストで全行を更新する。

        StockRowWidgetの数が足りなければ動的に追加する。

        Args:
            stocks: 更新する銘柄データのリスト
        """
        # 行が足りなければ追加
        while len(self._stock_rows) < len(stocks):
            row = StockRowWidget(self)
            # 現在のステルス状態を引き継ぐ
            is_stealth = self.windowOpacity() < 0.5
            row.set_stealth(is_stealth)
            if hasattr(self, '_current_config'):
                row.apply_display_settings(self._current_config)
            self._layout.addWidget(row)
            self._stock_rows.append(row)

        # 各行を更新
        for i, stock in enumerate(stocks):
            self._stock_rows[i].update_data(stock)

        # 余分な行は非表示
        for i in range(len(stocks), len(self._stock_rows)):
            self._stock_rows[i].setVisible(False)

        # 表示中の行を表示
        for i in range(len(stocks)):
            self._stock_rows[i].setVisible(True)

    def apply_display_settings(self, config: dict) -> None:
        """表示設定を反映する。"""
        self._current_config = config
        self._header.apply_display_settings(config)
        for row in self._stock_rows:
            row.apply_display_settings(config)
            
    def set_always_on_top(self, enabled: bool) -> None:
        """WindowStaysOnTopHint フラグを動的に切り替える。

        Args:
            enabled: True で常に最前面、False で通常
        """
        flags = self.windowFlags()
        if enabled:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        else:
            flags &= ~Qt.WindowType.WindowStaysOnTopHint  # type: ignore[assignment]
        self.setWindowFlags(flags)
        self.show()  # setWindowFlags後に再表示が必要

    @Slot(str, str)
    def on_alert(self, code: str, alert_type: str) -> None:
        """外部からアラートを受けるスロット。

        該当銘柄の StockRowWidget の trigger_alert_fade を呼び出す。

        Args:
            code: 銘柄コード (例: "7203")
            alert_type: "target" (目標到達) または "losscut" (ロスカット)
        """
        for row in self._stock_rows:
            if row._stock_code == code:
                row.trigger_alert_fade(alert_type)
                break
