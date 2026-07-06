"""データ取得モジュール

MarketSpeed II RSS からのリアルタイム株価取得、
およびテスト用モックデータ生成機能を提供する。
"""

import ctypes
import ctypes.wintypes
import json
import logging
import os
import random
import struct
import sys
from abc import abstractmethod
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import yfinance as yf

from PySide6.QtCore import QObject, QTimer, Signal

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# データクラス定義
# ---------------------------------------------------------------------------

@dataclass
class StockData:
    """個別銘柄の株価・損益情報を保持するデータクラス"""

    code: str                          # 銘柄コード (例: '7203')
    name: str                          # 銘柄名
    current_price: float               # 現在値
    acquisition_price: float           # 取得価格
    quantity: int                      # 保有数量
    pnl: float                         # 損益額 (current - acquisition) * quantity
    pnl_percent: float                 # 損益率 %
    previous_close: float | None = None # 前日終値
    day_change: float = 0.0             # 前日比 (額)
    day_change_percent: float = 0.0     # 前日比 (%)
    price_history: list[float] = field(default_factory=list)  # 直近の価格履歴（スパークライン用、最大60点）
    target_price: float | None = None  # 目標値
    losscut_price: float | None = None # ロスカット値
    alert_type: str | None = None      # 'target' / 'losscut' / None


# ---------------------------------------------------------------------------
# 基底クラス
# ---------------------------------------------------------------------------

class DataFetcherBase(QObject):
    """データ取得の抽象基底クラス

    サブクラスは start() / stop() を実装し、
    データ更新時に data_updated シグナル、
    アラート発生時に alert_triggered シグナルを発行する。
    """

    # list[StockData] を引数として発行
    data_updated = Signal(list)
    # (銘柄コード, alert_type) を引数として発行
    alert_triggered = Signal(str, str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)

    @abstractmethod
    def start(self) -> None:
        """データ取得を開始する"""
        ...

    @abstractmethod
    def stop(self) -> None:
        """データ取得を停止する"""
        ...

    @abstractmethod
    def update_stocks_config(self, stocks_config: list[dict]) -> None:
        """銘柄構成を動的に更新する"""
        ...

    def _create_stock_data(
        self,
        code: str,
        name: str,
        current_price: float,
        acquisition_price: float,
        quantity: int,
        previous_close: float | None,
        price_history: list[float],
        target_price: float | None,
        losscut_price: float | None,
    ) -> StockData:
        """共通の計算処理を用いてStockDataを生成する"""
        pnl = (current_price - acquisition_price) * quantity
        pnl_percent = ((current_price - acquisition_price) / acquisition_price) * 100.0 if acquisition_price != 0 else 0.0
        
        prev_close_val = previous_close if previous_close is not None else acquisition_price
        day_change = current_price - prev_close_val
        day_change_percent = (day_change / prev_close_val) * 100.0 if prev_close_val != 0 else 0.0

        alert_type: str | None = None
        if target_price is not None and current_price >= target_price:
            alert_type = "target"
        elif losscut_price is not None and current_price <= losscut_price:
            alert_type = "losscut"

        return StockData(
            code=code,
            name=name,
            current_price=round(current_price, 1),
            acquisition_price=acquisition_price,
            quantity=quantity,
            pnl=round(pnl, 1),
            pnl_percent=round(pnl_percent, 2),
            previous_close=prev_close_val,
            day_change=round(day_change, 1),
            day_change_percent=round(day_change_percent, 2),
            price_history=list(price_history),
            target_price=target_price,
            losscut_price=losscut_price,
            alert_type=alert_type,
        )


# ---------------------------------------------------------------------------
# 設定ファイル読み込みヘルパー
# ---------------------------------------------------------------------------

