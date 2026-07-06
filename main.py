# -*- coding: utf-8 -*-
"""
ステルス型 株式・損益トラッキングツール — エントリーポイント
偽装トレイアイコン（歯車）でシステムサービスを装い、
ボスが来た機能やステルスUIを統合管理する。
"""

import sys
import json
import math
import argparse
from pathlib import Path
from typing import Any

from PySide6.QtWidgets import QApplication, QSystemTrayIcon, QMenu
from PySide6.QtGui import QIcon, QPixmap, QPainter, QColor, QAction, QPen, QPolygonF
from PySide6.QtCore import Qt, QSize, QPointF, QSharedMemory, QTimer

from modules.ui_main import StealthWidget
from modules.ui_settings import SettingsDialog
from modules.hotkey_manager import HotkeyManager
from modules.data_fetcher import MockDataFetcher, RSSDataFetcher, YFinanceDataFetcher
from modules.market_speed_manager import MarketSpeedManager
import threading
from modules.data_fetcher import StockData


def _create_initial_stocks(stocks_config: list[dict]) -> list[StockData]:
    """設定から初期表示用の StockData リストを生成する"""
    return [
        StockData(
            code=s["code"],
            name=s.get("name", s["code"]),
            current_price=s["acquisition_price"],
            acquisition_price=s["acquisition_price"],
            quantity=s.get("quantity", 100),
            pnl=0.0,
            pnl_percent=0.0,
            previous_close=s["acquisition_price"],
            day_change=0.0,
            day_change_percent=0.0,
            price_history=[],
            target_price=s.get("target_price"),
            losscut_price=s.get("losscut_price"),
        )
        for s in stocks_config
    ]


# ============================================================
# 定数
# ============================================================
if getattr(sys, "frozen", False):
    _CONFIG_DIR = Path(sys.executable).resolve().parent
else:
    _CONFIG_DIR = Path(__file__).resolve().parent
_CONFIG_PATH = _CONFIG_DIR / "config.json"

# デフォルト設定値
_DEFAULT_CONFIG: dict[str, Any] = {
    "boss_key": "ctrl+shift+h",
    "always_on_top": True,
    "use_mock": False,
    "update_interval_sec": 60,
    "stealth_opacity": 0.2,
    "hover_opacity": 1.0,
    "hide_delay_ms": 300,
    "window_x": 100,
    "window_y": 100,
    "show_acquisition": True,
    "show_target": True,
    "show_losscut": True,
    "chart_interval": "1m",
    "stocks": [
        {
            "code": "7203",
            "name": "トヨタ自動車",
            "acquisition_price": 2800.0,
            "quantity": 100,
            "target_price": 3200.0,
            "losscut_price": 2500.0,
        },
        {
            "code": "9984",
            "name": "SBG",
            "acquisition_price": 6500.0,
            "quantity": 200,
            "target_price": 7500.0,
            "losscut_price": 5800.0,
        },
        {
            "code": "6758",
            "name": "ソニーG",
            "acquisition_price": 13000.0,
            "quantity": 50,
            "target_price": 15000.0,
            "losscut_price": 11500.0,
        },
    ],
}


# ============================================================
# 偽装トレイアイコン生成
# ============================================================
def create_gear_icon() -> QIcon:
    """
    QPainter で 16x16 のグレー歯車アイコンをプログラム的に描画する。
    背景透過、グレー (#888888) の歯車形状（円 + 放射状の歯）。
    """
    size = 16
    pixmap = QPixmap(QSize(size, size))
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    gear_color = QColor("#888888")
    pen = QPen(gear_color)
    pen.setWidthF(0.5)
    painter.setPen(pen)
    painter.setBrush(gear_color)

    cx, cy = size / 2.0, size / 2.0  # 中心座標
    outer_r = 6.5   # 歯の外径
    inner_r = 4.5   # 歯の内径
    teeth = 8       # 歯の数
    tooth_half_angle = math.pi / teeth * 0.55  # 歯の半幅（角度）

    # 歯車のアウトライン（多角形）を生成
    points: list[QPointF] = []
    for i in range(teeth):
        angle = 2.0 * math.pi * i / teeth

        # 歯の頂点（外側）
        a1 = angle - tooth_half_angle
        a2 = angle + tooth_half_angle
        points.append(QPointF(cx + outer_r * math.cos(a1), cy + outer_r * math.sin(a1)))
        points.append(QPointF(cx + outer_r * math.cos(a2), cy + outer_r * math.sin(a2)))

        # 歯と歯の谷（内側）
        gap_angle = 2.0 * math.pi * (i + 0.5) / teeth
        g1 = gap_angle - tooth_half_angle
        g2 = gap_angle + tooth_half_angle
        points.append(QPointF(cx + inner_r * math.cos(g1), cy + inner_r * math.sin(g1)))
        points.append(QPointF(cx + inner_r * math.cos(g2), cy + inner_r * math.sin(g2)))

    painter.drawPolygon(QPolygonF(points))

    # 中心の穴（背景色で抜く）
    painter.setBrush(Qt.GlobalColor.transparent)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
    painter.drawEllipse(QPointF(cx, cy), 2.0, 2.0)

    painter.end()
    return QIcon(pixmap)


