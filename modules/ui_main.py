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
    QEasingCurve, QPoint, Slot, QSize, QEvent,
)
from PySide6.QtGui import (
    QPainter, QColor, QFont, QPen, QPolygonF, QMouseEvent,
    QPaintEvent, QEnterEvent,
)

from modules.data_fetcher import StockData


# ---------------------------------------------------------------------------
# フォント設定ヘルパー
# ---------------------------------------------------------------------------
def _create_font(point_size: int = 9) -> QFont:
    """システムフォントを返す (Yu Gothic UI 優先、フォールバック Meiryo UI)"""
    font = QFont("Yu Gothic UI", point_size)
    if not font.exactMatch():
        font = QFont("Meiryo UI", point_size)
    return font


# ===========================================================================
# SparklineWidget — 超軽量スパークライン描画
# ===========================================================================
class SparklineWidget(QWidget):
    """QPainterでシンプルな折れ線チャートを描画する超軽量ウィジェット。

    固定サイズ 60×16px。テキスト行と同じ高さに収まる。
    """

    _FIXED_WIDTH: int = 60
    _FIXED_HEIGHT: int = 16

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        # --- ウィジェット設定 ---
        # self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedSize(self._FIXED_WIDTH, self._FIXED_HEIGHT)

        self._prices: list[float] = []
        self._color: QColor = QColor("#888888")  # デフォルト: 薄いグレー

    # ---- public API ----

    def set_data(self, prices: list[float]) -> None:
        """価格データをセットして再描画をスケジュールする。"""
        self._prices = list(prices)
        self.update()

    def set_color(self, color: QColor) -> None:
        """スパークラインの線色を変更する。"""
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

        # 価格範囲が0の場合（全値同一）は中央に水平線を描く
        if price_range == 0:
            price_range = 1.0

        # 描画ポイントを計算（上下に1pxマージン）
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
        self._label_code.setFixedWidth(180)
        self._label_code.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )

        self._label_price = QLabel("", self)
        self._label_price.setFont(font)
        self._label_price.setFixedWidth(70)
        self._label_price.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )

        self._label_quantity = QLabel("", self)
        self._label_quantity.setFont(font)
        self._label_quantity.setFixedWidth(50)
        self._label_quantity.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )

        self._label_pnl = QLabel("", self)
        self._label_pnl.setFont(font)
        self._label_pnl.setFixedWidth(75)
        self._label_pnl.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )

        self._label_pnl_pct = QLabel("", self)
        self._label_pnl_pct.setFont(font)
        self._label_pnl_pct.setFixedWidth(60)
        self._label_pnl_pct.setAlignment(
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
        layout.addWidget(self._sparkline)
        self.setLayout(layout)

        # --- アラートアニメーション ---
        self._alert_anim: QPropertyAnimation | None = None

        # 初期状態: ステルスモードの色を適用
        self._apply_stealth_colors()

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
        """StockDataに基づいてテキスト・スパークラインを更新する。"""
        self._stock_code = stock.code

        # テキスト更新
        # 銘柄名は長い場合があるので最大4文字に切り詰め
        display_name = stock.name if len(stock.name) <= 4 else stock.name[:4]
        self._label_code.setText(f"{stock.code} {display_name}")
        self._label_price.setText(f"{stock.current_price:,.0f}")

        # 保有数量表示
        self._label_quantity.setText(f"{stock.quantity:,}")

        # 損益表示（プラス時に+記号）
        pnl_text = f"{stock.pnl:+,.0f}"
        self._label_pnl.setText(pnl_text)

        # 損益率%表示
        pnl_pct_text = f"{stock.pnl_percent:+.1f}%"
        self._label_pnl_pct.setText(pnl_pct_text)

        # スパークラインデータ更新
        self._sparkline.set_data(stock.price_history)

        # 色を再適用（損益の正負が変わる可能性があるため）
        self._apply_colors(stock.pnl)

        # アラート判定
        if stock.alert_type:
            self.trigger_alert_fade(stock.alert_type)

    def set_stealth(self, stealth: bool) -> None:
        """ステルスモードの切り替え。"""
        self._is_stealth = stealth
        self._apply_stealth_colors()

    def trigger_alert_fade(self, alert_type: str = "target") -> None:
        """アラート時の背景フェードアニメーションを開始する。

        Args:
            alert_type: "target" (目標到達) または "losscut" (ロスカット)
        """
        # 既存のアニメーションを停止
        if self._alert_anim is not None:
            self._alert_anim.stop()

        # 色の決定
        if alert_type == "target":
            # 青系: rgba(68, 136, 255, alpha)
            base_r, base_g, base_b = 68, 136, 255
        else:
            # 赤系: rgba(255, 68, 68, alpha)
            base_r, base_g, base_b = 255, 68, 68

        color_start = QColor(base_r, base_g, base_b, 0)
        color_peak = QColor(base_r, base_g, base_b, 40)
        color_end = QColor(base_r, base_g, base_b, 0)

        # QPropertyAnimation: 0→40→0 の3秒フェード
        self._alert_anim = QPropertyAnimation(self, b"alert_color")
        self._alert_anim.setDuration(3000)
        self._alert_anim.setStartValue(color_start)
        self._alert_anim.setKeyValueAt(0.5, color_peak)
        self._alert_anim.setEndValue(color_end)
        self._alert_anim.setEasingCurve(QEasingCurve.Type.InOutQuad)
        self._alert_anim.start()

    # ---- private ----

    def _apply_stealth_colors(self) -> None:
        """ステルスモード状態に応じて色を適用する。"""
        if self._is_stealth:
            # ステルス: 全テキストをグレー、スパークライン非表示
            grey = "#666666"
            self._label_code.setStyleSheet(f"color: {grey};")
            self._label_price.setStyleSheet(f"color: {grey};")
            self._label_quantity.setStyleSheet(f"color: {grey};")
            self._label_pnl.setStyleSheet(f"color: {grey};")
            self._label_pnl_pct.setStyleSheet(f"color: {grey};")
            self._sparkline.setVisible(False)
        else:
            # 表示モード: スパークライン表示
            self._sparkline.setVisible(True)
            # 損益に応じた色は _apply_colors で設定
            # コード、価格、数量は白系
            self._label_code.setStyleSheet("color: #e0e0e0;")
            self._label_price.setStyleSheet("color: #e0e0e0;")
            self._label_quantity.setStyleSheet("color: #aaaaaa;")
            # 損益色は現在のテキストから判定
            pnl_text = self._label_pnl.text()
            if pnl_text.startswith("+"):
                self._label_pnl.setStyleSheet("color: #4488ff;")
                self._label_pnl_pct.setStyleSheet("color: #4488ff;")
                self._sparkline.set_color(QColor("#4488ff"))
            elif pnl_text.startswith("-"):
                self._label_pnl.setStyleSheet("color: #ff4444;")
                self._label_pnl_pct.setStyleSheet("color: #ff4444;")
                self._sparkline.set_color(QColor("#ff4444"))
            else:
                self._label_pnl.setStyleSheet("color: #e0e0e0;")
                self._label_pnl_pct.setStyleSheet("color: #e0e0e0;")
                self._sparkline.set_color(QColor("#888888"))

    def _apply_colors(self, pnl: float) -> None:
        """損益値に応じた色を適用する（ステルス状態も考慮）。"""
        if self._is_stealth:
            self._apply_stealth_colors()
            return

        # 表示モード
        self._label_code.setStyleSheet("color: #e0e0e0;")
        self._label_price.setStyleSheet("color: #e0e0e0;")
        self._label_quantity.setStyleSheet("color: #aaaaaa;")

        if pnl >= 0:
            self._label_pnl.setStyleSheet("color: #4488ff;")
            self._label_pnl_pct.setStyleSheet("color: #4488ff;")
            self._sparkline.set_color(QColor("#4488ff"))
        else:
            self._label_pnl.setStyleSheet("color: #ff4444;")
            self._label_pnl_pct.setStyleSheet("color: #ff4444;")
            self._sparkline.set_color(QColor("#ff4444"))


# ===========================================================================
# StealthWidget — ステルスウィンドウ本体
# ===========================================================================
class StealthWidget(QWidget):
    """メインのステルスウィンドウ。

    フレームレス・常に最前面・タスクバー非表示のウィジェット。
    マウスホバーで表示、マウスアウト0.3秒後にステルスへ戻る。
    """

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
        self._layout.setContentsMargins(2, 2, 2, 2)
        self._layout.setSpacing(1)
        self.setLayout(self._layout)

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
        """背景をほぼ透明な色で塗りつぶし、Windowsのコンポジタに描画を強制させる"""
        from PySide6.QtGui import QPainter, QColor
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(0, 0, 0, 128))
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
        for row in self._stock_rows:
            row.set_stealth(False)

    def _fade_to_stealth(self) -> None:
        """ステルスモードへフェード遷移（opacity → 0.2）。"""
        self._animate_opacity(0.2)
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
        """ドラッグ終了。"""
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
