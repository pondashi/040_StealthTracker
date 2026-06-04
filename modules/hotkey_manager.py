"""グローバルホットキー管理モジュール

pynput を使用してバックグラウンドでキー入力を監視し、
設定されたホットキー（ボスキー）の検知時に toggled シグナルを発行する。

重要: キーイベントは消費せず、他のアプリケーションにスルーする。
"""

import logging
from typing import Any

from pynput.keyboard import Key, KeyCode, Listener
from PySide6.QtCore import QObject, Signal

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# 修飾キーの正規化マッピング
# ---------------------------------------------------------------------------

# pynput の Key オブジェクトから正規化された修飾キー名への変換
_MODIFIER_MAP: dict[Key, str] = {
    Key.ctrl_l: "ctrl",
    Key.ctrl_r: "ctrl",
    Key.shift: "shift",
    Key.shift_r: "shift",
    Key.alt_l: "alt",
    Key.alt_r: "alt",
}

# pynput の Key オブジェクトから正規化された特殊キー名への変換
_SPECIAL_KEY_MAP: dict[Key, str] = {
    Key.space: "space",
    Key.f1: "f1",
    Key.f2: "f2",
    Key.f3: "f3",
    Key.f4: "f4",
    Key.f5: "f5",
    Key.f6: "f6",
    Key.f7: "f7",
    Key.f8: "f8",
    Key.f9: "f9",
    Key.f10: "f10",
    Key.f11: "f11",
    Key.f12: "f12",
    Key.tab: "tab",
    Key.enter: "enter",
    Key.esc: "esc",
    Key.delete: "delete",
    Key.backspace: "backspace",
    Key.insert: "insert",
    Key.home: "home",
    Key.end: "end",
    Key.page_up: "pageup",
    Key.page_down: "pagedown",
    Key.up: "up",
    Key.down: "down",
    Key.left: "left",
    Key.right: "right",
}


# ---------------------------------------------------------------------------
# ホットキーマネージャー
# ---------------------------------------------------------------------------

