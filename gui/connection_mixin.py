"""
WebSocket 连接管理 Mixin

提供连接状态属性（支持嵌入/独立双模式）和 WebSocket 服务启停方法。
独立模式下可构建连接状态栏 UI。

子类需提供:
    self._app   : MainApp 实例或 None
    self._loop  : asyncio 事件循环
    self._log(msg, tag)  : 日志输出
    self._ui(fn)         : 调度到 UI 线程
    self._refresh_ui()   : 刷新 UI 状态
    self._schedule(coro) : 调度协程到事件循环
"""
import asyncio
import tkinter as tk

import websockets

from common.ws_server import RPCServer
from gui.platform_compat import font, mono, FlatButton


class ConnectionMixin:
    """WebSocket 连接管理 Mixin。

    嵌入模式（_app 非 None）: 属性委托给 _app，服务由 _app 管理。
    独立模式（_app 为 None）: 属性存自身，可直接调用服务管理方法。
    """

    # ------------------------------------------------------------------
    #  初始化
    # ------------------------------------------------------------------

    def _init_standalone_connection(self):
        self.__dict__['_rpc_server'] = None
        self.__dict__['_ws_server'] = None
        self.__dict__['_connected'] = False
        self.__dict__['_server_running'] = False
        self.__dict__['_current_port'] = 0

    # ------------------------------------------------------------------
    #  独立模式连接状态栏 UI
    # ------------------------------------------------------------------

    def _build_connection_bar(self, parent, palette: dict):
        c = palette
        self._conn_bar = bar = tk.Frame(parent, bg=c['red'], height=38)
        bar.pack(fill=tk.X, padx=10, pady=(6, 0))
        bar.pack_propagate(False)

        self._conn_status_var = tk.StringVar(value="  ● 服务未启动")
        self._conn_status_lbl = tk.Label(
            bar, textvariable=self._conn_status_var,
            bg=c['red'], fg="white", font=font(10, bold=True),
        )
        self._conn_status_lbl.pack(side=tk.LEFT, padx=6)

        self._conn_btn = FlatButton(
            bar, text="▶ 启动服务", command=self._on_toggle_conn,
            bg="#ef4444", fg="white", hover="#f87171",
            btn_font=font(10, bold=True), padx=14, pady=2,
        )
        self._conn_btn._default_bg = "#ef4444"
        self._conn_btn._default_hover = "#f87171"
        self._conn_btn.pack(side=tk.RIGHT, padx=(0, 8), pady=4)

        self._conn_port_var = tk.StringVar(
            value=str(self._config.get("port", 5101)))
        self._conn_port_entry = tk.Entry(
            bar, textvariable=self._conn_port_var, width=5,
            font=mono(10), relief=tk.FLAT, bd=0,
            bg="#fef2f2", fg=c['text'], insertbackground=c['text'],
        )
        self._conn_port_entry.pack(side=tk.RIGHT, ipady=2, padx=(0, 8), pady=5)

        self._conn_port_label = tk.Label(
            bar, text="端口:", bg=c['red'], fg="#fecaca", font=font(10))
        self._conn_port_label.pack(side=tk.RIGHT, padx=(0, 2))

        self._conn_ip_var = tk.StringVar(value=self._detect_local_ip())
        self._conn_ip_lbl = tk.Label(
            bar, textvariable=self._conn_ip_var,
            bg=c['red'], fg="#fecaca", font=mono(10),
        )
        self._conn_ip_lbl.pack(side=tk.RIGHT, padx=(0, 10))

        self._conn_ip_label = tk.Label(
            bar, text="IP:", bg=c['red'], fg="#fecaca", font=font(10))
        self._conn_ip_label.pack(side=tk.RIGHT, padx=(0, 2))

    @staticmethod
    def _detect_local_ip() -> str:
        import socket as _sock
        try:
            s = _sock.socket(_sock.AF_INET, _sock.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
            return ip
        except Exception:
            return "?"

    # ------------------------------------------------------------------
    #  状态栏按钮回调
    # ------------------------------------------------------------------

    def _on_toggle_conn(self):
        if self._server_running:
            self._log("正在停止服务…")
            self._schedule(self._conn_stop_server())
            return

        try:
            port = int(self._conn_port_var.get())
        except ValueError:
            self._log("端口号无效，请输入数字", "err")
            return

        self._config["port"] = port
        self._log(f"正在启动服务，端口 {port}…")
        self._schedule(self._conn_start_server(port))

    # ------------------------------------------------------------------
    #  刷新连接状态栏
    # ------------------------------------------------------------------

    def _refresh_connection_bar(self):
        if not hasattr(self, '_conn_bar'):
            return

        c = self._palette
        bar_bg = self._resolve_bar_color(c)
        self._apply_bar_style(c, bar_bg)

    def _resolve_bar_color(self, c: dict) -> str:
        if not self._server_running:
            self._conn_status_var.set("  ● 服务未启动")
            return c['red']
        if not self._connected:
            self._conn_status_var.set("  ● 等待客户端连接…")
            return c['amber']
        self._conn_status_var.set("  ● 已连接")
        return c['green']

    def _apply_bar_style(self, c: dict, bar_bg: str):
        self._conn_bar.config(bg=bar_bg)
        self._conn_status_lbl.config(bg=bar_bg)
        self._conn_port_label.config(bg=bar_bg)

        btn_colors = {
            c['red']:   ("#ef4444", "#f87171"),
            c['amber']: ("#f59e0b", "#fbbf24"),
            c['green']: ("#22c55e", "#4ade80"),
        }
        btn_bg, btn_hover = btn_colors.get(bar_bg, ("#ef4444", "#f87171"))

        label_fg = {
            c['red']: "#fecaca", c['amber']: "#fef3c7", c['green']: "#bbf7d0",
        }.get(bar_bg, "#fecaca")
        entry_bg = {
            c['red']: "#fef2f2", c['amber']: "#fffbeb", c['green']: "#f0fdf4",
        }.get(bar_bg, "#fef2f2")

        self._conn_port_label.config(fg=label_fg)
        self._conn_port_entry.config(bg=entry_bg)
        self._conn_ip_label.config(bg=bar_bg, fg=label_fg)
        self._conn_ip_lbl.config(bg=bar_bg, fg=label_fg)

        self._conn_btn.config(
            text="■ 停止服务" if self._server_running else "▶ 启动服务")
        self._conn_btn._default_bg = btn_bg
        self._conn_btn._default_hover = btn_hover
        self._conn_btn.config(bg=btn_bg, fg="white")

    # ------------------------------------------------------------------
    #  连接状态属性（嵌入模式委托 _app，独立模式存 __dict__）
    # ------------------------------------------------------------------

    @property
    def _rpc_server(self):
        if self._app:
            return self._app.rpc_server
        return self.__dict__.get('_rpc_server')

    @_rpc_server.setter
    def _rpc_server(self, v):
        if not self._app:
            self.__dict__['_rpc_server'] = v

    @property
    def _connected(self):
        if self._app:
            return self._app.connected
        return self.__dict__.get('_connected', False)

    @_connected.setter
    def _connected(self, v):
        if not self._app:
            self.__dict__['_connected'] = v

    @property
    def _server_running(self):
        if self._app:
            return self._app.server_running
        return self.__dict__.get('_server_running', False)

    @_server_running.setter
    def _server_running(self, v):
        if not self._app:
            self.__dict__['_server_running'] = v

    @property
    def _current_port(self):
        if self._app:
            return self._app.current_port
        return self.__dict__.get('_current_port', 0)

    @_current_port.setter
    def _current_port(self, v):
        if not self._app:
            self.__dict__['_current_port'] = v

    # ------------------------------------------------------------------
    #  WebSocket 服务管理
    # ------------------------------------------------------------------

    async def _conn_start_server(self, port: int):
        self._server_running = True
        self._current_port = port
        self._ui(self._refresh_ui)
        try:
            self.__dict__['_ws_server'] = await websockets.serve(
                self._conn_ws_handler, "0.0.0.0", port)
            self._ui(lambda: self._log(
                f"服务已启动 ws://0.0.0.0:{port}，等待客户端连接…", "ok"))
            self._ui(self._refresh_ui)
            self._ui(self.on_server_started)
        except Exception as e:
            self._server_running = False
            self._current_port = 0
            err_msg = str(e)
            self._ui(lambda: self._log(f"启动服务失败: {err_msg}", "err"))
            self._ui(self._refresh_ui)

    async def _conn_ws_handler(self, ws):
        if self._rpc_server is not None:
            await ws.close()
            return

        self._rpc_server = RPCServer(ws)
        await self._rpc_server.start()
        self._rpc_server.handle_msg_start()
        self._connected = True
        self._ui(lambda: self._log("客户端已连接", "ok"))
        self._ui(self._refresh_ui)
        self._ui(self.on_connected)

        try:
            await self._rpc_server.listener_task
        except asyncio.CancelledError:
            pass
        except Exception as e:
            err_msg = str(e)
            self._ui(lambda: self._log(f"连接异常断开: {err_msg}", "err"))
        finally:
            self._handle_disconnect(ws)

    def _handle_disconnect(self, ws):
        close_code = getattr(ws, 'close_code', None)
        close_reason = getattr(ws, 'close_reason', None) or ''
        self._connected = False
        self._rpc_server = None
        detail = f" (code={close_code}, reason={close_reason})" if close_code else ""
        self._ui(lambda: self._log(f"客户端已断开{detail}", "warn"))
        self._ui(self.on_disconnected)
        self._ui(self._refresh_ui)

    async def _conn_stop_server(self):
        await self.before_server_stop()

        if self._rpc_server:
            try:
                await self._rpc_server.close()
            except Exception:
                pass
            self._rpc_server = None

        ws_server = self.__dict__.get('_ws_server')
        if ws_server:
            ws_server.close()
            await ws_server.wait_closed()
            self.__dict__['_ws_server'] = None

        self._server_running = False
        self._current_port = 0
        self._connected = False
        self._ui(lambda: self._log("服务已停止"))
        self._ui(self._refresh_ui)

    async def _conn_restart_server(self, new_port: int):
        await self._conn_stop_server()
        await self._conn_start_server(new_port)

    # ------------------------------------------------------------------
    #  回调钩子（子类可覆盖）
    # ------------------------------------------------------------------

    def on_server_started(self):
        pass

    def on_connected(self):
        pass

    def on_disconnected(self):
        pass

    async def before_server_stop(self):
        pass
