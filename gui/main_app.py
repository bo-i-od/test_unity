"""
测试工具 - 主入口（录制回放单页签版本）

使用方式:
    python -m gui.main_app
    python gui/main_app.py
"""
import sys
import os

if sys.platform == "darwin":
    os.environ.setdefault("NSApplicationSupportsSecureRestorableState", "YES")

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import asyncio
import ctypes
import json
import queue
import threading
import tkinter as tk
from tkinter import ttk

from gui.connection_mixin import ConnectionMixin
from gui.settings_dialog import open_settings
from gui.platform_compat import (
    IS_MAC, font, mono, FlatButton, add_menu_command,
)


def _enable_dpi_awareness():
    if not hasattr(ctypes, 'windll'):
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def resource_path(relative_path):
    try:
        base_path = sys._MEIPASS
    except AttributeError:
        base_path = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base_path, relative_path)


class MainApp(ConnectionMixin):
    def __init__(self):
        _enable_dpi_awareness()

        self.root = tk.Tk()
        self.root.title("Unity 录制回放工具")

        self._set_window_geometry()
        ttk.Style().theme_use("clam")
        if IS_MAC:
            self.root.option_add("*highlightThickness", 0)

        self._init_async_infra()
        self._init_connection_state()
        self._init_config()
        self._build_ui()
        self._poll_ui_queue()

    # ================================================================
    #  初始化
    # ================================================================

    def _set_window_geometry(self):
        sx = self.root.winfo_screenwidth()
        sy = self.root.winfo_screenheight()
        w = min(920, sx - 40)
        h = min(900, sy - 80)
        min_w = min(780, sx - 40)
        min_h = min(600, sy - 80)
        self.root.geometry(
            f"{w}x{h}+{(sx - w) // 2}+{max((sy - h) // 2 - 20, 0)}")
        self.root.minsize(min_w, min_h)

    def _init_async_infra(self):
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(
            target=self._loop.run_forever, daemon=True)
        self._thread.start()
        self._ui_queue: queue.Queue = queue.Queue()

    def _init_connection_state(self):
        self._app = None
        self._init_standalone_connection()
        self._port_change_timer = None

    def _init_config(self):
        self._config_path = os.path.join(
            os.path.dirname(__file__), 'gui_config.json')
        self.config = self._load_config()

    # ================================================================
    #  公共属性（供 RecorderTab 读取）
    # ================================================================

    @property
    def rpc_server(self):
        return self._rpc_server

    @property
    def connected(self):
        return self._connected

    @property
    def server_running(self):
        return self._server_running

    @property
    def current_port(self):
        return self._current_port

    # ================================================================
    #  配置持久化
    # ================================================================

    def _load_config(self) -> dict:
        try:
            with open(self._config_path, 'r', encoding='utf-8') as f:
                return json.load(f)
        except (FileNotFoundError, json.JSONDecodeError):
            return {}

    def save_config(self):
        try:
            with open(self._config_path, 'w', encoding='utf-8') as f:
                json.dump(self.config, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    @property
    def storage_path(self) -> str:
        p = self.config.get("storage_path", "")
        return p if p else os.path.dirname(__file__)

    @property
    def recorder_scripts_dir(self) -> str:
        d = os.path.join(self.storage_path, "recordingScripts")
        os.makedirs(d, exist_ok=True)
        return d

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

        self.root.configure(bg=c['bg'])
        self._apply_ttk_styles(c)
        self._build_menubar()
        self._build_status_bar(c)
        self._build_recorder_tab(c)

    def _apply_ttk_styles(self, c):
        s = ttk.Style()
        s.layout("Vertical.TScrollbar", [
            ("Vertical.Scrollbar.trough", {
                "sticky": "ns",
                "children": [
                    ("Vertical.Scrollbar.thumb", {"sticky": "nswe", "expand": 1})
                ]
            })
        ])
        s.configure("TCombobox",
                    fieldbackground="#f1f5f9", background="#e2e8f0",
                    foreground=c['text'], arrowcolor=c['text_sec'],
                    borderwidth=1, relief="flat", padding=[4, 3])
        s.map("TCombobox",
              fieldbackground=[("readonly", "#f1f5f9"), ("focus", "#ffffff")],
              bordercolor=[("focus", c['blue']), ("!focus", c['border'])],
              arrowcolor=[("active", c['text'])])
        s.configure("TScrollbar",
                    background="#c0c8d2", troughcolor=c['bg'],
                    bordercolor=c['bg'], lightcolor=c['bg'], darkcolor=c['bg'],
                    borderwidth=0, relief="flat", width=9, gripcount=0)
        s.map("TScrollbar",
              background=[("active", "#9aa4b0"), ("pressed", "#7d8694")])

    def _build_menubar(self):
        menubar = tk.Menu(self.root, tearoff=False)
        add_menu_command(menubar, "设置", self._open_settings)
        self.root.config(menu=menubar)

    def _build_status_bar(self, c):
        self._status_bar = tk.Frame(self.root, bg=c['red'], height=38)
        self._status_bar.pack(fill=tk.X, padx=10, pady=(6, 0))
        self._status_bar.pack_propagate(False)

        self._conn_status_var = tk.StringVar(value="  ● 服务未启动")
        self._conn_status_lbl = tk.Label(
            self._status_bar, textvariable=self._conn_status_var,
            bg=c['red'], fg="white", font=font(10, bold=True),
        )
        self._conn_status_lbl.pack(side=tk.LEFT, padx=6)

        self._btn_server = FlatButton(
            self._status_bar, text="▶ 启动服务",
            command=self._on_toggle_server,
            bg="#ef4444", fg="white", hover="#f87171",
            btn_font=font(10, bold=True), padx=14, pady=2,
        )
        self._btn_server._default_bg = "#ef4444"
        self._btn_server._default_fg = "white"
        self._btn_server._default_hover = "#f87171"
        self._btn_server.pack(side=tk.RIGHT, padx=(0, 8), pady=4)

        self._port_var = tk.StringVar(
            value=str(self.config.get("port", 5101)))
        self._port_entry = tk.Entry(
            self._status_bar, textvariable=self._port_var, width=5,
            font=mono(10), relief=tk.FLAT, bd=0,
            bg="#fef2f2", fg=c['text'], insertbackground=c['text'],
        )
        self._port_entry.pack(side=tk.RIGHT, ipady=2, padx=(0, 8), pady=5)
        self._port_label = tk.Label(
            self._status_bar, text="端口:", bg=c['red'], fg="#fecaca",
            font=font(10),
        )
        self._port_label.pack(side=tk.RIGHT, padx=(0, 2))

        self._ip_var = tk.StringVar(value=self._detect_local_ip())
        self._ip_val_label = tk.Label(
            self._status_bar, textvariable=self._ip_var,
            bg=c['red'], fg="#fecaca", font=mono(10),
        )
        self._ip_val_label.pack(side=tk.RIGHT, padx=(0, 10))
        self._ip_label = tk.Label(
            self._status_bar, text="IP:", bg=c['red'], fg="#fecaca",
            font=font(10),
        )
        self._ip_label.pack(side=tk.RIGHT, padx=(0, 2))

        self._port_var.trace_add("write", self._on_port_changed)

    def _build_recorder_tab(self, c):
        from gui.recorder_gui import RecorderTab
        rec_frame = tk.Frame(self.root, bg=c['bg'])
        rec_frame.pack(fill=tk.BOTH, expand=True)
        self._recorder_tab = RecorderTab(rec_frame, self)

    # ================================================================
    #  状态栏刷新
    # ================================================================

    def _refresh_ui(self):
        c = self._palette
        bar_bg = self._resolve_bar_bg(c)
        self._apply_status_bar_style(c, bar_bg)
        self._recorder_tab._refresh_ui()

    def _resolve_bar_bg(self, c) -> str:
        if not self._server_running:
            self._conn_status_var.set("  ● 服务未启动")
            return c['red']
        if not self._connected:
            self._conn_status_var.set("  ● 等待客户端连接…")
            return c['amber']
        self._conn_status_var.set("  ● 已连接")
        return c['green']

    def _apply_status_bar_style(self, c, bar_bg):
        self._status_bar.config(bg=bar_bg)
        self._conn_status_lbl.config(bg=bar_bg)
        self._port_label.config(bg=bar_bg)
        self._ip_label.config(bg=bar_bg)
        self._ip_val_label.config(bg=bar_bg)

        label_fg = {
            c['red']: "#fecaca", c['amber']: "#fef3c7", c['green']: "#bbf7d0",
        }.get(bar_bg, "#fecaca")
        entry_bg = {
            c['red']: "#fef2f2", c['amber']: "#fffbeb", c['green']: "#f0fdf4",
        }.get(bar_bg, "#fef2f2")

        self._port_label.config(fg=label_fg)
        self._port_entry.config(bg=entry_bg)
        self._ip_label.config(fg=label_fg)
        self._ip_val_label.config(fg=label_fg)

        btn_colors = {
            c['red']:   ("#ef4444", "#f87171"),
            c['amber']: ("#f59e0b", "#fbbf24"),
            c['green']: ("#22c55e", "#4ade80"),
        }
        btn_bg, btn_hover = btn_colors.get(bar_bg, ("#ef4444", "#f87171"))

        self._btn_server.config(
            text="■ 停止服务" if self._server_running else "▶ 启动服务")
        self._btn_server._default_bg = btn_bg
        self._btn_server._default_hover = btn_hover
        self._btn_server.config(bg=btn_bg, fg="white")

    # ================================================================
    #  服务管理
    # ================================================================

    def _on_toggle_server(self):
        if self._server_running:
            self._recorder_tab._log("正在停止服务…")
            self._schedule(self._conn_stop_server())
            return

        try:
            port = int(self._port_var.get())
        except ValueError:
            self._recorder_tab._log("端口号无效", "err")
            return

        self.config["port"] = port
        self.save_config()
        self._recorder_tab._log(f"正在启动服务，端口 {port}…")
        self._schedule(self._conn_start_server(port))

    def _on_port_changed(self, *_args):
        if self._port_change_timer is not None:
            self.root.after_cancel(self._port_change_timer)
        self._port_change_timer = self.root.after(
            500, self._apply_port_change)

    def _apply_port_change(self):
        self._port_change_timer = None
        try:
            port = int(self._port_var.get())
        except ValueError:
            return
        self.config["port"] = port
        self.save_config()

    # ================================================================
    #  设置
    # ================================================================

    def _open_settings(self):
        open_settings(
            self.root, self.config, self.save_config, self._palette,
            tabs=("path", "recorder"),
        )

    # ================================================================
    #  调度
    # ================================================================

    def _schedule(self, coro):
        return asyncio.run_coroutine_threadsafe(coro, self._loop)

    def _ui(self, fn):
        self._ui_queue.put(fn)

    def _log(self, msg, tag=""):
        self._recorder_tab._log(msg, tag)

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

    # ================================================================
    #  ConnectionMixin 钩子
    # ================================================================

    def on_server_started(self):
        pass

    def on_connected(self):
        pass

    def on_disconnected(self):
        pass

    async def before_server_stop(self):
        await self._recorder_tab.before_server_stop()

    # ================================================================
    #  生命周期
    # ================================================================

    def run(self):
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        port = self.config.get("port", 5101)
        self._schedule(self._conn_start_server(port))
        self.root.mainloop()

    def _on_close(self):
        if self._server_running:
            future = self._schedule(self._conn_stop_server())
            future.add_done_callback(
                lambda _: self._ui(self._force_close))
            self.root.after(5000, self._force_close)
            return
        self._force_close()

    def _force_close(self):
        self._recorder_tab.shutdown()
        try:
            self._loop.call_soon_threadsafe(self._loop.stop)
        except RuntimeError:
            pass
        try:
            self.root.destroy()
        except tk.TclError:
            pass


# ============================================================================
#  入口
# ============================================================================

def main():
    app = MainApp()
    app.run()


if __name__ == "__main__":
    main()