# ============================================================
# ConfigManager — config.json の読み書き管理
# ============================================================
class ConfigManager:
    """config.json の読み書きを管理するクラス。"""

    def __init__(self, path: Path = _CONFIG_PATH) -> None:
        self._path = path

    def load(self) -> dict:
        """設定ファイルを読み込む。存在しなければデフォルト値で作成する。"""
        if self._path.exists():
            try:
                with open(self._path, "r", encoding="utf-8") as f:
                    config = json.load(f)
                # デフォルト値で不足キーを補完
                for key, value in _DEFAULT_CONFIG.items():
                    if key not in config:
                        config[key] = value
                return config
            except (json.JSONDecodeError, OSError) as e:
                print(f"[ConfigManager] 設定ファイルの読み込みに失敗: {e}")
                print("[ConfigManager] デフォルト設定を使用します。")
                return dict(_DEFAULT_CONFIG)
        else:
            # 初回起動: デフォルト設定を保存
            self.save(dict(_DEFAULT_CONFIG))
            return dict(_DEFAULT_CONFIG)

    def save(self, config: dict) -> None:
        """設定辞書をJSONファイルに書き出す。"""
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with open(self._path, "w", encoding="utf-8") as f:
                json.dump(config, f, ensure_ascii=False, indent=2)
        except OSError as e:
            print(f"[ConfigManager] 設定ファイルの保存に失敗: {e}")