def _load_config(config_path: str | Path | dict | None = None) -> dict:
    """config.json を読み込んで辞書として返す

    Args:
        config_path: 設定ファイルパスまたは設定辞書。Noneの場合はプロジェクトルート of config.json を使用。

    Returns:
        設定辞書
    """
    if isinstance(config_path, dict):
        return config_path

    if config_path is None:
        if getattr(sys, "frozen", False):
            config_path = Path(sys.executable).resolve().parent / "config.json"
        else:
            # modules/ の親ディレクトリ (プロジェクトルート) を基準にする
            config_path = Path(__file__).resolve().parent.parent / "config.json"
    else:
        config_path = Path(config_path)

    try:
        with open(config_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        logger.error("設定ファイルが見つかりません: %s", config_path)
        return {"stocks": []}
    except json.JSONDecodeError as e:
        logger.error("設定ファイルのJSON解析に失敗: %s", e)
        return {"stocks": []}


# ---------------------------------------------------------------------------
# モックデータフェッチャー
# ---------------------------------------------------------------------------

class MockDataFetcher(DataFetcherBase):
    """テスト用モックデータフェッチャー

    ランダムウォークアルゴリズムで価格を変動させ、
    2秒ごとに data_updated シグナルを発行する。
    """

    # スパークライン用の最大履歴保持数
    MAX_HISTORY_POINTS: int = 60

    def __init__(
        self,
        config_path: str | Path | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)

        config = _load_config(config_path)
        stocks_config: list[dict] = config.get("stocks", [])

        # 銘柄ごとの内部状態を初期化
        self._stocks_state: dict[str, dict] = {}
        for stock_cfg in stocks_config:
            code = stock_cfg["code"]
            self._stocks_state[code] = {
                "code": code,
                "name": stock_cfg.get("name", code),
                "acquisition_price": stock_cfg["acquisition_price"],
                "quantity": stock_cfg.get("quantity", 100),
                "current_price": stock_cfg["acquisition_price"],  # 取得価格を初期値とする
                "previous_close": round(stock_cfg["acquisition_price"] * random.uniform(0.95, 1.05), 1), # モックの前日終値
                "price_history": [],
                "target_price": stock_cfg.get("target_price"),
                "losscut_price": stock_cfg.get("losscut_price"),
                "alerted_target": False,   # 目標値アラート発火済みフラグ
                "alerted_losscut": False,  # ロスカットアラート発火済みフラグ
            }

        # 2秒間隔の更新タイマー
        self._timer = QTimer(self)
        self._timer.setInterval(2000)
        self._timer.timeout.connect(self._update)

    # -----------------------------------------------------------------------
    # public API
    # -----------------------------------------------------------------------

    def start(self) -> None:
        """モックデータの定期更新を開始する"""
        logger.info("MockDataFetcher: データ更新を開始します (2秒間隔)")
        # 初回データを即座に発行
        self._update()
        self._timer.start()

    def stop(self) -> None:
        """モックデータの定期更新を停止する"""
        self._timer.stop()
        logger.info("MockDataFetcher: データ更新を停止しました")

    def update_stocks_config(self, stocks_config: list[dict]) -> None:
        """銘柄構成を動的に更新する（既存銘柄の履歴・現在値は引き継ぐ）"""
        new_state: dict[str, dict] = {}
        for stock_cfg in stocks_config:
            code = stock_cfg["code"]
            # 既存の銘柄があれば状態を引き継ぐ
            if code in self._stocks_state:
                old_state = self._stocks_state[code]
                new_state[code] = {
                    "code": code,
                    "name": stock_cfg.get("name", code),
                    "acquisition_price": stock_cfg["acquisition_price"],
                    "quantity": stock_cfg.get("quantity", 100),
                    "current_price": old_state["current_price"],
                    "previous_close": old_state.get("previous_close", round(stock_cfg["acquisition_price"] * random.uniform(0.95, 1.05), 1)),
                    "price_history": old_state["price_history"],
                    "target_price": stock_cfg.get("target_price"),
                    "losscut_price": stock_cfg.get("losscut_price"),
                    "alerted_target": old_state.get("alerted_target", False),
                    "alerted_losscut": old_state.get("alerted_losscut", False),
                }
            else:
                new_state[code] = {
                    "code": code,
                    "name": stock_cfg.get("name", code),
                    "acquisition_price": stock_cfg["acquisition_price"],
                    "quantity": stock_cfg.get("quantity", 100),
                    "current_price": stock_cfg["acquisition_price"],  # 初期値は取得価格
                    "previous_close": round(stock_cfg["acquisition_price"] * random.uniform(0.95, 1.05), 1),
                    "price_history": [],
                    "target_price": stock_cfg.get("target_price"),
                    "losscut_price": stock_cfg.get("losscut_price"),
                    "alerted_target": False,
                    "alerted_losscut": False,
                }
        self._stocks_state = new_state
        # 即時に最新データをシグナル経由で通知
        self._emit_data()

    def set_update_interval(self, interval_sec: float) -> None:
        """モックデータの更新間隔を変更する"""
        interval_ms = int(interval_sec * 1000)
        self._timer.setInterval(interval_ms)
        logger.info("MockDataFetcher: 更新間隔を %.1f 秒に変更しました", interval_sec)

    def force_target_alert(self, code: str) -> None:
        """テスト用: 指定銘柄の目標値アラートを強制発火する

        Args:
            code: 銘柄コード
        """
        state = self._stocks_state.get(code)
        if state is None:
            logger.warning("MockDataFetcher: 銘柄コード '%s' が見つかりません", code)
            return

        target = state.get("target_price")
        if target is not None:
            # 現在値を目標値に強制設定
            state["current_price"] = target
            logger.info("MockDataFetcher: '%s' の目標値アラートを強制発火", code)
            self.alert_triggered.emit(code, "target")
        else:
            logger.warning("MockDataFetcher: '%s' に目標値が設定されていません", code)

        # 強制発火後にデータ更新を発行
        self._emit_data()

    def force_losscut_alert(self, code: str) -> None:
        """テスト用: 指定銘柄のロスカットアラートを強制発火する

        Args:
            code: 銘柄コード
        """
        state = self._stocks_state.get(code)
        if state is None:
            logger.warning("MockDataFetcher: 銘柄コード '%s' が見つかりません", code)
            return

        losscut = state.get("losscut_price")
        if losscut is not None:
            # 現在値をロスカット値に強制設定
            state["current_price"] = losscut
            logger.info("MockDataFetcher: '%s' のロスカットアラートを強制発火", code)
            self.alert_triggered.emit(code, "losscut")
        else:
            logger.warning("MockDataFetcher: '%s' にロスカット値が設定されていません", code)

        # 強制発火後にデータ更新を発行
        self._emit_data()

    # -----------------------------------------------------------------------
    # private
    # -----------------------------------------------------------------------

    def _update(self) -> None:
        """タイマーコールバック: 全銘柄の価格をランダムウォークで更新する"""
        for state in self._stocks_state.values():
            self._random_walk(state)
            self._check_alerts(state)

        self._emit_data()

    def _random_walk(self, state: dict) -> None:
        """ランダムウォークで価格を変動させる

        変動幅は現在価格の ±0.5% 程度とし、
        0 以下にならないよう下限をガードする。
        """
        current = state["current_price"]
        # 変動率: -0.5% ～ +0.5%
        change_rate = random.uniform(-0.005, 0.005)
        new_price = current * (1.0 + change_rate)
        # 価格が0以下にならないようガード（最低1円）
        new_price = max(new_price, 1.0)
        # 小数第1位で丸める（株価らしい精度）
        new_price = round(new_price, 1)

        state["current_price"] = new_price

        # 価格履歴に追加（最大60点）
        history: list[float] = state["price_history"]
        history.append(new_price)
        if len(history) > self.MAX_HISTORY_POINTS:
            del history[: len(history) - self.MAX_HISTORY_POINTS]

    def _check_alerts(self, state: dict) -> None:
        """目標値・ロスカット値への到達を確認し、アラートを発行する"""
        code = state["code"]
        current = state["current_price"]

        # 目標値チェック
        target = state.get("target_price")
        if target is not None and not state["alerted_target"]:
            if current >= target:
                state["alerted_target"] = True
                logger.info("アラート: '%s' が目標値 %.1f に到達 (現在値: %.1f)",
                            code, target, current)
                self.alert_triggered.emit(code, "target")

        # ロスカット値チェック
        losscut = state.get("losscut_price")
        if losscut is not None and not state["alerted_losscut"]:
            if current <= losscut:
                state["alerted_losscut"] = True
                logger.info("アラート: '%s' がロスカット値 %.1f に到達 (現在値: %.1f)",
                            code, losscut, current)
                self.alert_triggered.emit(code, "losscut")

        # 価格が目標値/ロスカット値から離れたらフラグをリセット
        # （再度到達時にアラートを再発行するため）
        if target is not None and state["alerted_target"] and current < target * 0.99:
            state["alerted_target"] = False
        if losscut is not None and state["alerted_losscut"] and current > losscut * 1.01:
            state["alerted_losscut"] = False

    def _emit_data(self) -> None:
        """現在の全銘柄データを StockData リストとして data_updated シグナルで発行する"""
        stock_data_list: list[StockData] = []

        for state in self._stocks_state.values():
            stock_data = self._create_stock_data(
                code=state["code"],
                name=state["name"],
                current_price=state["current_price"],
                acquisition_price=state["acquisition_price"],
                quantity=state["quantity"],
                previous_close=state.get("previous_close"),
                price_history=state["price_history"],
                target_price=state.get("target_price"),
                losscut_price=state.get("losscut_price"),
            )
            stock_data_list.append(stock_data)

        self.data_updated.emit(stock_data_list)


# ---------------------------------------------------------------------------
# RSS (DDE通信) データフェッチャー
# ---------------------------------------------------------------------------

class RSSDataFetcher(DataFetcherBase):
    """MarketSpeed II RSS (DDE通信) を使用した株価データフェッチャー

    Windows DDE API (DDEML) を ctypes 経由で呼び出し、
    MarketSpeed II RSS からリアルタイム株価を取得する。

    Windowsプラットフォーム以外や DDE 接続失敗時は
    安全にフォールバックし、クラッシュしない。
    """

    # DDE定数
    _CF_TEXT: int = 1
    _CP_WINANSI: int = 1004
    _CP_WINUNICODE: int = 1200
    _XCLASS_FLAGS: int = 0x4000
    _XTYP_REQUEST: int = 0x00B0 | _XCLASS_FLAGS
    _DMLERR_NO_ERROR: int = 0
    _APPCMD_CLIENTONLY: int = 0x00000010
    _MF_HSZ_INFO: int = 0x01000000
    _TIMEOUT: int = 1000  # 1秒タイムアウト (UIフリーズ防止)

    # スパークライン用の最大履歴保持数
    MAX_HISTORY_POINTS: int = 60

    def __init__(
        self,
        config_path: str | Path | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)

        config = _load_config(config_path)
        stocks_config: list[dict] = config.get("stocks", [])
        update_interval = config.get("update_interval_sec", 60)

        # 銘柄設定の保持
        self._stocks_config: list[dict] = stocks_config

        # 銘柄ごとの価格履歴
        self._price_histories: dict[str, list[float]] = {
            s["code"]: [] for s in stocks_config
        }
        # 前回の価格（初回更新前はNone）
        self._last_prices: dict[str, float | None] = {
            s["code"]: None for s in stocks_config
        }
        self._previous_closes: dict[str, float | None] = {
            s["code"]: None for s in stocks_config
        }

        # DDE関連の状態
        self._dde_available: bool = False
        self._inst_id: ctypes.wintypes.DWORD = ctypes.wintypes.DWORD(0)
        self._service_hsz: int = 0
        self._topic_hszs: dict[str, int] = {}
        self._conversations: dict[str, int] = {}
        self._item_hsz: int = 0
        self._prev_close_hsz: int = 0
        self._user32: ctypes.WinDLL | None = None
        self._dde_callback_func: ctypes.CFUNCTYPE | None = None  # prevent GC

        # 更新タイマー（1分間隔）
        self._timer = QTimer(self)
        self._timer.setInterval(update_interval * 1000)
        self._timer.timeout.connect(self._update)

        # プラットフォームチェック
        if sys.platform != "win32":
            logger.warning("RSSDataFetcher: Windows以外のプラットフォームでは動作しません")
            self._dde_available = False
            return

        # DDE初期化を試行
        self._init_dde()

    # -----------------------------------------------------------------------
    # DDE初期化
    # -----------------------------------------------------------------------

    def _init_dde(self) -> None:
        """Windows DDEML を初期化し、DDE接続を確立する"""
        try:
            self._user32 = ctypes.windll.user32

            # DDEコールバック関数の型定義
            # HDDEDATA CALLBACK DdeCallback(
            #   UINT uType, UINT uFmt, HCONV hconv,
            #   HSZ hsz1, HSZ hsz2, HDDEDATA hdata,
            #   ULONG_PTR dwData1, ULONG_PTR dwData2)
            DDECALLBACK = ctypes.WINFUNCTYPE(
                ctypes.c_void_p,    # 戻り値: HDDEDATA
                ctypes.c_uint,      # uType
                ctypes.c_uint,      # uFmt
                ctypes.c_void_p,    # hconv
                ctypes.c_void_p,    # hsz1
                ctypes.c_void_p,    # hsz2
                ctypes.c_void_p,    # hdata
                ctypes.c_ulong,     # dwData1
                ctypes.c_ulong,     # dwData2
            )

            # コールバック関数（クライアントモードなので基本的に呼ばれない）
            def _dde_callback(utype, ufmt, hconv, hsz1, hsz2, hdata, dw1, dw2):
                return None

            self._dde_callback_func = DDECALLBACK(_dde_callback)

            # DdeInitializeW の呼び出し
            result = self._user32.DdeInitializeW(
                ctypes.byref(self._inst_id),
                self._dde_callback_func,
                self._APPCMD_CLIENTONLY | self._MF_HSZ_INFO,
                0,
            )

            if result != self._DMLERR_NO_ERROR:
                logger.error(
                    "RSSDataFetcher: DdeInitializeW に失敗しました (エラーコード: %d)",
                    result,
                )
                self._dde_available = False
                return

            # サービス名 'RSS' の文字列ハンドル作成
            self._service_hsz = self._user32.DdeCreateStringHandleW(
                self._inst_id.value, "RSS", self._CP_WINUNICODE
            )
            if not self._service_hsz:
                logger.error("RSSDataFetcher: サービス名 'RSS' の文字列ハンドル作成に失敗")
                self._cleanup_dde()
                return

            # アイテム '現在値' の文字列ハンドル作成
            self._item_hsz = self._user32.DdeCreateStringHandleW(
                self._inst_id.value, "現在値", self._CP_WINUNICODE
            )
            if not self._item_hsz:
                logger.error("RSSDataFetcher: アイテム '現在値' の文字列ハンドル作成に失敗")
                self._cleanup_dde()
                return

            # アイテム '前日終値' の文字列ハンドル作成
            self._prev_close_hsz = self._user32.DdeCreateStringHandleW(
                self._inst_id.value, "前日終値", self._CP_WINUNICODE
            )
            if not self._prev_close_hsz:
                logger.warning("RSSDataFetcher: アイテム '前日終値' の文字列ハンドル作成に失敗")

            # 各銘柄のトピックに接続
            connection_count = 0
            for stock_cfg in self._stocks_config:
                code = stock_cfg["code"]
                topic_name = f"{code}.T"

                topic_hsz = self._user32.DdeCreateStringHandleW(
                    self._inst_id.value, topic_name, self._CP_WINUNICODE
                )
                if not topic_hsz:
                    logger.warning(
                        "RSSDataFetcher: トピック '%s' の文字列ハンドル作成に失敗",
                        topic_name,
                    )
                    continue

                self._topic_hszs[code] = topic_hsz

                # DDE会話（コネクション）を確立
                hconv = self._user32.DdeConnect(
                    self._inst_id.value, self._service_hsz, topic_hsz, None
                )
                if not hconv:
                    logger.warning(
                        "RSSDataFetcher: '%s' (トピック: %s) へのDDE接続に失敗。"
                        "MarketSpeed II RSSが起動していることを確認してください。",
                        code,
                        topic_name,
                    )
                    continue

                self._conversations[code] = hconv
                connection_count += 1
                logger.info(
                    "RSSDataFetcher: '%s' (トピック: %s) へのDDE接続に成功",
                    code,
                    topic_name,
                )

            if connection_count > 0:
                self._dde_available = True
                logger.info(
                    "RSSDataFetcher: DDE初期化完了 (%d/%d 銘柄に接続)",
                    connection_count,
                    len(self._stocks_config),
                )
            else:
                logger.warning(
                    "RSSDataFetcher: どの銘柄にもDDE接続できませんでした。"
                    "MarketSpeed II RSSが起動していることを確認してください。"
                )
                self._dde_available = False

        except (OSError, AttributeError, TypeError) as e:
            logger.error("RSSDataFetcher: DDE初期化中にエラーが発生: %s", e)
            self._dde_available = False

    def _cleanup_dde(self) -> None:
        """DDEリソースをクリーンアップする"""
        if self._user32 is None:
            return

        try:
            inst_id = self._inst_id.value

            # 会話を切断
            for code, hconv in self._conversations.items():
                try:
                    self._user32.DdeDisconnect(hconv)
                except Exception:
                    pass
            self._conversations.clear()

            # 文字列ハンドルを解放
            if self._item_hsz:
                self._user32.DdeFreeStringHandle(inst_id, self._item_hsz)
                self._item_hsz = 0
            if self._prev_close_hsz:
                self._user32.DdeFreeStringHandle(inst_id, self._prev_close_hsz)
                self._prev_close_hsz = 0
            if self._service_hsz:
                self._user32.DdeFreeStringHandle(inst_id, self._service_hsz)
                self._service_hsz = 0
            for code, hsz in self._topic_hszs.items():
                self._user32.DdeFreeStringHandle(inst_id, hsz)
            self._topic_hszs.clear()

            # DDEを終了
            self._user32.DdeUninitialize(inst_id)

        except Exception as e:
            logger.error("RSSDataFetcher: DDEクリーンアップ中にエラー: %s", e)

        self._dde_available = False

    # -----------------------------------------------------------------------
    # public API
    # -----------------------------------------------------------------------

    def start(self) -> None:
        """DDE経由での株価データ取得を開始する"""
        if not self._dde_available:
            logger.warning(
                "RSSDataFetcher: DDE接続が利用できないため、データ取得を開始できません"
            )
            return

        logger.info("RSSDataFetcher: データ更新を開始します (1分間隔)")
        # 初回データを即座に取得
        self._update()
        self._timer.start()

    def stop(self) -> None:
        """株価データ取得を停止し、DDEリソースを解放する"""
        self._timer.stop()
        self._cleanup_dde()
        logger.info("RSSDataFetcher: データ更新を停止し、DDE接続を解放しました")

    def update_stocks_config(self, stocks_config: list[dict]) -> None:
        """銘柄構成を動的に更新する（DDE接続も再接続する）"""
        # 一旦タイマーを停止してDDE接続を切断
        was_running = self._timer.isActive()
        if was_running:
            self._timer.stop()
        self._cleanup_dde()

        # 新しい設定の反映
        self._stocks_config = stocks_config

        # 履歴と前回値の再構成（既存のものは引き継ぎ）
        new_price_histories: dict[str, list[float]] = {}
        new_last_prices: dict[str, float | None] = {}
        new_previous_closes: dict[str, float | None] = {}

        for s in stocks_config:
            code = s["code"]
            if code in self._price_histories:
                new_price_histories[code] = self._price_histories[code]
                new_last_prices[code] = self._last_prices[code]
                new_previous_closes[code] = self._previous_closes.get(code)
            else:
                new_price_histories[code] = []
                new_last_prices[code] = None
                new_previous_closes[code] = None

        self._price_histories = new_price_histories
        self._last_prices = new_last_prices
        self._previous_closes = new_previous_closes

        # Windows環境かつDDEの再初期化
        if sys.platform == "win32":
            self._init_dde()

        # 有効な接続があればデータ取得を再実行、タイマーを再開
        if self._dde_available:
            self._update()
            if was_running:
                self._timer.start()

    # -----------------------------------------------------------------------
    # private
    # -----------------------------------------------------------------------

    def _request_item(self, code: str, item_hsz: int) -> float | None:
        """DDE経由で指定銘柄のアイテム値を取得する

        Args:
            code: 銘柄コード

        Returns:
            取得した現在値。失敗時はNone。
        """
        if self._user32 is None:
            return None

        hconv = self._conversations.get(code)
        if not hconv:
            return None

        try:
            # DdeClientTransaction で XTYP_REQUEST を発行
            result_size = ctypes.wintypes.DWORD(0)
            hdata = self._user32.DdeClientTransaction(
                None,               # pData (リクエスト時はNone)
                0,                  # cbData
                hconv,              # hConv
                item_hsz,           # hszItem
                self._CF_TEXT,      # wFmt (テキスト形式)
                self._XTYP_REQUEST, # wType
                self._TIMEOUT,      # dwTimeout (5秒)
                ctypes.byref(result_size),  # pdwResult
            )

            if not hdata:
                logger.debug(
                    "RSSDataFetcher: '%s' の現在値取得に失敗 (DdeClientTransaction が null を返却)",
                    code,
                )
                return None

            # 取得したデータを読み取る
            buf_size = 256
            buf = ctypes.create_string_buffer(buf_size)
            data_len = self._user32.DdeGetData(hdata, buf, buf_size, 0)

            if data_len == 0:
                logger.debug("RSSDataFetcher: '%s' のデータ長が0です", code)
                return None

            # バイト列を文字列に変換
            raw_str = buf.value.decode("cp932", errors="replace").strip()

            # 数値にパース
            try:
                price = float(raw_str)
                return price
            except ValueError:
                logger.warning(
                    "RSSDataFetcher: '%s' の価格をパースできません: '%s'",
                    code,
                    raw_str,
                )
                return None

        except Exception as e:
            logger.error("RSSDataFetcher: '%s' のDDEトランザクション中にエラー: %s", code, e)
            return None

    def _update(self) -> None:
        """全銘柄の株価を更新し、data_updated シグナルを発行する"""
        if not self._dde_available:
            return

        stock_data_list: list[StockData] = []
        has_valid_data = False

        for stock_cfg in self._stocks_config:
            code = stock_cfg["code"]
            price = self._request_item(code, self._item_hsz)
            
            if self._previous_closes[code] is None and self._prev_close_hsz:
                prev_close = self._request_item(code, self._prev_close_hsz)
                if prev_close is not None:
                    self._previous_closes[code] = prev_close

            if price is None:
                # 前回の価格が取得済みであればそれを使う
                price = self._last_prices.get(code)
                if price is None:
                    logger.debug("RSSDataFetcher: '%s' の価格データがまだありません", code)
                    continue

            has_valid_data = True
            self._last_prices[code] = price

            # 価格履歴を更新
            history = self._price_histories[code]
            history.append(price)
            if len(history) > self.MAX_HISTORY_POINTS:
                del history[: len(history) - self.MAX_HISTORY_POINTS]

            stock_data = self._create_stock_data(
                code=code,
                name=stock_cfg.get("name", code),
                current_price=price,
                acquisition_price=stock_cfg["acquisition_price"],
                quantity=stock_cfg.get("quantity", 100),
                previous_close=self._previous_closes[code],
                price_history=history,
                target_price=stock_cfg.get("target_price"),
                losscut_price=stock_cfg.get("losscut_price"),
            )
            stock_data_list.append(stock_data)

            if stock_data.alert_type is not None:
                self.alert_triggered.emit(code, stock_data.alert_type)

        if has_valid_data:
            self.data_updated.emit(stock_data_list)


# ---------------------------------------------------------------------------
# yfinance データフェッチャー
# ---------------------------------------------------------------------------

class YFinanceDataFetcher(DataFetcherBase):
    """yfinance を使用した株価データフェッチャー

    MarketSpeed II が不要。
    ※日本株の場合はデータが約20分遅延する。
    """
    MAX_HISTORY_POINTS: int = 60

    def __init__(
        self,
        config_path: str | Path | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)

        config = _load_config(config_path)
        stocks_config: list[dict] = config.get("stocks", [])
        update_interval = config.get("update_interval_sec", 60)
        self._chart_interval = config.get("chart_interval", "1m") # 1m, 60m, 1d, 1wk

        self._stocks_config: list[dict] = stocks_config
        self._price_histories: dict[str, list[float]] = {
            s["code"]: [] for s in stocks_config
        }
        self._last_prices: dict[str, float | None] = {
            s["code"]: None for s in stocks_config
        }
        self._previous_closes: dict[str, float | None] = {
            s["code"]: None for s in stocks_config
        }

        self._timer = QTimer(self)
        self._timer.setInterval(update_interval * 1000)
        self._timer.timeout.connect(self._update_trigger)

        self._executor = ThreadPoolExecutor(max_workers=1)
        self._is_fetching = False

    def start(self) -> None:
        """データ取得を開始する"""
        if not self._stocks_config:
            logger.warning("YFinanceDataFetcher: 監視する銘柄がありません")
            return
        logger.info("YFinanceDataFetcher: データ更新を開始します (約1分間隔、yfinance利用)")
        self._update_trigger()
        self._timer.start()

    def stop(self) -> None:
        """データ取得を停止する"""
        self._timer.stop()
        self._executor.shutdown(wait=False)
        logger.info("YFinanceDataFetcher: データ更新を停止しました")

    def update_stocks_config(self, stocks_config: list[dict]) -> None:
        """銘柄構成を動的に更新する"""
        was_running = self._timer.isActive()
        if was_running:
            self._timer.stop()

        self._stocks_config = stocks_config

        new_price_histories: dict[str, list[float]] = {}
        new_last_prices: dict[str, float | None] = {}
        new_previous_closes: dict[str, float | None] = {}

        for s in stocks_config:
            code = s["code"]
            if code in self._price_histories:
                new_price_histories[code] = self._price_histories[code]
                new_last_prices[code] = self._last_prices[code]
                new_previous_closes[code] = self._previous_closes.get(code)
            else:
                new_price_histories[code] = []
                new_last_prices[code] = None
                new_previous_closes[code] = None

        self._price_histories = new_price_histories
        self._last_prices = new_last_prices
        self._previous_closes = new_previous_closes

        self._update_trigger()
        if was_running:
            self._timer.start()

    def _update_trigger(self) -> None:
        """タイマーコールバックから呼ばれる取得トリガー"""
        if self._is_fetching:
            return
        self._is_fetching = True

        # UIをブロックしないようにバックグラウンドでフェッチ
        self._executor.submit(self._fetch_prices_in_background)

    def _fetch_prices_in_background(self) -> None:
        """バックグラウンドスレッドでyfinanceから価格を取得する"""
        try:
            tickers = []
            for s in self._stocks_config:
                code = s["code"]
                # 数字のみなら日本株とみなし .T を付与
                if code.isdigit():
                    tickers.append(f"{code}.T")
                else:
                    tickers.append(code)

            if not tickers:
                return

            # チャート期間設定の変換
            interval_map = {
                "1m": ("1d", "1m"),
                "60m": ("1mo", "60m"),
                "1d": ("3mo", "1d"),
                "1wk": ("1y", "1wk")
            }
            period, interval = interval_map.get(self._chart_interval, ("1d", "1m"))

            prices = {}
            histories = {}
            prev_closes = {}

            if len(tickers) == 1:
                t_obj = yf.Ticker(tickers[0])
                hist = t_obj.history(period=period, interval=interval)
                if not hist.empty:
                    prices[self._stocks_config[0]["code"]] = float(hist["Close"].iloc[-1])
                    histories[self._stocks_config[0]["code"]] = hist["Close"].tolist()
                
                # 前日終値の取得
                if self._previous_closes[self._stocks_config[0]["code"]] is None:
                    hist_daily = t_obj.history(period="5d", interval="1d")
                    if len(hist_daily) >= 2:
                        prev_closes[self._stocks_config[0]["code"]] = float(hist_daily["Close"].iloc[-2])
            else:
                data = yf.download(" ".join(tickers), period=period, interval=interval, progress=False)
                if not data.empty and "Close" in data:
                    close_data = data["Close"]
                    for idx, s in enumerate(self._stocks_config):
                        code = s["code"]
                        t_code = tickers[idx]
                        if t_code in close_data:
                            last_valid = close_data[t_code].dropna()
                            if not last_valid.empty:
                                prices[code] = float(last_valid.iloc[-1])
                                histories[code] = last_valid.tolist()
                
                # 前日終値の取得（未取得の場合）
                missing_prev_codes = [t for i, t in enumerate(tickers) if self._previous_closes[self._stocks_config[i]["code"]] is None]
                if missing_prev_codes:
                    data_daily = yf.download(" ".join(missing_prev_codes), period="5d", interval="1d", progress=False)
                    if not data_daily.empty and "Close" in data_daily:
                        close_daily = data_daily["Close"]
                        for idx, s in enumerate(self._stocks_config):
                            code = s["code"]
                            t_code = tickers[idx]
                            if t_code in missing_prev_codes and t_code in close_daily:
                                valid_daily = close_daily[t_code].dropna()
                                if len(valid_daily) >= 2:
                                    prev_closes[code] = float(valid_daily.iloc[-2])

            self._process_fetched_prices(prices, histories, prev_closes)

        except Exception as e:
            logger.error(f"YFinanceDataFetcher: データ取得中にエラーが発生: {e}")
        finally:
            self._is_fetching = False

    def _process_fetched_prices(self, fetched_prices: dict[str, float], fetched_histories: dict[str, list[float]], prev_closes: dict[str, float]) -> None:
        """取得した価格情報を処理し、シグナルを発行する"""
        stock_data_list: list[StockData] = []
        has_valid_data = False

        for stock_cfg in self._stocks_config:
            code = stock_cfg["code"]
            price = fetched_prices.get(code)
            
            # 前日終値の更新
            if code in prev_closes:
                self._previous_closes[code] = prev_closes[code]

            if price is None:
                price = self._last_prices.get(code)
                if price is None:
                    continue

            has_valid_data = True
            self._last_prices[code] = price

            # チャート用履歴
            history = fetched_histories.get(code, self._price_histories[code])
            # MAXを超えたらカット
            if len(history) > self.MAX_HISTORY_POINTS:
                history = history[-self.MAX_HISTORY_POINTS:]
            self._price_histories[code] = history

            stock_data = self._create_stock_data(
                code=code,
                name=stock_cfg.get("name", code),
                current_price=price,
                acquisition_price=stock_cfg["acquisition_price"],
                quantity=stock_cfg.get("quantity", 100),
                previous_close=self._previous_closes[code],
                price_history=history,
                target_price=stock_cfg.get("target_price"),
                losscut_price=stock_cfg.get("losscut_price"),
            )
            stock_data_list.append(stock_data)
            
            if stock_data.alert_type is not None:
                self.alert_triggered.emit(code, stock_data.alert_type)

        if has_valid_data:
            self.data_updated.emit(stock_data_list)
