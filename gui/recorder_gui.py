"""
录制回放 GUI（RecorderTab）

可嵌入 MainApp 的 Notebook，也可独立运行。
使用方式:
    python -m gui.recorder_gui
    python gui/recorder_gui.py
"""
import sys
import os

if sys.platform == "darwin":
    os.environ.setdefault("NSApplicationSupportsSecureRestorableState", "YES")

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import asyncio
import json
import logging
import queue
import threading
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, ttk

from common.base_page import BasePage
from common.recorder.recorder_server import RecorderServer
from common.script_runner import ScriptRunner
from configs.path_config import DEFAULT_CAMERA_CONFIG
from gui.connection_mixin import ConnectionMixin
from gui.platform_compat import (
    IS_MAC, font, mono, FlatButton, DropdownSelect,
)

try:
    from common.recorder.node_scorer import score_all_nodes
except ImportError:
    from common.recorder.node_scorer import pick_best_node

    def score_all_nodes(hit_nodes, click_position):
        """Fallback: 使用 pick_best_node 返回单元素列表。"""
        if not hit_nodes:
            return []
        best = pick_best_node(hit_nodes, click_position)
        return [best] if best else []


def resource_path(relative_path):
    try:
        base_path = sys._MEIPASS
    except AttributeError:
        base_path = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base_path, relative_path)


