"""
跨平台 GUI 兼容层

解决 macOS 上 tkinter 的核心问题:
  1. tk.Button 的 bg/fg 被 Aqua 主题覆盖 → 用 tk.Label 模拟按钮
  2. Windows 专属字体不存在 → 平台自适应字体
  3. menubar.add_command 在 macOS 不显示 → 改用 cascade
"""
import sys
import tkinter as tk

IS_MAC = sys.platform == "darwin"

# ── 字体 ──────────────────────────────────────────────────────────
FONT_FAMILY = "PingFang SC" if IS_MAC else "Microsoft YaHei UI"
MONO_FONT = "Menlo" if IS_MAC else "Consolas"
ICON_FONT = ("Apple Symbols", 14) if IS_MAC else ("Segoe UI Symbol", 10)
_SZ = 4 if IS_MAC else 0


def font(size: int = 10, bold: bool = False):
    s = size + _SZ
    w = "bold" if bold else ""
    return (FONT_FAMILY, s, w) if w else (FONT_FAMILY, s)


def mono(size: int = 10):
    return (MONO_FONT, size + _SZ)


# ── 按钮（用 Label 模拟，macOS/Windows 上 bg/fg 一致）──────────

class FlatButton(tk.Label):
    """跨平台扁平按钮，基于 tk.Label，bg/fg 在所有平台生效。"""

    def __init__(self, parent, text="", command=None, bg="#333", fg="white",
                 hover=None, active_fg=None, width=None, small=False,
                 btn_font=None, padx=None, pady=None, **kw):
        hover = hover or bg
        btn_font = btn_font or (font(9, bold=True) if small else font(10, bold=True))
        padx = padx if padx is not None else (8 if small else 12)
        pady = pady if pady is not None else (2 if small else 4)

        super().__init__(
            parent, text=text, bg=bg, fg=fg, font=btn_font,
            padx=padx, pady=pady, cursor="hand2",
        )
        if width:
            super().config(width=width)

        self._command = command
        self._default_bg = bg
        self._default_fg = fg
        self._default_hover = hover
        self._enabled = True

        self.bind("<Button-1>", self._on_click)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)

    def _on_click(self, _e=None):
        if not self._enabled:
            return
        if not self._command:
            return
        self._command()

    def _on_enter(self, _e=None):
        if not self._enabled:
            return
        super().config(bg=self._default_hover)

    def _on_leave(self, _e=None):
        if not self._enabled:
            return
        super().config(bg=self._default_bg)

    def config(self, **kw):
        text = kw.pop("text", None)
        fg = kw.pop("fg", None)
        bg = kw.pop("bg", None)
        state = kw.pop("state", None)
        command = kw.pop("command", None)
        cursor = kw.pop("cursor", None)
        kw.pop("activebackground", None)
        kw.pop("activeforeground", None)

        if text is not None:
            super().config(text=text)
        if fg is not None:
            super().config(fg=fg)
        if bg is not None:
            super().config(bg=bg)
        if command is not None:
            self._command = command
        if state == tk.DISABLED:
            self._enabled = False
            super().config(cursor="arrow")
        elif state == tk.NORMAL:
            self._enabled = True
            super().config(cursor="hand2")
        if cursor is not None:
            super().config(cursor=cursor)
        if kw:
            super().config(**kw)

    configure = config

    def cget(self, key):
        if key == "state":
            return tk.NORMAL if self._enabled else tk.DISABLED
        return super().cget(key)

    def __getitem__(self, key):
        return self.cget(key)


class IconButton(FlatButton):
    """固定尺寸的图标按钮"""

    def __init__(self, parent, text="", command=None, size=22,
                 bg="#64748b", fg="white", hover="#475569",
                 btn_font=None, **kw):
        btn_font = btn_font or ICON_FONT
        super().__init__(
            parent, text=text, command=command,
            bg=bg, fg=fg, hover=hover, btn_font=btn_font,
            padx=6, pady=2, **kw,
        )


# ── 自定义下拉选框（替代 ttk.Combobox，macOS 兼容）─────────────