class HotkeyManager(QObject):
    """グローバルホットキーを監視し、ボスキー押下時に toggled シグナルを発行する

    pynput.keyboard.Listener をバックグラウンドのデーモンスレッドで起動し、
    キーの押下/解放を追跡する。設定されたキーの組み合わせが検知されると
    toggled シグナルを発行する。

    重要:
    - イベントは消費しない（他のアプリケーションにスルーする）
    - Listener はデーモンスレッドとして起動する
    """

    # ボスキー押下時に発行されるシグナル
    toggled = Signal()

    def __init__(
        self,
        hotkey_str: str = "ctrl+shift+h",
        parent: QObject | None = None,
    ) -> None:
        """ホットキーマネージャーを初期化する

        Args:
            hotkey_str: ホットキー文字列 (例: 'ctrl+shift+h')
            parent: 親QObject
        """
        super().__init__(parent)

        # 現在押されているキーのセット（正規化済み文字列）
        self._pressed_keys: set[str] = set()

        # ホットキーの内部表現
        self._modifiers: set[str] = set()
        self._main_key: str = ""

        # ホットキー文字列をパース
        self._parse_hotkey(hotkey_str)

        # pynput リスナー
        self._listener: Listener | None = None

        logger.info(
            "HotkeyManager: 初期化完了 (ホットキー: '%s' → modifiers=%s, key='%s')",
            hotkey_str,
            self._modifiers,
            self._main_key,
        )

    # -----------------------------------------------------------------------
    # public API
    # -----------------------------------------------------------------------

    def start(self) -> None:
        """ホットキーの監視を開始する

        pynput の Listener をデーモンスレッドとして起動する。
        """
        if self._listener is not None and self._listener.is_alive():
            logger.warning("HotkeyManager: リスナーは既に起動しています")
            return

        self._pressed_keys.clear()

        self._listener = Listener(
            on_press=self._on_press,
            on_release=self._on_release,
            daemon=True,  # デーモンスレッドとして起動
        )
        self._listener.start()
        logger.info("HotkeyManager: ホットキー監視を開始しました")

    def stop(self) -> None:
        """ホットキーの監視を停止する

        リスナースレッドを確実に停止し、join する。
        """
        if self._listener is None:
            return

        try:
            self._listener.stop()
            # リスナースレッドを確実にjoin（最大2秒待機）
            self._listener.join(timeout=2.0)
            if self._listener.is_alive():
                logger.warning("HotkeyManager: リスナースレッドの停止がタイムアウトしました")
        except Exception as e:
            logger.error("HotkeyManager: リスナー停止中にエラー: %s", e)
        finally:
            self._listener = None
            self._pressed_keys.clear()

        logger.info("HotkeyManager: ホットキー監視を停止しました")

    def update_hotkey(self, new_key_str: str) -> None:
        """ホットキーをランタイムで変更する

        Args:
            new_key_str: 新しいホットキー文字列 (例: 'ctrl+q', 'f1')
        """
        old_modifiers = self._modifiers.copy()
        old_key = self._main_key

        self._parse_hotkey(new_key_str)
        self._pressed_keys.clear()

        logger.info(
            "HotkeyManager: ホットキーを変更しました: "
            "modifiers=%s, key='%s' → modifiers=%s, key='%s'",
            old_modifiers,
            old_key,
            self._modifiers,
            self._main_key,
        )

    # -----------------------------------------------------------------------
    # private - キーパース
    # -----------------------------------------------------------------------

    def _parse_hotkey(self, hotkey_str: str) -> None:
        """ホットキー文字列を修飾キーのセットとメインキーにパースする

        パース例:
        - 'ctrl+shift+h' → modifiers={'ctrl', 'shift'}, key='h'
        - 'f1'           → modifiers=set(), key='f1'
        - 'space'        → modifiers=set(), key='space'
        - 'ctrl+q'       → modifiers={'ctrl'}, key='q'

        Args:
            hotkey_str: ホットキー文字列
        """
        parts = [part.strip().lower() for part in hotkey_str.split("+")]

        modifier_names = {"ctrl", "shift", "alt"}

        self._modifiers = set()
        self._main_key = ""

        for part in parts:
            if part in modifier_names:
                self._modifiers.add(part)
            else:
                # 最後に見つかった非修飾キーをメインキーとする
                self._main_key = part

        if not self._main_key:
            logger.warning(
                "HotkeyManager: ホットキー '%s' にメインキーが指定されていません",
                hotkey_str,
            )

    # -----------------------------------------------------------------------
    # private - キーの正規化
    # -----------------------------------------------------------------------

    def _normalize_key(self, key: Key | KeyCode | Any) -> str | None:
        """pynput のキーオブジェクトを正規化された文字列に変換する

        Args:
            key: pynput のキーオブジェクト

        Returns:
            正規化されたキー名文字列。変換できない場合は None。
        """
        # Key 列挙型（特殊キー）の場合
        if isinstance(key, Key):
            # 修飾キーとして認識するか
            if key in _MODIFIER_MAP:
                return _MODIFIER_MAP[key]
            # その他の特殊キー
            if key in _SPECIAL_KEY_MAP:
                return _SPECIAL_KEY_MAP[key]
            # 未知の特殊キー
            return None

        # KeyCode（通常の文字キー）の場合
        if isinstance(key, KeyCode):
            if key.char is not None:
                return key.char.lower()
            # vk (バーチャルキーコード) がある場合
            if key.vk is not None:
                # A-Z (0x41-0x5A) のバーチャルキーコード
                if 0x41 <= key.vk <= 0x5A:
                    return chr(key.vk).lower()
                # 0-9 (0x30-0x39)
                if 0x30 <= key.vk <= 0x39:
                    return chr(key.vk)
            return None

        return None

    # -----------------------------------------------------------------------
    # private - キーイベントハンドラ
    # -----------------------------------------------------------------------

    def _on_press(self, key: Key | KeyCode | Any) -> None:
        """キー押下イベントハンドラ

        重要: None を返す（イベントを消費しない）。
        False を返すとリスナーが停止してしまうため、絶対に返さない。

        Args:
            key: 押されたキー
        """
        normalized = self._normalize_key(key)
        if normalized is None:
            return None

        self._pressed_keys.add(normalized)

        # ホットキーの組み合わせをチェック
        self._check_hotkey()

        # イベントを消費しない（他アプリへスルー）
        return None

    def _on_release(self, key: Key | KeyCode | Any) -> None:
        """キー解放イベントハンドラ

        重要: None を返す（イベントを消費しない）。

        Args:
            key: 離されたキー
        """
        normalized = self._normalize_key(key)
        if normalized is None:
            return None

        self._pressed_keys.discard(normalized)

        # イベントを消費しない（他アプリへスルー）
        return None

    def _check_hotkey(self) -> None:
        """現在押されているキーの組み合わせがホットキーと一致するかチェックする

        一致した場合は toggled シグナルを発行する。
        """
        if not self._main_key:
            return

        # メインキーが押されているか
        if self._main_key not in self._pressed_keys:
            return

        # 必要な修飾キーが全て押されているか
        if not self._modifiers.issubset(self._pressed_keys):
            return

        logger.debug("HotkeyManager: ホットキー検知！ toggled シグナルを発行します")
        self.toggled.emit()