class RecorderTab(ConnectionMixin):
    """录制回放页签，可嵌入 MainApp 或独立运行。"""

    _WAIT_MODE_LABELS = ("显性等待", "强制等待")
    _WAIT_MODE_MAP = {"显性等待": "explicit", "强制等待": "forced"}
    _WAIT_MODE_LABEL_BY_MODE = {"explicit": "显性等待", "forced": "强制等待"}
    _DEVICE_TYPES = [("PC", "pc"), ("Android", "android"),
                     ("Harmony", "harmony"), ("iOS", "ios")]

    def __init__(self, parent: tk.Frame, app=None):
        self._app = app
        self._parent = parent
        self.root = app.root if app else parent

        self._init_async(app)
        self._init_connection(app)
        self._init_tab_state()
        self._init_config(app)

        self._build_ui()
        self._install_log_handler()
        self._refresh_ui()
        if not app:
            self._poll_ui_queue()
        self._poll_state()

    # ================================================================
    #  初始化辅助
    # ================================================================

    def _init_async(self, app):
        if app:
            self._loop = app._loop
            self._ui_queue = app._ui_queue
            return
        self._loop = asyncio.new_event_loop()
        threading.Thread(target=self._loop.run_forever, daemon=True).start()
        self._ui_queue: queue.Queue = queue.Queue()

    def _init_connection(self, app):
        if not app:
            self._init_standalone_connection()

    def _init_tab_state(self):
        self._recorder: RecorderServer | None = None
        self._recording = False
        self._playing = False
        self._playback_task: asyncio.Task | None = None
        self._hide_count_timer = None
        self._gui_log_handler = None
        self._code_editor_window: tk.Toplevel | None = None
        self._editor_steps: list[dict] = []
        self._editor_event_count = 0
        self._last_recorder: RecorderServer | None = None
        self._last_recording_events: list = []

    def _init_config(self, app):
        if app:
            self._config = app.config
            return
        self._config_path = os.path.join(
            os.path.dirname(__file__), 'gui_config.json')
        self._config = self._load_config_standalone()

    # ================================================================
    #  配置持久化
    # ================================================================

    def _load_config_standalone(self) -> dict:
        try:
            with open(self._config_path, 'r', encoding='utf-8') as f:
                return json.load(f)
        except (FileNotFoundError, json.JSONDecodeError):
            return {}

    def _save_config(self):
        if self._app:
            self._app.save_config()
            return
        try:
            with open(self._config_path, 'w', encoding='utf-8') as f:
                json.dump(self._config, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def _read_long_press_threshold(self) -> float | None:
        raw = self._config.get("recorder_long_press_threshold_s")
        if raw is None or raw == "":
            return None
        try:
            v = float(raw)
            return v if v >= 0 else None
        except (TypeError, ValueError):
            return None

    # ================================================================
    #  UI 辅助
    # ================================================================

    def _make_card(self, parent, title, expand=False, auto_pack=True):
        c = self._palette
        outer = tk.Frame(parent, bg=c['card'])
        if auto_pack:
            pack_kw = (dict(fill=tk.BOTH, expand=True, pady=(0, 10))
                       if expand else dict(fill=tk.X, pady=(0, 10)))
            outer.pack(**pack_kw)

        header = tk.Frame(outer, bg=c['card'])
        header.pack(fill=tk.X, padx=14, pady=(10, 6))
        tk.Label(
            header, text=title, bg=c['card'], fg=c['text'],
            font=font(11, bold=True),
        ).pack(side=tk.LEFT)

        tk.Frame(outer, bg=c['border'], height=1).pack(fill=tk.X, padx=14)

        content = tk.Frame(outer, bg=c['card'], padx=14, pady=8)
        content.pack(fill=tk.BOTH, expand=True)
        return outer, header, content

    def _make_btn(self, parent, text, command, bg, fg="white",
                  hover=None, width=None, small=False):
        btn = FlatButton(
            parent, text=text, command=command, bg=bg, fg=fg,
            hover=hover, width=width, small=small,
        )
        btn._default_bg = bg
        btn._default_fg = fg
        btn._default_hover = hover or bg
        return btn

    def _set_btn(self, btn, enabled):
        c = self._palette
        if enabled:
            btn.config(state=tk.NORMAL, bg=btn._default_bg, fg=btn._default_fg)
        else:
            btn.config(state=tk.DISABLED, bg=c['dis_bg'], fg=c['dis_fg'])

    def _make_seg_group(self, parent, variable, options, bg=None):
        """简化版分段控件。"""
        c = self._palette
        bg = bg or c['bg']

        outer = tk.Frame(parent, bg=c['border'], padx=1, pady=1)
        inner = tk.Frame(outer, bg=c['card'])
        inner.pack(fill=tk.BOTH)
        outer._disabled = False
        outer._btns = {}

        for text, val in options:
            btn = tk.Label(
                inner, text=text, padx=10, pady=3,
                font=font(9), cursor="hand2",
            )
            btn.pack(side=tk.LEFT)
            outer._btns[val] = btn

        def _snap():
            sel = variable.get()
            for v, b in outer._btns.items():
                is_sel = (v == sel)
                b.config(
                    bg=c['blue'] if is_sel else c['card'],
                    fg="white" if is_sel else c['text_sec'],
                )

        def _on_click(val):
            if outer._disabled:
                return
            variable.set(val)

        for val, btn in outer._btns.items():
            btn.bind("<Button-1>", lambda e, v=val: _on_click(v))

        def _set_disabled(disabled: bool):
            outer._disabled = disabled
            cursor = "arrow" if disabled else "hand2"
            for b in outer._btns.values():
                b.config(cursor=cursor)
            if disabled:
                for v, b in outer._btns.items():
                    b.config(bg=c['dis_bg'], fg=c['dis_fg'])
            else:
                _snap()

        outer.set_disabled = _set_disabled
        variable.trace_add("write", lambda *_: _snap())
        _snap()
        return outer

    # ================================================================
    #  UI 构建
    # ================================================================

    def _build_ui(self):
        self._palette = c = {
            'bg':       "#f0f4f8",
            'card':     "#ffffff",
            'border':   "#e2e8f0",
            'text':     "#1e293b",
            'text_sec': "#64748b",
            'green':    "#16a34a",
            'green_h':  "#15803d",
            'red':      "#dc2626",
            'red_h':    "#b91c1c",
            'blue':     "#2563eb",
            'blue_h':   "#1d4ed8",
            'gray_btn': "#64748b",
            'gray_h':   "#475569",
            'amber':    "#d97706",
            'dis_bg':   "#cbd5e1",
            'dis_fg':   "#94a3b8",
        }

        self._parent.configure(bg=c['bg'])
        self._px = tk.PhotoImage(width=1, height=1)

        if not self._app:
            self._build_connection_bar(self._parent, c)

        main = tk.Frame(self._parent, bg=c['bg'], padx=10)
        main.pack(fill=tk.BOTH, expand=True, pady=(4, 12))

        self._build_device_bar(main, c)
        self._build_paned_cards(main, c)

    # ──── 设备行 ────

    def _build_device_bar(self, main, c):
        self._device_bar = tk.Frame(main, bg=c['bg'])
        self._device_bar.pack(fill=tk.X, pady=(0, 10))

        tk.Label(
            self._device_bar, text="设备:", bg=c['bg'], fg=c['text_sec'],
            font=font(9),
        ).pack(side=tk.LEFT, padx=(0, 6))

        device_options = (
            self._DEVICE_TYPES if IS_MAC
            else [o for o in self._DEVICE_TYPES if o[1] != "ios"]
        )
        saved_type = self._config.get("device_type", "pc")
        valid_values = {v for _, v in device_options}
        if saved_type not in valid_values:
            saved_type = "pc"
        self._device_type_var = tk.StringVar(value=saved_type)

        self._seg_device = self._make_seg_group(
            self._device_bar, self._device_type_var, device_options)
        self._seg_device.pack(side=tk.LEFT)

        self._device_id_var = tk.StringVar(
            value=self._config.get("device_id", ""))

        self._mobile_frame = tk.Frame(self._device_bar, bg=c['bg'])
        tk.Label(
            self._mobile_frame, text="设备号:", bg=c['bg'], fg=c['text_sec'],
            font=font(9),
        ).pack(side=tk.LEFT, padx=(8, 0))
        self._device_combo = DropdownSelect(
            self._mobile_frame, textvariable=self._device_id_var, width=20,
            entry_font=mono(10), bg='#FFFFFF', fg='#333333',
            highlight=c['blue'],
        )
        self._device_combo.pack(side=tk.LEFT, padx=(4, 0))

        if self._device_type_var.get() != "pc":
            self._mobile_frame.pack(side=tk.LEFT)

        self._device_type_var.trace_add("write", self._on_device_type_changed)
        self._device_id_var.trace_add("write", self._on_device_id_changed)

    # ──── PanedWindow 卡片 ────

    def _build_paned_cards(self, main, c):
        paned = tk.PanedWindow(
            main, orient=tk.VERTICAL, bg=c['border'], bd=0,
            sashwidth=8, sashrelief=tk.FLAT,
            sashcursor="sb_v_double_arrow",
            showhandle=False, opaqueresize=False, cursor="arrow",
        )
        paned.pack(fill=tk.BOTH, expand=True)
        self._recorder_paned = paned
        paned.bind("<ButtonRelease-1>", lambda e: self._save_sash_positions())

        self._build_record_card(paned, c)
        self._build_playback_card(paned, c)
        self._build_log_card(paned, c)

        self.root.after(100, self._restore_sash_positions)

    # ──── 录制卡片 ────

    def _build_record_card(self, paned, c):
        rec_outer, rec_header, rec_body = self._make_card(
            paned, "录制", auto_pack=False)

        # 脚本名称
        name_row = tk.Frame(rec_body, bg=c['card'])
        name_row.pack(fill=tk.X, pady=(0, 8))
        tk.Label(
            name_row, text="脚本名称", bg=c['card'], fg=c['text'],
            font=font(9),
        ).pack(side=tk.LEFT)
        self._script_name_var = tk.StringVar(value="")
        self._script_name_entry = tk.Entry(
            name_row, textvariable=self._script_name_var, width=24,
            font=font(10), relief=tk.FLAT, bd=0, bg="#f1f5f9",
            highlightthickness=1, highlightbackground=c['border'],
            highlightcolor=c['blue'],
        )
        self._script_name_entry.pack(side=tk.LEFT, padx=(8, 0), ipady=4)
        tk.Label(
            name_row, text="留空则自动命名", bg=c['card'], fg=c['dis_fg'],
            font=font(8),
        ).pack(side=tk.LEFT, padx=(8, 0))

        # 按钮行
        btn_row = tk.Frame(rec_body, bg=c['card'])
        btn_row.pack(fill=tk.X, pady=(0, 8))

        self._btn_record = self._make_btn(
            btn_row, "● 开始录制", self._on_toggle_recording,
            bg=c['green'], hover=c['green_h'], width=12,
        )
        self._btn_record.pack(side=tk.LEFT, padx=(0, 8))

        self._btn_undo = self._make_btn(
            btn_row, "↩ 撤销上一步", self._on_undo,
            bg=c['gray_btn'], hover=c['gray_h'], width=12,
        )
        self._btn_undo.pack(side=tk.LEFT)

        self._btn_code_editor = self._make_btn(
            btn_row, "< > 代码编辑", self._toggle_code_editor,
            bg=c['gray_btn'], hover=c['gray_h'], small=True,
        )
        self._btn_code_editor.pack(side=tk.LEFT, padx=(8, 0))

        # 状态标签
        self._rec_status_var = tk.StringVar(value="")
        self._rec_status_lbl = tk.Label(
            rec_header, textvariable=self._rec_status_var,
            bg=c['card'], fg=c['text_sec'], font=font(9),
        )
        self._rec_status_lbl.pack(side=tk.LEFT, padx=(12, 0))

        self._rec_count_var = tk.StringVar(value="")
        tk.Label(
            rec_header, textvariable=self._rec_count_var,
            bg=c['card'], fg=c['text_sec'], font=font(9),
        ).pack(side=tk.LEFT, padx=(8, 0))

        paned.add(rec_outer, stretch="never")

    # ──── 回放卡片 ────

    def _build_playback_card(self, paned, c):
        play_outer, play_header, play_body = self._make_card(
            paned, "回放", auto_pack=False)

        # 文件选择
        file_row = tk.Frame(play_body, bg=c['card'])
        file_row.pack(fill=tk.X, pady=(0, 8))
        tk.Label(
            file_row, text="录制文件", bg=c['card'], fg=c['text'],
            font=font(9),
        ).pack(side=tk.LEFT)

        last_script = self._config.get("last_playback_script", "")
        if last_script and not os.path.exists(last_script):
            last_script = ""
        self._file_var = tk.StringVar(value=last_script)
        self._file_entry = tk.Entry(
            file_row, textvariable=self._file_var,
            font=mono(10), relief=tk.FLAT, bd=0, bg="#f1f5f9",
            highlightthickness=1, highlightbackground=c['border'],
            highlightcolor=c['blue'],
        )
        self._file_entry.pack(
            side=tk.LEFT, fill=tk.X, expand=True, padx=8, ipady=4)
        self._btn_browse = self._make_btn(
            file_row, "浏览", self._on_browse,
            bg=c['gray_btn'], hover=c['gray_h'], small=True,
        )
        self._btn_browse.pack(side=tk.LEFT)
        self._file_var.trace_add("write", self._on_file_var_changed)

        # 参数行
        play_row = tk.Frame(play_body, bg=c['card'])
        play_row.pack(fill=tk.X, pady=(0, 6))

        tk.Label(
            play_row, text="操作延时", bg=c['card'], fg=c['text'],
            font=font(9),
        ).pack(side=tk.LEFT)
        self._delay_var = tk.StringVar(
            value=str(self._config.get("playback_delay", 1)))
        self._delay_entry = tk.Entry(
            play_row, textvariable=self._delay_var, width=4,
            font=mono(10), relief=tk.FLAT, bd=0, bg="#f1f5f9",
            highlightthickness=1, highlightbackground=c['border'],
            highlightcolor=c['blue'],
        )
        self._delay_entry.pack(side=tk.LEFT, padx=(4, 0), ipady=2)
        tk.Label(
            play_row, text="s", bg=c['card'], fg=c['text_sec'],
            font=font(9),
        ).pack(side=tk.LEFT, padx=(0, 8))

        tk.Label(
            play_row, text="等待模式", bg=c['card'], fg=c['text'],
            font=font(9),
        ).pack(side=tk.LEFT)
        saved_wait = self._resolve_saved_wait_mode()
        self._wait_mode_var = tk.StringVar(value=saved_wait)
        self._wait_mode_combo = DropdownSelect(
            play_row, textvariable=self._wait_mode_var, width=8,
            entry_font=font(9), bg='#FFFFFF', fg='#333333',
            highlight=c['blue'], readonly=True,
        )
        self._wait_mode_combo["values"] = list(self._WAIT_MODE_LABELS)
        self._wait_mode_combo.pack(side=tk.LEFT, padx=(4, 8))
        self._wait_mode_var.trace_add("write", self._on_wait_mode_changed)

        tk.Label(
            play_row, text="循环次数", bg=c['card'], fg=c['text'],
            font=font(9),
        ).pack(side=tk.LEFT)
        self._loop_var = tk.StringVar(
            value=str(self._config.get("playback_loop_count", 1)))
        self._loop_entry = tk.Entry(
            play_row, textvariable=self._loop_var, width=4,
            font=mono(10), relief=tk.FLAT, bd=0, bg="#f1f5f9",
            highlightthickness=1, highlightbackground=c['border'],
            highlightcolor=c['blue'],
        )
        self._loop_entry.pack(side=tk.LEFT, padx=(4, 8), ipady=2)

        self._delay_var.trace_add("write", self._on_playback_delay_changed)
        self._loop_var.trace_add("write", self._on_playback_loop_changed)

        self._btn_playback = self._make_btn(
            play_row, "▶ 开始回放", self._on_toggle_playback,
            bg=c['blue'], hover=c['blue_h'], width=10,
        )
        self._btn_playback.pack(side=tk.LEFT)

        # 回放状态
        self._play_status_var = tk.StringVar(value="")
        self._play_status_lbl = tk.Label(
            play_header, textvariable=self._play_status_var,
            bg=c['card'], fg=c['text_sec'], font=font(9),
        )
        self._play_status_lbl.pack(side=tk.LEFT, padx=(12, 0))

        paned.add(play_outer, stretch="never")

    def _resolve_saved_wait_mode(self) -> str:
        saved_label = self._config.get("playback_wait_mode_label", "")
        if not saved_label:
            mode = self._config.get("playback_wait_mode", "explicit")
            saved_label = self._WAIT_MODE_LABEL_BY_MODE.get(
                mode, self._WAIT_MODE_LABELS[0])
        if saved_label not in self._WAIT_MODE_LABELS:
            saved_label = self._WAIT_MODE_LABELS[0]
        return saved_label

    # ──── 日志卡片 ────

    def _build_log_card(self, paned, c):
        log_outer, log_header, log_body = self._make_card(
            paned, "日志", auto_pack=False)

        self._make_btn(
            log_header, "清空", self._clear_log,
            bg=c['gray_btn'], hover=c['gray_h'], small=True,
        ).pack(side=tk.RIGHT)

        log_well = tk.Frame(log_body, bg=c['card'])
        log_well.pack(fill=tk.BOTH, expand=True)

        self._log_text = tk.Text(
            log_well, height=4, font=mono(10), wrap=tk.WORD,
            bg="#f8fafc", fg="#475569",
            insertbackground="#f8fafc", insertwidth=0,
            selectbackground="#dbeafe", selectforeground="#1e293b",
            relief=tk.FLAT, bd=6, spacing1=1, spacing3=1,
        )
        self._log_text.bind("<Key>", self._on_log_key)
        scrollbar = ttk.Scrollbar(log_well, command=self._log_text.yview)
        self._log_text.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self._log_text.pack(fill=tk.BOTH, expand=True)

        self._log_text.tag_configure("ts", foreground="#0891b2")
        self._log_text.tag_configure("warn", foreground="#d97706")
        self._log_text.tag_configure("err", foreground="#dc2626")
        self._log_text.tag_configure("ok", foreground="#059669")

        paned.add(log_outer, stretch="always")

    # ================================================================
    #  Sash 位置持久化
    # ================================================================

    def _restore_sash_positions(self):
        saved = self._config.get("recorder_sash_positions")
        if not saved or not isinstance(saved, list):
            return
        pw = self._recorder_paned
        for i, pos in enumerate(saved):
            try:
                pw.sash_place(i, 0, pos)
            except Exception:
                pass

    def _save_sash_positions(self):
        pw = self._recorder_paned
        try:
            positions = [
                pw.sash_coord(i)[1]
                for i in range(len(pw.panes()) - 1)
            ]
        except Exception:
            return
        self._config["recorder_sash_positions"] = positions
        self._save_config()

    # ================================================================
    #  日志
    # ================================================================

    def _on_log_key(self, event):
        is_copy_or_select = (
            (event.state & 0x4 or event.state & 0x8)
            and event.keysym.lower() in ('c', 'a')
        )
        if is_copy_or_select:
            return
        return "break"

    def _log(self, msg: str, tag: str = ""):
        at_bottom = self._log_text.yview()[1] >= 1.0 - 1e-9
        ts = datetime.now().strftime("%H:%M:%S")
        self._log_text.insert(tk.END, f"[{ts}] ", "ts")
        self._log_text.insert(tk.END, f"{msg}\n", tag)
        if at_bottom:
            self._log_text.see(tk.END)

    def _clear_log(self):
        self._log_text.delete("1.0", tk.END)

    def _install_log_handler(self):
        app = self

        class _GUIHandler(logging.Handler):
            def emit(self, record):
                try:
                    msg = self.format(record)
                    lvl = record.levelno
                    tag = ""
                    if lvl >= logging.ERROR:
                        tag = "err"
                    elif lvl >= logging.WARNING:
                        tag = "warn"
                    app._ui(lambda m=msg, t=tag: app._log(m, t))
                except Exception:
                    pass

        handler = _GUIHandler()
        handler.setLevel(logging.INFO)
        handler.setFormatter(logging.Formatter("[%(name)s] %(message)s"))
        logging.getLogger().addHandler(handler)
        self._gui_log_handler = handler

    # ================================================================
    #  线程调度
    # ================================================================

    def _schedule(self, coro):
        return asyncio.run_coroutine_threadsafe(coro, self._loop)

    def _ui(self, fn):
        self._ui_queue.put(fn)

    def _poll_ui_queue(self):
        batch = 0
        while batch < 50:
            try:
                fn = self._ui_queue.get_nowait()
                fn()
            except queue.Empty:
                break
            except Exception:
                pass
            batch += 1
        self.root.after(50, self._poll_ui_queue)

    def _poll_state(self):
        self._update_record_count()
        self._drain_rpc_messages()
        self.root.after(500, self._poll_state)

    def _update_record_count(self):
        rpc = self._rpc_server
        if not (self._recording and rpc):
            return
        count = len(rpc.recording_events)
        self._rec_count_var.set(f"已捕获事件: {count}")
        can_undo = count > 1
        self._set_btn(self._btn_undo, can_undo)
        if self._code_editor_window and count != self._editor_event_count:
            self._refresh_code_editor()

    def _drain_rpc_messages(self):
        rpc = self._rpc_server
        if not rpc:
            return
        batch = 0
        while batch < 20:
            try:
                msg_type, msg_text = rpc.msg_deque.popleft()
                if msg_text.startswith("[Msg]"):
                    self._log(f"[Unity] {msg_text}")
            except IndexError:
                break
            batch += 1

    # ================================================================
    #  UI 状态刷新
    # ================================================================

    def _refresh_ui(self):
        self._refresh_connection_bar()
        c = self._palette
        conn = self._connected
        rec = self._recording
        play = self._playing

        self._seg_device.set_disabled(rec or play)
        self._refresh_record_buttons(c, conn, rec, play)
        self._refresh_playback_buttons(c, conn, rec, play)
        self._refresh_status_labels(c, rec, play)

    def _refresh_record_buttons(self, c, conn, rec, play):
        if rec:
            self._btn_record._default_bg = c['red']
            self._btn_record._default_hover = c['red_h']
            self._btn_record.config(text="■ 停止录制")
            self._set_btn(self._btn_record, True)
        else:
            self._btn_record._default_bg = c['green']
            self._btn_record._default_hover = c['green_h']
            self._btn_record.config(text="● 开始录制")
            self._set_btn(self._btn_record, conn and not play)

        self._script_name_entry.config(
            state=tk.NORMAL if (not rec and not play) else tk.DISABLED)

        can_undo = rec and self._rpc_server and len(
            self._rpc_server.recording_events) > 1
        self._set_btn(self._btn_undo, can_undo)
        self._set_btn(self._btn_code_editor, not play)

    def _refresh_playback_buttons(self, c, conn, rec, play):
        if play:
            self._btn_playback._default_bg = c['red']
            self._btn_playback._default_hover = c['red_h']
            self._btn_playback.config(text="■ 终止回放")
            self._set_btn(self._btn_playback, True)
        else:
            self._btn_playback._default_bg = c['blue']
            self._btn_playback._default_hover = c['blue_h']
            self._btn_playback.config(text="▶ 开始回放")
            self._set_btn(self._btn_playback, conn and not rec)

        self._set_btn(self._btn_browse, not play)
        self._loop_entry.config(state=tk.NORMAL if not play else tk.DISABLED)
        self._delay_entry.config(state=tk.NORMAL if not play else tk.DISABLED)
        self._wait_mode_combo.config(
            state="readonly" if not play else tk.DISABLED)

    def _refresh_status_labels(self, c, rec, play):
        if rec:
            self._rec_status_var.set("● 录制中…")
            self._rec_status_lbl.config(fg=c['red'])
        else:
            self._rec_status_var.set("")
            self._rec_status_lbl.config(fg=c['text_sec'])

        if play:
            self._play_status_var.set("● 回放中…")
            self._play_status_lbl.config(fg=c['blue'])
        else:
            self._play_status_var.set("")
            self._play_status_lbl.config(fg=c['text_sec'])

    # ================================================================
    #  设备切换
    # ================================================================

    def _on_device_type_changed(self, *_args):
        device_type = self._device_type_var.get()
        self._config["device_type"] = device_type
        self._save_config()

        if device_type == "pc":
            self._mobile_frame.pack_forget()
        else:
            self._mobile_frame.pack(side=tk.LEFT)

        self._refresh_ui()

    def _on_device_id_changed(self, *_args):
        self._config["device_id"] = self._device_id_var.get()
        self._save_config()

    # ================================================================
    #  回放配置变更
    # ================================================================

    def _on_file_var_changed(self, *_args):
        path = self._file_var.get().strip()
        if not path:
            return
        self._config["last_playback_script"] = path
        self._save_config()

    def _on_wait_mode_changed(self, *_args):
        label = self._wait_mode_var.get()
        if label not in self._WAIT_MODE_MAP:
            return
        self._config["playback_wait_mode_label"] = label
        self._config["playback_wait_mode"] = self._WAIT_MODE_MAP[label]
        self._save_config()

    def _on_playback_delay_changed(self, *_args):
        try:
            val = float(self._delay_var.get())
            if val < 0:
                return
            self._config["playback_delay"] = val
            self._save_config()
        except (ValueError, AttributeError):
            pass

    def _on_playback_loop_changed(self, *_args):
        try:
            val = int(self._loop_var.get())
            if val < 1:
                return
            self._config["playback_loop_count"] = val
            self._save_config()
        except (ValueError, AttributeError):
            pass

    def _on_browse(self):
        init_dir = self._get_recorder_scripts_dir()
        if not os.path.isdir(init_dir):
            init_dir = os.path.dirname(__file__)
        filepath = filedialog.askopenfilename(
            title="选择录制文件",
            filetypes=[("Python 脚本", "*.py"), ("所有文件", "*.*")],
            initialdir=init_dir,
        )
        if filepath:
            self._file_var.set(filepath)

    def _get_recorder_scripts_dir(self):
        if self._app:
            return self._app.recorder_scripts_dir
        d = os.path.join(os.path.dirname(__file__), 'recordingScripts')
        os.makedirs(d, exist_ok=True)
        return d

    # ================================================================
    #  录制
    # ================================================================

    def _on_toggle_recording(self):
        if self._recording:
            self._set_btn(self._btn_record, False)
            self._log("正在停止录制…")
            self._schedule(self._async_stop_recording())
            return

        is_mobile = self._device_type_var.get() in ("android", "harmony", "ios")
        if is_mobile:
            self._log("移动设备暂不支持录制，请使用 PC 模式", "warn")
            return

        self._cancel_hide_count_timer()
        self._recording = True
        self._rec_count_var.set("已捕获事件: 0")
        self._clear_code_editor()
        self._refresh_ui()
        self._schedule(self._async_start_recording())

    def _on_undo(self):
        rpc = self._rpc_server
        if not rpc or not self._recording:
            return
        if not rpc.recording_undo():
            return
        count = len(rpc.recording_events)
        self._rec_count_var.set(f"已捕获事件: {count}")
        self._log(f"已撤销上一步，剩余事件: {count}", "warn")
        self._refresh_ui()
        self._refresh_code_editor()

    async def _async_start_recording(self):
        if not self._rpc_server:
            self._recording = False
            self._ui(self._refresh_ui)
            return

        camera_config_list = list(DEFAULT_CAMERA_CONFIG)
        if not camera_config_list:
            self._ui(lambda: self._log(
                "DEFAULT_CAMERA_CONFIG 为空，请先配置相机", "err"))
            self._recording = False
            self._ui(self._refresh_ui)
            return

        try:
            recorder = RecorderServer(
                self._rpc_server,
                output_dir=self._get_recorder_scripts_dir(),
                long_press_threshold_s=self._read_long_press_threshold(),
            )
            ok = await recorder.start_recording(
                camera_config_list=camera_config_list)
            if not ok:
                self._recording = False
                self._ui(lambda: self._log("启动录制失败（Unity 端拒绝）", "err"))
                self._ui(self._refresh_ui)
                return
            self._recorder = recorder
            self._ui(lambda: self._log("录制中，请在游戏中操作…", "ok"))
            self._ui(self._refresh_ui)
        except Exception as e:
            self._recording = False
            self._recorder = None
            err_msg = str(e)
            self._ui(lambda: self._log(f"启动录制异常: {err_msg}", "err"))
            self._ui(self._refresh_ui)

    async def _async_stop_recording(self):
        recorder = self._recorder
        if not recorder:
            self._recording = False
            self._ui(self._refresh_ui)
            return
        try:
            filepath = await asyncio.wait_for(
                recorder.stop_recording(), timeout=10.0)
            if filepath:
                self._ui(lambda: self._log(f"录制已保存: {filepath}", "ok"))
                self._ui(lambda: self._file_var.set(filepath))
            else:
                self._ui(lambda: self._log("录制已停止（无操作事件）", "warn"))
        except asyncio.TimeoutError:
            self._ui(lambda: self._log("停止录制超时（10s），已强制停止", "warn"))
            try:
                self._rpc_server.recording_stop()
            except Exception:
                pass
        except Exception as e:
            err_msg = str(e)
            self._ui(lambda: self._log(f"停止录制异常: {err_msg}", "err"))
        finally:
            self._last_recorder = recorder
            rpc = self._rpc_server
            self._last_recording_events = list(rpc.recording_events) if rpc else []
            self._recording = False
            self._recorder = None
            self._ui(self._refresh_ui)
            self._ui(self._schedule_hide_event_count)

    def _schedule_hide_event_count(self):
        self._cancel_hide_count_timer()
        self._hide_count_timer = self.root.after(
            5000, self._do_hide_event_count)

    def _do_hide_event_count(self):
        self._hide_count_timer = None
        if not self._recording:
            self._rec_count_var.set("")

    def _cancel_hide_count_timer(self):
        if self._hide_count_timer is None:
            return
        self.root.after_cancel(self._hide_count_timer)
        self._hide_count_timer = None

    # ================================================================
    #  回放
    # ================================================================

    def _on_toggle_playback(self):
        if self._playing:
            if self._playback_task:
                self._playback_task.cancel()
            self._log("正在终止回放…")
            return

        if not self._connected or not self._rpc_server:
            self._log("尚未连接客户端，无法回放", "warn")
            return

        filepath = self._file_var.get().strip()
        if not filepath:
            self._log("请先选择回放脚本", "warn")
            return
        if not os.path.exists(filepath):
            self._log(f"脚本不存在: {filepath}", "err")
            return

        loop_count = self._parse_int(self._loop_var.get(), 1, minimum=1)
        playback_delay = self._parse_float(self._delay_var.get(), 1.0, minimum=0.0)

        self._playing = True
        self._refresh_ui()
        self._playback_task = self._schedule(
            self._async_start_playback(filepath, loop_count, playback_delay))

    async def _async_start_playback(self, filepath: str,
                                     loop_count: int, delay: float):
        if not self._rpc_server:
            self._playing = False
            self._ui(self._refresh_ui)
            return

        try:
            self._ui(lambda: self._log("正在初始化回放…"))
            bp = await self._create_base_page()
            bp.playback_delay = delay
            wait_mode = self._WAIT_MODE_MAP.get(
                self._wait_mode_var.get(), "explicit")
            setattr(bp, "playback_wait_mode", wait_mode)

            engine = ScriptRunner(bp, filepath)
            self._ui(lambda: self._log(
                f"加载脚本 '{engine.name}'，循环 {loop_count} 次", "ok"))

            await self._run_playback_loops(engine, loop_count)
        except asyncio.CancelledError:
            self._ui(lambda: self._log("回放已终止", "warn"))
        except FileNotFoundError as e:
            err_msg = str(e)
            self._ui(lambda: self._log(f"文件未找到: {err_msg}", "err"))
        except Exception as e:
            err_msg = str(e)
            self._ui(lambda: self._log(f"回放异常: {err_msg}", "err"))
        finally:
            self._playing = False
            self._playback_task = None
            self._ui(lambda: self._play_status_var.set(""))
            self._ui(self._refresh_ui)

    async def _create_base_page(self):
        device_type = self._device_type_var.get()
        device_id = self._device_id_var.get().strip() or None
        if device_type == "pc":
            device_id = None
        bp = BasePage(
            server=self._rpc_server,
            device_type=device_type,
            device_id=device_id,
            is_record=False,
        )
        await bp.initialize()
        return bp

    async def _run_playback_loops(self, engine, loop_count):
        for i in range(1, loop_count + 1):
            round_msg = f"({i}/{loop_count})" if loop_count > 1 else ""
            self._ui(lambda m=round_msg:
                     self._play_status_var.set(f"● 脚本运行中... {m}"))
            if loop_count > 1:
                self._ui(lambda idx=i: self._log(
                    f"第 {idx}/{loop_count} 轮开始"))

            result = await engine.run()
            if not result.success:
                self._ui(lambda msg=result.error_message:
                         self._log(f"回放失败: {msg}", "err"))
                break

            if loop_count > 1:
                self._ui(lambda idx=i: self._log(
                    f"第 {idx}/{loop_count} 轮完成", "ok"))

        self._ui(lambda: self._log(
            f"回放全部完成（共 {loop_count} 轮）", "ok"))

    @staticmethod
    def _parse_int(s, default, minimum=None):
        try:
            v = int(s)
            if minimum is not None:
                v = max(minimum, v)
            return v
        except ValueError:
            return default

    @staticmethod
    def _parse_float(s, default, minimum=None):
        try:
            v = float(s)
            if minimum is not None:
                v = max(minimum, v)
            return v
        except ValueError:
            return default

    # ================================================================
    #  代码编辑器
    # ================================================================

    def _toggle_code_editor(self):
        if self._code_editor_window:
            self._close_code_editor()
        else:
            self._open_code_editor()

    def _open_code_editor(self):
        if self._code_editor_window:
            self._code_editor_window.lift()
            self._code_editor_window.focus_force()
            return

        c = self._palette
        self._btn_code_editor._default_bg = c['blue']
        self._btn_code_editor._default_hover = c['blue_h']
        self._btn_code_editor.config(bg=c['blue'])

        win = tk.Toplevel(self.root)
        self._code_editor_window = win
        win.title("代码编辑")
        win.configure(bg="#1e1e2e")
        win.withdraw()

        self.root.update_idletasks()
        sw = win.winfo_screenwidth()
        w = sw - 100
        h = int(self.root.winfo_height() * 0.8)
        x = (sw - w) // 2
        y = self.root.winfo_rooty() + (self.root.winfo_height() - h) // 2
        win.geometry(f"{w}x{h}+{x}+{y}")
        win.minsize(400, 300)
        win.protocol("WM_DELETE_WINDOW", self._close_code_editor)

        self._build_code_text_widget(win)
        self._refresh_code_editor()

        win.attributes('-alpha', 0.0)
        win.deiconify()
        win.lower(self.root)
        win.attributes('-alpha', 1.0)
        self.root.focus_force()

    def _close_code_editor(self):
        win = self._code_editor_window
        if not win:
            return
        c = self._palette
        self._code_well.destroy()
        win.destroy()
        self._code_editor_window = None

        self._btn_code_editor._default_bg = c['gray_btn']
        self._btn_code_editor._default_hover = c['gray_h']
        self._btn_code_editor.config(bg=c['gray_btn'])

    def _clear_code_editor(self):
        self._editor_steps = []
        self._editor_event_count = 0
        self._last_recording_events = []
        if not self._code_editor_window:
            return
        if not hasattr(self, '_code_text'):
            return
        self._code_text.config(state=tk.NORMAL)
        self._code_text.delete("1.0", tk.END)
        self._code_text.config(state=tk.DISABLED)

    def _build_code_text_widget(self, parent):
        code_well = tk.Frame(parent, bg="#1e1e2e")
        code_well.pack(fill=tk.BOTH, expand=True)
        self._code_well = code_well

        self._code_text = tk.Text(
            code_well, height=4, font=mono(10), wrap=tk.NONE,
            bg="#1e1e2e", fg="#cdd6f4",
            insertbackground="#cdd6f4", insertwidth=0,
            selectbackground="#45475a", selectforeground="#cdd6f4",
            relief=tk.FLAT, bd=6, spacing1=1, spacing3=1,
            cursor="arrow",
        )
        scroll_y = ttk.Scrollbar(code_well, command=self._code_text.yview)
        scroll_x = ttk.Scrollbar(
            code_well, orient=tk.HORIZONTAL, command=self._code_text.xview)
        self._code_text.configure(
            yscrollcommand=scroll_y.set, xscrollcommand=scroll_x.set)
        scroll_y.pack(side=tk.RIGHT, fill=tk.Y)
        scroll_x.pack(side=tk.BOTTOM, fill=tk.X)
        self._code_text.pack(fill=tk.BOTH, expand=True)
        self._code_text.bind("<Key>", lambda e: "break")

        self._code_text.tag_configure("keyword", foreground="#cba6f7")
        self._code_text.tag_configure("func", foreground="#89b4fa")
        self._code_text.tag_configure("string", foreground="#a6e3a1")
        self._code_text.tag_configure("comment", foreground="#6c7086")
        self._code_text.tag_configure("number", foreground="#fab387")
        self._code_text.tag_configure("header", foreground="#6c7086")
        self._code_text.tag_configure(
            "element_data", foreground="#f9e2af", underline=True)
        self._code_text.tag_configure(
            "timeout_val", foreground="#fab387", underline=True)

    def _refresh_code_editor(self):
        if not self._code_editor_window:
            return

        recorder = self._recorder
        if recorder:
            rpc = self._rpc_server
            if not rpc:
                return
            self._rebuild_editor_steps(recorder, list(rpc.recording_events))
        elif self._editor_steps and self._last_recorder:
            for i, entry in enumerate(self._editor_steps):
                step = entry["step"]
                entry["code"] = self._last_recorder._step_to_code(step)
                entry["comment"] = self._last_recorder._build_step_comment(
                    step, i + 1)
        elif not self._editor_steps and self._last_recorder and self._last_recording_events:
            self._rebuild_editor_steps(self._last_recorder, self._last_recording_events)

        self._render_code_editor()

    def _rebuild_editor_steps(self, recorder, raw_events: list):
        self._last_recorder = recorder
        self._editor_event_count = len(raw_events)

        steps = recorder._build_steps(raw_events)
        actionable = [e for e in raw_events if e.get("action") != "ping"]

        editor_steps = []
        for i, step in enumerate(steps):
            comment = recorder._build_step_comment(step, i + 1)
            code = recorder._step_to_code(step)
            raw_evt = self._find_source_event(step, actionable)
            hit_nodes = raw_evt.get("hit_nodes") if raw_evt else None
            click_pos = (
                raw_evt.get("position", [0.5, 0.5]) if raw_evt else [0.5, 0.5])
            candidates = score_all_nodes(hit_nodes, click_pos) if hit_nodes else []
            editor_steps.append({
                "step": step,
                "comment": comment,
                "code": code,
                "candidates": candidates,
                "raw_event": raw_evt or {},
            })

        self._editor_steps = editor_steps

    @staticmethod
    def _find_source_event(step: dict, actionable: list) -> dict | None:
        fp = step.get("fallback_position") or step.get("target_fallback_position")
        if fp:
            for evt in actionable:
                if evt.get("position") == fp:
                    return evt

        action = step.get("action", "")
        if action == "input_text":
            text = step.get("text", "")
            for evt in actionable:
                if evt.get("action") == "input_text" and evt.get("text") == text:
                    return evt

        return actionable[-1] if actionable else None

    def _render_code_editor(self):
        txt = self._code_text
        txt.config(state=tk.NORMAL)
        txt.delete("1.0", tk.END)

        if not self._editor_steps:
            txt.config(state=tk.DISABLED)
            return

        txt.insert(tk.END, '"""\n', "header")
        txt.insert(tk.END, '录制脚本 (实时预览)\n', "header")
        txt.insert(tk.END, f'步骤数: {len(self._editor_steps)}\n', "header")
        txt.insert(tk.END, '"""\n\n\n', "header")
        txt.insert(tk.END, "async", "keyword")
        txt.insert(tk.END, " ")
        txt.insert(tk.END, "def", "keyword")
        txt.insert(tk.END, " run(bp):\n")

        for step_idx, entry in enumerate(self._editor_steps):
            if entry["comment"]:
                txt.insert(tk.END, f"    {entry['comment']}\n", "comment")
            txt.insert(tk.END, "    ")
            self._insert_code_with_highlights(txt, entry["code"], step_idx)
            txt.insert(tk.END, "\n")

        txt.see(tk.END)
        txt.config(state=tk.DISABLED)

    def _insert_code_with_highlights(self, txt, code, step_idx):
        import re as _re

        ed_tag = f"element_data___{step_idx}"
        to_tag = f"timeout_val___{step_idx}"

        txt.tag_configure(ed_tag, foreground="#f9e2af", underline=True)
        txt.tag_configure(to_tag, foreground="#fab387", underline=True)

        txt.tag_bind(ed_tag, "<Enter>", lambda e: txt.config(cursor="hand2"))
        txt.tag_bind(ed_tag, "<Leave>", lambda e: txt.config(cursor="arrow"))
        txt.tag_bind(to_tag, "<Enter>", lambda e: txt.config(cursor="hand2"))
        txt.tag_bind(to_tag, "<Leave>", lambda e: txt.config(cursor="arrow"))
        txt.tag_bind(ed_tag, "<Button-1>",
                     lambda e, si=step_idx: self._show_element_candidates(si))
        txt.tag_bind(to_tag, "<Button-1>",
                     lambda e, si=step_idx: self._show_timeout_editor(si))

        txt.insert(tk.END, "await", "keyword")
        txt.insert(tk.END, " ")

        func_match = _re.match(r'await\s+(bp\.\w+)\(', code)
        if not func_match:
            rest = code[len("await "):] if code.startswith("await ") else code
            txt.insert(tk.END, rest)
            return

        func_name = func_match.group(1)
        txt.insert(tk.END, func_name, "func")
        txt.insert(tk.END, "(")
        args_str = code[func_match.end():]
        if args_str.endswith(")"):
            args_str = args_str[:-1]
        self._insert_args_highlighted(txt, args_str, ed_tag, to_tag)
        txt.insert(tk.END, ")")

    def _insert_args_highlighted(self, txt, args_str, ed_tag, to_tag):
        import re as _re
        pos = 0
        s = args_str

        while pos < len(s):
            candidates = self._find_next_highlight(s, pos)
            if not candidates:
                self._insert_plain_args(txt, s[pos:])
                break

            candidates.sort(key=lambda x: x[1])
            kind, match_start = candidates[0]

            if match_start > pos:
                self._insert_plain_args(txt, s[pos:match_start])

            pos = self._insert_highlight_segment(
                txt, s, kind, match_start, ed_tag, to_tag)

    def _find_next_highlight(self, s, pos):
        import re as _re
        candidates = []
        patterns = [
            ('ed', r'element_data='),
            ('sc', r'scroll_element_data='),
            ('tgt', r'target_element_data='),
            ('to', r'timeout='),
        ]
        for kind, pat in patterns:
            m = _re.search(pat, s[pos:])
            if m:
                candidates.append((kind, pos + m.start()))
        return candidates

    def _insert_highlight_segment(self, txt, s, kind, match_start,
                                   ed_tag, to_tag):
        if kind == 'to':
            key = "timeout="
            val_start = match_start + len(key)
            val_end = self._find_arg_end(s, val_start)
            txt.insert(tk.END, key, "number")
            txt.insert(tk.END, s[val_start:val_end], to_tag)
            return val_end

        key_map = {'ed': "element_data=", 'sc': "scroll_element_data=",
                   'tgt': "target_element_data="}
        key = key_map[kind]
        val_start = match_start + len(key)
        val_end = self._find_dict_end(s, val_start)
        txt.insert(tk.END, key)
        txt.insert(tk.END, s[val_start:val_end], ed_tag)
        return val_end

    @staticmethod
    def _find_arg_end(s, start):
        depth = 0
        for i in range(start, len(s)):
            ch = s[i]
            if ch in ('(', '[', '{'):
                depth += 1
            elif ch in (')', ']', '}'):
                if depth == 0:
                    return i
                depth -= 1
            elif ch == ',' and depth == 0:
                return i
        return len(s)

    @staticmethod
    def _find_dict_end(s, start):
        if start >= len(s):
            return start
        opener = s[start]
        closer_map = {'{': '}', '[': ']'}
        closer = closer_map.get(opener)
        if not closer:
            return RecorderTab._find_arg_end(s, start)

        depth = 0
        for i in range(start, len(s)):
            if s[i] == opener:
                depth += 1
            elif s[i] == closer:
                depth -= 1
                if depth == 0:
                    return i + 1
        return len(s)

    def _insert_plain_args(self, txt, segment):
        import re as _re
        pos = 0
        for m in _re.finditer(r"'[^']*'|\"[^\"]*\"", segment):
            if m.start() > pos:
                txt.insert(tk.END, segment[pos:m.start()])
            txt.insert(tk.END, m.group(), "string")
            pos = m.end()
        if pos < len(segment):
            txt.insert(tk.END, segment[pos:])

    # ──── 候选元素弹窗 ────

    def _show_element_candidates(self, step_idx):
        if step_idx >= len(self._editor_steps):
            return
        entry = self._editor_steps[step_idx]
        candidates = entry.get("candidates", [])
        step = entry["step"]

        if not candidates:
            self._log("此步骤没有候选元素数据", "warn")
            return

        current_locator = self._get_current_locator(step)
        self._destroy_popup('_candidates_popup')

        c = self._palette
        owner = self._code_editor_window or self.root
        popup = tk.Toplevel(owner)
        self._candidates_popup = popup
        popup.title("射线识别结果")
        popup.configure(bg=c['bg'])
        popup.attributes('-topmost', True)
        popup.resizable(True, True)
        popup.transient(owner)

        tk.Label(
            popup, text=f"射线识别结果（共 {len(candidates)} 个候选）",
            bg=c['bg'], fg=c['text'], font=font(11, bold=True),
        ).pack(padx=14, pady=(10, 6))
        tk.Frame(popup, bg=c['border'], height=1).pack(fill=tk.X, padx=14)

        list_frame = tk.Frame(popup, bg=c['card'])
        list_frame.pack(fill=tk.BOTH, expand=True, padx=14, pady=8)

        canvas = tk.Canvas(list_frame, bg=c['card'], highlightthickness=0)
        scrollbar = ttk.Scrollbar(
            list_frame, orient=tk.VERTICAL, command=canvas.yview)
        inner = tk.Frame(canvas, bg=c['card'])
        inner.bind("<Configure>",
                   lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        cw_id = canvas.create_window((0, 0), window=inner, anchor=tk.NW)
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.bind("<Configure>",
                    lambda e: canvas.itemconfigure(cw_id, width=e.width))
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        for ci, cand in enumerate(candidates):
            self._build_candidate_row(
                inner, c, cand, current_locator, step_idx, popup, ci,
                len(candidates))

        self._position_popup_center(popup, owner)

    def _get_current_locator(self, step):
        ed = step.get("element_data") or step.get("target_element_data")
        return ed.get("locator", "") if ed else ""

    def _build_candidate_row(self, inner, c, cand, current_locator,
                              step_idx, popup, ci, total):
        cand_path = cand.get("path", "")
        cand_name = cand.get("name", "?")
        cand_score = cand.get("score", 0)
        is_current = (cand_path == current_locator)

        item = tk.Frame(inner, bg=c['card'], cursor="hand2")
        item.pack(fill=tk.X, pady=(0, 2))

        marker = "●" if is_current else "○"
        fg_color = c['blue'] if is_current else c['text']
        score_fg = c['green'] if is_current else c['text_sec']

        top_row = tk.Frame(item, bg=c['card'])
        top_row.pack(fill=tk.X, padx=8, pady=(4, 0))
        tk.Label(
            top_row, text=marker, bg=c['card'], fg=fg_color, font=font(10),
        ).pack(side=tk.LEFT)
        tk.Label(
            top_row, text=f" {cand_name}", bg=c['card'], fg=fg_color,
            font=font(10, bold=is_current),
        ).pack(side=tk.LEFT)
        tk.Label(
            top_row, text=f"score: {cand_score:.2f}",
            bg=c['card'], fg=score_fg, font=mono(9),
        ).pack(side=tk.RIGHT)

        tk.Label(
            item, text=f"  path: {cand_path}", bg=c['card'],
            fg=c['text_sec'], font=mono(8), anchor=tk.W,
        ).pack(fill=tk.X, padx=8, pady=(0, 4))

        if not is_current:
            widgets = [item, top_row] + list(top_row.winfo_children()) + list(
                item.winfo_children())
            for w in widgets:
                w.bind("<Button-1>", lambda e, si=step_idx, cd=cand: (
                    self._apply_element_change(si, cd), popup.destroy()))

        if ci < total - 1:
            tk.Frame(inner, bg=c['border'], height=1).pack(fill=tk.X, padx=4)

    def _apply_element_change(self, step_idx, new_node):
        if step_idx >= len(self._editor_steps):
            return
        entry = self._editor_steps[step_idx]
        step = entry["step"]

        new_locator = new_node.get("path", "")
        new_focus = new_node.get("focus", [0.5, 0.5])
        new_name = new_node.get("name", "")
        new_score = new_node.get("score", 0)

        step["element_name"] = new_name
        step["total_score"] = new_score

        if step.get("element_data"):
            step["element_data"]["locator"] = new_locator
            step["focus"] = new_focus
        elif step.get("target_element_data"):
            step["target_element_data"]["locator"] = new_locator
            step["target_focus"] = new_focus

        raw_evt = entry.get("raw_event")
        if raw_evt and raw_evt.get("hit_nodes"):
            raw_evt["_override_element"] = {
                "locator": new_locator, "focus": new_focus,
                "name": new_name, "score": new_score,
            }

        self._log(
            f"Step {step_idx + 1}: 元素已切换为 {new_name} "
            f"(score={new_score:.2f})", "ok")
        self._refresh_code_editor()
        self._resave_script()

    # ──── timeout 编辑弹窗 ────

    def _show_timeout_editor(self, step_idx):
        if step_idx >= len(self._editor_steps):
            return
        entry = self._editor_steps[step_idx]
        step = entry["step"]
        current_timeout = step.get("timeout", 0)

        self._destroy_popup('_timeout_popup')

        c = self._palette
        owner = self._code_editor_window or self.root
        popup = tk.Toplevel(owner)
        self._timeout_popup = popup
        popup.title("编辑 timeout")
        popup.configure(bg=c['bg'])
        popup.attributes('-topmost', True)
        popup.resizable(False, False)
        popup.transient(owner)

        tk.Label(
            popup, text="timeout (秒)", bg=c['bg'], fg=c['text'],
            font=font(10, bold=True),
        ).pack(padx=14, pady=(10, 6))

        input_row = tk.Frame(popup, bg=c['bg'])
        input_row.pack(padx=14, pady=(0, 8))

        timeout_var = tk.StringVar(value=str(current_timeout))
        timeout_entry = tk.Entry(
            input_row, textvariable=timeout_var, width=10,
            font=mono(10), relief=tk.FLAT, bd=0, bg="#f1f5f9",
            highlightthickness=1, highlightbackground=c['border'],
            highlightcolor=c['blue'],
        )
        timeout_entry.pack(side=tk.LEFT, padx=(0, 8), ipady=4)
        timeout_entry.select_range(0, tk.END)
        timeout_entry.focus_set()

        def _confirm():
            try:
                new_val = float(timeout_var.get())
                if new_val < 0:
                    raise ValueError
            except ValueError:
                self._log("timeout 无效，请输入非负数", "err")
                return
            self._apply_timeout_change(step_idx, new_val)
            popup.destroy()

        def _on_key(event):
            if event.keysym == 'Return':
                _confirm()
            elif event.keysym == 'Escape':
                popup.destroy()

        timeout_entry.bind("<Key>", _on_key)

        btn_row = tk.Frame(popup, bg=c['bg'])
        btn_row.pack(padx=14, pady=(0, 12))
        self._make_btn(
            btn_row, "确定", _confirm,
            bg=c['green'], hover=c['green_h'], small=True,
        ).pack(side=tk.LEFT, padx=(0, 4))
        self._make_btn(
            btn_row, "取消", popup.destroy,
            bg=c['gray_btn'], hover=c['gray_h'], small=True,
        ).pack(side=tk.LEFT)

        self._position_popup_center(popup, owner)

    def _apply_timeout_change(self, step_idx, new_timeout):
        if step_idx >= len(self._editor_steps):
            return
        entry = self._editor_steps[step_idx]
        step = entry["step"]
        old_timeout = step.get("timeout", 0)
        step["timeout"] = new_timeout

        raw_evt = entry.get("raw_event")
        if raw_evt:
            raw_evt["_override_timeout"] = new_timeout

        self._log(
            f"Step {step_idx + 1}: timeout {old_timeout} → {new_timeout}", "ok")
        self._refresh_code_editor()
        self._resave_script()

    def _resave_script(self):
        recorder = self._last_recorder
        if not recorder:
            return
        filepath = self._file_var.get().strip()
        if not filepath or not filepath.endswith(".py"):
            return
        steps = [e["step"] for e in self._editor_steps]
        try:
            name = os.path.splitext(os.path.basename(filepath))[0]
            recorder.output_dir = Path(os.path.dirname(filepath))
            recorder._save_py(steps, name=name)
            self._log(f"脚本已更新: {filepath}", "ok")
        except Exception as ex:
            self._log(f"保存脚本失败: {ex}", "err")

    # ──── 弹窗工具 ────

    def _destroy_popup(self, attr_name):
        existing = getattr(self, attr_name, None)
        if not existing:
            return
        try:
            existing.destroy()
        except Exception:
            pass

    def _position_popup_center(self, popup, owner):
        popup.update_idletasks()
        pw = popup.winfo_reqwidth()
        ph = popup.winfo_reqheight()
        rx = owner.winfo_rootx() + (owner.winfo_width() - pw) // 2
        ry = owner.winfo_rooty() + (owner.winfo_height() - ph) // 2
        popup.geometry(f"+{max(rx, 0)}+{max(ry, 0)}")

    # ================================================================
    #  ConnectionMixin 钩子
    # ================================================================

    async def before_server_stop(self):
        if self._recording:
            try:
                await self._async_stop_recording()
            except Exception:
                pass
        if self._playing and self._playback_task:
            self._playback_task.cancel()

    # ================================================================
    #  生命周期
    # ================================================================

    def shutdown(self):
        if not self._gui_log_handler:
            return
        logging.getLogger().removeHandler(self._gui_log_handler)
        self._gui_log_handler = None


# ============================================================================
#  独立运行入口
# ============================================================================

def main():
    from gui.platform_compat import add_menu_command
    from gui.settings_dialog import open_settings

    root = tk.Tk()
    root.title("录制回放工具")
    root.geometry("920x780")
    root.minsize(700, 560)
    ttk.Style().theme_use("clam")

    tab = RecorderTab(root)

    menubar = tk.Menu(root, tearoff=False)
    add_menu_command(
        menubar, "设置",
        lambda: open_settings(
            root, tab._config, tab._save_config, tab._palette,
            tabs=("path", "recorder"),
        ),
    )
    root.config(menu=menubar)

    root.protocol("WM_DELETE_WINDOW", lambda: _on_close(tab))

    port = tab._config.get("port", 5101)
    tab._schedule(tab._conn_start_server(port))
    root.mainloop()


def _on_close(tab):
    if tab._server_running:
        future = tab._schedule(tab._conn_stop_server())
        future.add_done_callback(lambda _: tab._ui(lambda: _force_close(tab)))
        tab.root.after(5000, lambda: _force_close(tab))
        return
    _force_close(tab)


def _force_close(tab):
    tab.shutdown()
    try:
        tab._loop.call_soon_threadsafe(tab._loop.stop)
    except RuntimeError:
        pass
    try:
        tab.root.destroy()
    except tk.TclError:
        pass


if __name__ == "__main__":
    main()