class DropdownSelect(tk.Frame):
    """自定义下拉选框，弹出列表跟随窗口移动。"""

    def __init__(self, parent, textvariable=None, width=20,
                 entry_font=None, bg="#ffffff", fg="#333333",
                 highlight="#2563eb", readonly=False, **kw):
        super().__init__(
            parent, bg=bg, highlightthickness=1,
            highlightbackground="#cbd5e1", highlightcolor=highlight,
        )
        self._var = textvariable or tk.StringVar()
        self._values: list[str] = []
        self._open = False
        self._highlight = highlight
        self._bg = bg
        self._fg = fg
        self._entry_font = entry_font or mono(9)
        self._popup: tk.Toplevel | None = None
        self._bind_ids: dict[str, str] = {}
        self._readonly = readonly
        self._disabled = False

        self._entry = tk.Entry(
            self, textvariable=self._var, width=width,
            font=self._entry_font, relief=tk.FLAT, bd=0,
            bg=bg, fg=fg, insertbackground=fg, readonlybackground=bg,
        )
        if readonly:
            self._entry.config(state="readonly", cursor="hand2")
        self._entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(4, 0), ipady=2)

        self._arrow = tk.Label(
            self, text="▾", bg=bg, fg="#94a3b8",
            font=font(9), cursor="hand2", padx=4,
        )
        self._arrow.pack(side=tk.RIGHT)
        self._arrow.bind("<Button-1>", lambda e: self._toggle())
        self._entry.bind("<Button-1>", lambda e: self._toggle())

    # ── public API ──

    def set_values(self, values: list[str]):
        self._values = list(values)

    def get(self):
        return self._var.get()

    def set(self, value):
        self._var.set(value)

    def __setitem__(self, key, value):
        if key == "values":
            self.set_values(value)

    def __getitem__(self, key):
        if key == "values":
            return self._values
        return super().__getitem__(key)

    def config(self, **kw):
        state = kw.pop("state", None)
        if state is not None:
            self._apply_state(state)
        if kw:
            super().config(**kw)

    configure = config

    def _apply_state(self, state):
        self._disabled = state in (tk.DISABLED, "disabled")
        if self._disabled:
            self._entry.config(state=tk.DISABLED, cursor="arrow")
            self._arrow.config(cursor="arrow", fg="#c0c0c0")
            if self._open:
                self._close()
            return
        entry_state = "readonly" if self._readonly else tk.NORMAL
        self._entry.config(state=entry_state, cursor="hand2")
        self._arrow.config(cursor="hand2", fg="#94a3b8")

    # ── toggle / show / close ──

    def _toggle(self):
        if self._disabled:
            return
        if self._open:
            self._close()
        else:
            self._show()

    def _show(self):
        if not self._values or self._open:
            return
        self._open = True
        root = self.winfo_toplevel()

        self._popup = tk.Toplevel(root)
        self._popup.overrideredirect(True)
        self._popup.attributes("-topmost", True)
        self._popup.withdraw()

        border = tk.Frame(self._popup, bg="#cbd5e1", padx=1, pady=1)
        border.pack(fill=tk.BOTH, expand=True)
        inner = tk.Frame(border, bg=self._bg)
        inner.pack(fill=tk.BOTH, expand=True)

        for val in self._values:
            lbl = tk.Label(
                inner, text=val, bg=self._bg, fg=self._fg,
                font=self._entry_font, anchor="w", padx=6, pady=1,
            )
            lbl.pack(fill=tk.X)
            lbl.bind("<Enter>", lambda e, l=lbl: l.config(bg=self._highlight, fg="white"))
            lbl.bind("<Leave>", lambda e, l=lbl: l.config(bg=self._bg, fg=self._fg))
            lbl.bind("<Button-1>", lambda e, v=val: self._select(v))

        self._popup.update_idletasks()
        self._position_popup()
        self._popup.deiconify()

        bid_cfg = root.bind("<Configure>", self._on_root_configure, add="+")
        bid_btn = root.bind("<Button-1>", self._on_outside_click, add="+")
        self._bind_ids = {"<Configure>": bid_cfg, "<Button-1>": bid_btn}

    def _position_popup(self):
        if not self._popup:
            return
        x = self.winfo_rootx()
        y = self.winfo_rooty() + self.winfo_height()
        w = self.winfo_width()
        h = self._popup.winfo_reqheight()
        self._popup.geometry(f"{w}x{h}+{x}+{y}")

    def _on_root_configure(self, event=None):
        if not (self._open and self._popup):
            return
        try:
            self._position_popup()
        except tk.TclError:
            self._close()

    def _on_outside_click(self, event=None):
        if not self._open or not self._popup:
            return
        w = event.widget
        if w is self._arrow or w is self._entry:
            return
        try:
            if str(w).startswith(str(self._popup)):
                return
        except Exception:
            pass
        self.after(50, self._close)

    def _select(self, value):
        self._var.set(value)
        self._close()

    def _close(self):
        if not self._open:
            return
        self._open = False
        self._unbind_all()
        self._destroy_popup()

    def _unbind_all(self):
        try:
            root = self.winfo_toplevel()
            for seq, bid in self._bind_ids.items():
                root.unbind(seq, bid)
            self._bind_ids.clear()
        except Exception:
            pass

    def _destroy_popup(self):
        if not self._popup:
            return
        try:
            self._popup.destroy()
        except Exception:
            pass
        self._popup = None


# ── 菜单 ─────────────────────────────────────────────────────────

def add_menu_command(menubar: tk.Menu, label: str, command):
    """跨平台添加菜单命令（macOS 用 cascade，Windows 直接 add_command）"""
    if IS_MAC:
        submenu = tk.Menu(menubar, tearoff=False)
        submenu.add_command(label=label, command=command)
        menubar.add_cascade(label="菜单", menu=submenu)
    else:
        menubar.add_command(label=label, command=command)