# ============================================================
# メイン関数
# ============================================================
def main() -> None:
    """アプリケーションのエントリーポイント。"""

    # -------------------------------------------------------
    # 1. argparse で --mock フラグをパース
    # -------------------------------------------------------
    parser = argparse.ArgumentParser(description="ステルス型 株式トラッカー")
    parser.add_argument(
        "--mock",
        action="store_true",
        help="テスト用モックデータフェッチャーを使用する",
    )
    args = parser.parse_args()

    # -------------------------------------------------------
    # 2. QApplication 初期化と多重起動チェック
    # -------------------------------------------------------
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)  # トレイ常駐のため

    shared_memory = QSharedMemory("StealthTracker_SingleInstance_Mutex")
    if not shared_memory.create(1):
        # 既にメモリが確保されている＝起動済みのため、何もせず終了する
        sys.exit(0)

    # -------------------------------------------------------
    # 3. config.json 読み込み
    # -------------------------------------------------------
    config_manager = ConfigManager()
    config = config_manager.load()

    # -------------------------------------------------------
    # 4. モック判定 & DataFetcher 選択
    # -------------------------------------------------------
    use_mock: bool = args.mock or config.get("use_mock", False)
    data_source: str = config.get("data_source", "yfinance")

    if use_mock:
        data_source = "mock"
        config["data_source"] = "mock"

    def create_data_fetcher(source: str):
        if source == "mock":
            return MockDataFetcher(config)
        elif source == "rss":
            return RSSDataFetcher(config)
        else:
            return YFinanceDataFetcher(config)

    def check_and_launch_ms2(source: str, conf: dict) -> None:
        """MarketSpeed IIが必要な場合、起動とログインを非同期で試行する"""
        if source == "rss":
            manager = MarketSpeedManager(conf)
            threading.Thread(target=manager.launch_and_login, daemon=True).start()

    data_fetcher = create_data_fetcher(data_source)
    check_and_launch_ms2(data_source, config)

    # -------------------------------------------------------
    # 6. StealthWidget 生成
    # -------------------------------------------------------
    stealth_widget = StealthWidget()
    stealth_widget.apply_display_settings(config)
    # ウィンドウ位置を config から復元
    stealth_widget.move(
        config.get("window_x", 100),
        config.get("window_y", 100),
    )
    # always_on_top を config から反映
    _apply_always_on_top(stealth_widget, config.get("always_on_top", True))

    # -------------------------------------------------------
    # 7. HotkeyManager 起動準備
    # -------------------------------------------------------
    hotkey_manager = HotkeyManager()
    hotkey_manager.update_hotkey(config.get("boss_key", "ctrl+shift+h"))

    # -------------------------------------------------------
    # 8. QSystemTrayIcon 設定
    # -------------------------------------------------------
    tray_icon = QSystemTrayIcon(create_gear_icon(), app)
    tray_icon.setToolTip("システムサービス")  # 偽装名

    # 設定ダイアログ（遅延生成用に保持）
    settings_dialog = SettingsDialog()

    # --- トグル関数 ---
    def toggle_widget() -> None:
        """ウィジェットの表示/非表示を切り替える。"""
        if stealth_widget.isVisible():
            stealth_widget.hide()
        else:
            stealth_widget.show()
            # ステルスモード（低透明度）で復帰
            stealth_widget.setWindowOpacity(
                config.get("stealth_opacity", 0.2)
            )

    # --- 設定反映関数 ---
    def apply_config(new_config: dict) -> None:
        nonlocal data_fetcher
        """設定変更を各コンポーネントに反映し config.json に保存する。"""
        # always_on_top 反映
        if "always_on_top" in new_config:
            config["always_on_top"] = new_config["always_on_top"]
            _apply_always_on_top(stealth_widget, config["always_on_top"])

        # boss_key 反映
        if "boss_key" in new_config:
            config["boss_key"] = new_config["boss_key"]
            hotkey_manager.update_hotkey(config["boss_key"])

        # パスワード反映
        if "ms2_password" in new_config:
            config["ms2_password"] = new_config["ms2_password"]

        # データソース・チャート期間変更検知
        old_data_source = config.get("data_source", "yfinance")
        new_data_source = new_config.get("data_source", old_data_source)
        
        old_chart_interval = config.get("chart_interval", "1m")
        new_chart_interval = new_config.get("chart_interval", old_chart_interval)
        
        fetcher_changed = False

        if new_data_source != old_data_source or new_chart_interval != old_chart_interval:
            config["data_source"] = new_data_source
            config["chart_interval"] = new_chart_interval
            data_fetcher.stop()
            data_fetcher.data_updated.disconnect(stealth_widget.update_stocks)
            data_fetcher.alert_triggered.disconnect(stealth_widget.on_alert)

            data_fetcher = create_data_fetcher(new_data_source)
            data_fetcher.data_updated.connect(stealth_widget.update_stocks)
            data_fetcher.alert_triggered.connect(stealth_widget.on_alert)
            fetcher_changed = True
            if new_data_source != old_data_source:
                check_and_launch_ms2(new_data_source, config)
                
        # 表示設定反映
        for key in ["show_quantity", "show_acquisition", "show_target", "show_losscut"]:
            if key in new_config:
                config[key] = new_config[key]
        stealth_widget.apply_display_settings(config)

        # stocks 反映
        if "stocks" in new_config:
            config["stocks"] = new_config["stocks"]

        if "stocks" in new_config or fetcher_changed:
            data_fetcher.update_stocks_config(config.get("stocks", []))
            
            if fetcher_changed:
                data_fetcher.start()
            
            # 初期銘柄表示の再作成（DDE更新前でも直前の構成を即座にウィジェットへ適用する）
            updated_stocks = _create_initial_stocks(config.get("stocks", []))
            stealth_widget.update_stocks(updated_stocks)

        # ウィンドウ位置を保存
        pos = stealth_widget.pos()
        config["window_x"] = pos.x()
        config["window_y"] = pos.y()

        # config.json 書き出し
        config_manager.save(config)

    # --- 設定ダイアログ表示関数 ---
    def show_settings() -> None:
        """設定ダイアログを表示する。"""
        settings_dialog.load_config(config)
        settings_dialog.exec()

    # --- 左クリック: 表示トグル ---
    def on_tray_activated(reason: QSystemTrayIcon.ActivationReason) -> None:
        """トレイアイコンのアクティベーション処理。"""
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            toggle_widget()

    tray_icon.activated.connect(on_tray_activated)

    # --- 右クリックメニュー ---
    tray_menu = QMenu()
    # ダークテーマ風スタイル
    tray_menu.setStyleSheet(
        "QMenu { background-color: #2b2b2b; color: #cccccc; border: 1px solid #555; }"
        "QMenu::item:selected { background-color: #3c3c3c; }"
    )

    action_settings = QAction("設定", tray_menu)
    action_settings.triggered.connect(show_settings)
    tray_menu.addAction(action_settings)

    tray_menu.addSeparator()

    action_quit = QAction("終了", tray_menu)
    tray_menu.addAction(action_quit)

    tray_icon.setContextMenu(tray_menu)

    # -------------------------------------------------------
    # 9. シグナル接続
    # -------------------------------------------------------
    # データ更新 → メインウィジェット
    data_fetcher.data_updated.connect(stealth_widget.update_stocks)
    data_fetcher.alert_triggered.connect(stealth_widget.on_alert)

    # ホットキー → 表示トグル
    hotkey_manager.toggled.connect(toggle_widget)

    # チャート期間ローテーション
    def _on_chart_cycle_requested() -> None:
        """右クリック時にチャート期間をローテーションする。"""
        intervals = ["1m", "60m", "1d", "1wk"]
        current = config.get("chart_interval", "1m")
        try:
            next_idx = (intervals.index(current) + 1) % len(intervals)
        except ValueError:
            next_idx = 0
        new_interval = intervals[next_idx]
        
        # 設定を更新し、UIとフェッチャーに反映
        new_config = dict(config)
        new_config["chart_interval"] = new_interval
        apply_config(new_config)
        config_manager.save(config)

    stealth_widget.chart_cycle_requested.connect(_on_chart_cycle_requested)

    # 設定変更 → 反映
    settings_dialog.config_changed.connect(apply_config)

    # 終了アクション
    def on_quit() -> None:
        """アプリ終了時のクリーンアップ。"""
        # ホットキー・データフェッチャーの停止
        hotkey_manager.stop()
        data_fetcher.stop()

        # ウィンドウ位置を config.json に保存
        pos = stealth_widget.pos()
        config["window_x"] = pos.x()
        config["window_y"] = pos.y()
        config_manager.save(config)

        app.quit()

    action_quit.triggered.connect(on_quit)

    # -------------------------------------------------------
    # 10-13. 起動シーケンス
    # -------------------------------------------------------
    # 起動時に config から初期銘柄枠を仮表示（DDE取得前でも中身を表示して最小化を防ぐ）
    initial_stocks = _create_initial_stocks(config.get("stocks", []))
    stealth_widget.update_stocks(initial_stocks)

    # 起動時は一時的にくっきり表示（非ステルス）にして存在をアピールし、2秒後に自動でステルスに戻す
    stealth_widget._fade_to_visible()
    QTimer.singleShot(2000, stealth_widget._fade_to_stealth)

    data_fetcher.start()
    hotkey_manager.start()
    stealth_widget.show()
    tray_icon.show()

    # -------------------------------------------------------
    # モック時: テスト用シミュレーターパネルを表示
    # -------------------------------------------------------
    simulator_panel = None
    if use_mock:
        from tests.test_simulator import SimulatorPanel
        simulator_panel = SimulatorPanel(data_fetcher)  # type: ignore[arg-type]
        simulator_panel.show()

    # -------------------------------------------------------
    # イベントループ開始
    # -------------------------------------------------------
    sys.exit(app.exec())


# ============================================================
# ヘルパー関数
# ============================================================
def _apply_always_on_top(widget: StealthWidget, enabled: bool) -> None:
    """ウィジェットの常に最前面フラグを動的に切り替える。"""
    was_visible = widget.isVisible()
    flags = widget.windowFlags()

    if enabled:
        flags |= Qt.WindowType.WindowStaysOnTopHint
    else:
        flags &= ~Qt.WindowType.WindowStaysOnTopHint

    widget.setWindowFlags(flags)

    # setWindowFlags は hide() するため、表示状態を復元
    if was_visible:
        widget.show()


# ============================================================
# エントリーポイント
# ============================================================
if __name__ == "__main__":
    main()
