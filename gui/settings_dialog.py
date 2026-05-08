"""
设置对话框（即时生效，无需确定/取消）。

用法:
    open_settings(root, config, save_fn, palette,
                  tabs=("path", "recorder"))
"""
import os
import tkinter as tk
from tkinter import ttk, filedialog

try:
    from PIL import Image, ImageDraw, ImageTk
    _HAS_PIL = True
except ImportError:
    _HAS_PIL = False

from gui.platform_compat import IS_MAC, font, mono, FlatButton


_active_dlg: tk.Toplevel | None = None


def open_settings(root: tk.Tk, config: dict, save_fn, palette: dict,
                  tabs: tuple[str, ...] = ("path", "recorder"),
                  on_close=None):
    global _active_dlg
    if _active_dlg is not None and _active_dlg.winfo_exists():
        _active_dlg.focus_force()
        return

    c = palette
    dlg = _create_dialog(root, c, on_close)

    _save_timer = {"id": None}

    def _commit(key: str, var: tk.Variable, *_args):
        config[key] = var.get()
        if _save_timer["id"] is not None:
            dlg.after_cancel(_save_timer["id"])
        _save_timer["id"] = dlg.after(100, lambda: _do_save(key))

    def _do_save(key):
        _save_timer["id"] = None
        save_fn()
        if key == "storage_path":
            _ensure_subdirs(config)

    tab_defs, build_fns = _collect_tabs(tabs, config, c, _commit)
    _build_tab_ui(dlg, c, tab_defs, build_fns)


def _create_dialog(root, c, on_close) -> tk.Toplevel:
    global _active_dlg
    dlg = tk.Toplevel(root)
    _active_dlg = dlg
    dlg.withdraw()
    dlg.title("设置")

    def _on_close_handler():
        global _active_dlg
        _active_dlg = None
        if on_close:
            on_close()
        dlg.destroy()

    dlg.protocol("WM_DELETE_WINDOW", _on_close_handler)
    sx = root.winfo_screenwidth()
    sy = root.winfo_screenheight()
    dlg.resizable(True, True)
    dlg.minsize(min(360, sx - 40), min(300, sy - 40))
    dlg.configure(bg=c['bg'])
    dlg.attributes('-topmost', True)
    dlg.bind("<Button-1>", lambda e: dlg.focus_set()
             if not isinstance(e.widget, tk.Entry) else None)
    return dlg


def _collect_tabs(tabs, config, c, commit):
    tab_defs = []
    build_fns = []
    if "path" in tabs:
        tab_defs.append("路径设置")
        build_fns.append(lambda p: _build_path_content(p, config, c, commit))
    if "recorder" in tabs:
        tab_defs.append("录制回放")
        build_fns.append(lambda p: _build_recorder_content(p, config, c, commit))
    return tab_defs, build_fns


def _build_tab_ui(dlg, c, tab_defs, build_fns):
    tab_bar = tk.Frame(dlg, bg=c['bg'])
    tab_bar.pack(fill=tk.X, padx=10, pady=(8, 0))

    btn_frame = tk.Frame(tab_bar, bg=c['bg'])
    btn_frame.pack(fill=tk.X)

    tab_btns = []
    for name in tab_defs:
        btn = tk.Label(
            btn_frame, text=f"  {name}  ",
            bg=c['bg'], fg=c['text_sec'],
            font=font(10, bold=True), pady=6, cursor="hand2",
        )
        btn.pack(side=tk.LEFT, padx=(0, 2))
        tab_btns.append(btn)

    indicator_track = tk.Frame(tab_bar, bg=c['bg'], height=3)
    indicator_track.pack(fill=tk.X)
    indicator_track.pack_propagate(False)
    tab_indicator = tk.Frame(indicator_track, bg=c['blue'], height=3)

    tk.Frame(tab_bar, bg=c['border'], height=1).pack(fill=tk.X)

    container = tk.Frame(dlg, bg=c['bg'])
    container.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 6))

    content_frames = [
        _make_scrollable_tab(container, fn, c) for fn in build_fns
    ]

    _auto_size_dialog(dlg, content_frames, tab_bar)

    active_idx = [0]

    def _select(idx):
        if idx == active_idx[0]:
            return
        active_idx[0] = idx
        _update_styles()
        _update_indicator()
        _show_content()

    def _update_styles():
        for i, b in enumerate(tab_btns):
            is_active = (i == active_idx[0])
            b.config(
                fg=c['blue'] if is_active else c['text_sec'],
                bg=c['card'] if is_active else c['bg'],
            )

    def _on_hover(idx, entering):
        if idx == active_idx[0]:
            return
        if entering:
            tab_btns[idx].config(bg="#eef2ff", fg=c['text'])
        else:
            tab_btns[idx].config(bg=c['bg'], fg=c['text_sec'])

    def _update_indicator():
        btn = tab_btns[active_idx[0]]
        dlg.update_idletasks()
        tab_indicator.place(
            x=btn.winfo_x(), y=0,
            width=btn.winfo_width(), height=3,
        )

    def _show_content():
        for f in content_frames:
            f.pack_forget()
        content_frames[active_idx[0]].pack(fill=tk.BOTH, expand=True)

    for i, btn in enumerate(tab_btns):
        btn.bind("<Button-1>", lambda e, idx=i: _select(idx))
        btn.bind("<Enter>", lambda e, idx=i: _on_hover(idx, True))
        btn.bind("<Leave>", lambda e, idx=i: _on_hover(idx, False))

    _update_styles()
    _show_content()
    dlg.after(30, lambda: _update_indicator())


def _make_scrollable_tab(parent, build_fn, c):
    wrapper = tk.Frame(parent, bg=c['bg'])
    canvas = tk.Canvas(wrapper, bg=c['bg'], highlightthickness=0, bd=0)
    sb = ttk.Scrollbar(wrapper, orient=tk.VERTICAL, command=canvas.yview)
    inner = tk.Frame(canvas, bg=c['bg'], padx=10, pady=10)
    cw = canvas.create_window((0, 0), window=inner, anchor="nw")
    wrapper._inner = inner

    sb_visible = [False]

    def _on_scroll(first, last):
        sb.set(first, last)
        need = not (float(first) <= 0.0 and float(last) >= 1.0)
        if need and not sb_visible[0]:
            sb.pack(side=tk.RIGHT, fill=tk.Y)
            sb_visible[0] = True
        elif not need and sb_visible[0]:
            sb.pack_forget()
            sb_visible[0] = False

    canvas.configure(yscrollcommand=_on_scroll)
    inner.bind("<Configure>",
               lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
    canvas.bind("<Configure>",
                lambda e: canvas.itemconfig(cw, width=e.width))
    canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

    def _mw(e):
        delta = -e.delta if IS_MAC else int(-e.delta / 120)
        canvas.yview_scroll(delta, "units")

    canvas.bind("<Enter>", lambda e: canvas.bind_all("<MouseWheel>", _mw))
    canvas.bind("<Leave>", lambda e: canvas.unbind_all("<MouseWheel>"))
    build_fn(inner)
    return wrapper


def _auto_size_dialog(dlg, content_frames, tab_bar):
    dlg.update_idletasks()
    tab_bar_h = tab_bar.winfo_reqheight()
    max_inner_h = max(f._inner.winfo_reqheight() for f in content_frames)
    max_inner_w = max(f._inner.winfo_reqwidth() for f in content_frames)

    root = dlg.master
    sx = dlg.winfo_screenwidth()
    sy = dlg.winfo_screenheight()
    dlg_w = min(max(max_inner_w + 50, 480), sx - 40)
    dlg_h = min(max_inner_h + tab_bar_h + 30, sy - 40)

    root.update_idletasks()
    px = root.winfo_rootx() + (root.winfo_width() - dlg_w) // 2
    py = root.winfo_rooty() + (root.winfo_height() - dlg_h) // 2
    dlg.geometry(f"{dlg_w}x{dlg_h}+{max(px, 0)}+{max(py, 0)}")
    dlg.deiconify()


def _ensure_subdirs(config):
    storage = config.get("storage_path", "")
    if not storage:
        return
    for sub in ("recordingScripts", "videos", "screenshots"):
        os.makedirs(os.path.join(storage, sub), exist_ok=True)


# ══════════════════════════════════════════════════════════════════
#  路径设置 Tab
# ══════════════════════════════════════════════════════════════════

def _build_path_content(frame: tk.Frame, config: dict, c: dict, commit):
    tk.Label(
        frame, text="文件存储路径", bg=c['bg'], fg=c['text'],
        font=font(10, bold=True),
    ).pack(anchor=tk.W, pady=(0, 6))

    path_frame = tk.Frame(frame, bg=c['bg'])
    path_frame.pack(fill=tk.X)

    path_var = tk.StringVar(value=config.get("storage_path", ""))
    path_entry = tk.Entry(
        path_frame, textvariable=path_var,
        font=mono(10), relief=tk.FLAT, bd=0, bg="#f1f5f9",
        highlightthickness=1, highlightbackground=c['border'],
        highlightcolor=c['blue'],
    )
    path_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=3)

    def _browse():
        d = filedialog.askdirectory(
            parent=frame.winfo_toplevel(),
            initialdir=path_var.get() or os.path.dirname(__file__),
        )
        if d:
            path_var.set(d)

    path_var.trace_add("write", lambda *_a: commit("storage_path", path_var))

    FlatButton(
        path_frame, text="浏览", command=_browse,
        bg=c['gray_btn'], fg="white", hover=c['gray_h'], small=True,
    ).pack(side=tk.LEFT, padx=(6, 0))

    desc = "将在此目录下创建子文件夹:\n录制脚本 recordingScripts\n录制视频 videos\n录制截图 screenshots"
    tk.Label(
        frame, text=desc, bg=c['bg'], fg=c['text_sec'],
        justify=tk.LEFT, font=font(9),
    ).pack(anchor=tk.W, pady=(8, 0))


# ══════════════════════════════════════════════════════════════════
#  录制回放设置 Tab
# ══════════════════════════════════════════════════════════════════

def _build_recorder_content(frame: tk.Frame, config: dict, c: dict, commit):
    tk.Label(
        frame, text="录制参数", bg=c['bg'], fg=c['text'],
        font=font(10, bold=True),
    ).pack(anchor=tk.W, pady=(0, 6))

    _entry_kw = dict(
        width=6, font=mono(10), relief=tk.FLAT, bd=0, bg="#f1f5f9",
        highlightthickness=1, highlightbackground=c['border'],
        highlightcolor=c['blue'],
    )

    defs = [
        ("滑动距离阈值", "recorder_swipe_threshold_px", "10", "px",
         "位移大于该阈值视作滑动"),
        ("长按时间阈值", "recorder_long_press_threshold_s", "0.5", "s",
         "按压时长大于该阈值视作长按"),
    ]

    record_frame = tk.Frame(frame, bg=c['bg'])
    record_frame.pack(fill=tk.X)

    for label_text, cfg_key, default, unit, hint in defs:
        _build_param_row(record_frame, label_text, cfg_key, default,
                         unit, hint, config, c, _entry_kw, commit)

    _build_hint_label(
        frame, c, "阈值仅在每次开始录制时下发到客户端，调整后下次录制生效")

    overwrite_var = tk.BooleanVar(
        value=config.get("recorder_overwrite_script", False))
    _make_toggle(frame, "保存时覆盖同名脚本（关闭则新建_序号文件）",
                 overwrite_var, c['bg'], c)
    _bind_bool(overwrite_var, "recorder_overwrite_script", commit)

    # ── 回放选项 ──
    tk.Label(
        frame, text="回放选项", bg=c['bg'], fg=c['text'],
        font=font(10, bold=True),
    ).pack(anchor=tk.W, pady=(12, 6))

    video_var = tk.BooleanVar(value=config.get("record_video", False))
    _make_toggle(frame, "录制视频（回放时同步录制屏幕视频）",
                 video_var, c['bg'], c)
    _bind_bool(video_var, "record_video", commit)

    screenshot_var = tk.BooleanVar(value=config.get("record_screenshot", False))
    _make_toggle(frame, "录制截图（回放时每步操作前截图）",
                 screenshot_var, c['bg'], c)
    _bind_bool(screenshot_var, "record_screenshot", commit)


def _build_param_row(parent, label_text, cfg_key, default,
                     unit, hint, config, c, entry_kw, commit):
    row = tk.Frame(parent, bg=c['bg'])
    row.pack(fill=tk.X, pady=(0, 4))

    tk.Label(
        row, text=label_text, bg=c['bg'], fg=c['text'],
        font=font(9), anchor=tk.W,
    ).pack(side=tk.LEFT)

    var = tk.StringVar(value=str(config.get(cfg_key, default)))
    tk.Entry(row, textvariable=var, **entry_kw).pack(side=tk.LEFT, ipady=3)
    tk.Label(
        row, text=unit, bg=c['bg'], fg=c['text_sec'], font=font(9),
    ).pack(side=tk.LEFT, padx=(4, 0))
    var.trace_add("write", lambda *_a, k=cfg_key, v=var: commit(k, v))

    hint_lbl = tk.Label(
        row, text=hint, bg=c['bg'], fg=c['text_sec'],
        font=font(8), anchor=tk.W,
    )
    hint_lbl.pack(side=tk.LEFT, padx=(6, 0))
    hint_lbl.bind(
        "<Configure>",
        lambda e, l=hint_lbl: l.config(wraplength=max(e.width - 4, 1)),
    )


def _build_hint_label(frame, c, text):
    lbl = tk.Label(
        frame, text=text, bg=c['bg'], fg=c['text_sec'],
        font=font(9), anchor=tk.W, justify=tk.LEFT,
    )
    lbl.pack(fill=tk.X, pady=(0, 6))
    lbl.bind("<Configure>", lambda e: lbl.config(wraplength=max(e.width - 4, 1)))


# ══════════════════════════════════════════════════════════════════
#  Toggle 开关组件
# ══════════════════════════════════════════════════════════════════

def _bind_bool(var: tk.BooleanVar, key: str, commit):
    var.trace_add("write", lambda *a: commit(key, var))


def _render_toggle_frame(w, h, t, bg_hex, off_hex, on_hex):
    S = 3
    W, H = w * S, h * S
    R = H // 2
    KR, PAD = 8 * S, 3 * S

    def _hex2rgb(s):
        s = s.lstrip('#')
        return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4))

    bg_rgb = _hex2rgb(bg_hex)
    off_rgb, on_rgb = _hex2rgb(off_hex), _hex2rgb(on_hex)
    track_rgb = tuple(int(a + (b - a) * t) for a, b in zip(off_rgb, on_rgb))

    img = Image.new('RGB', (W, H), bg_rgb)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, W - 1, H - 1), radius=R, fill=track_rgb)
    off_kx, on_kx = PAD + KR, W - PAD - KR
    kx = int(off_kx + (on_kx - off_kx) * t)
    d.ellipse((kx - KR, R - KR, kx + KR, R + KR), fill=(255, 255, 255))
    img = img.resize((w, h), Image.LANCZOS)
    return ImageTk.PhotoImage(img)


def _make_toggle(parent, text: str, variable: tk.BooleanVar, bg: str, c: dict):
    W, H = 38, 22
    N = 8

    frame = tk.Frame(parent, bg=bg)
    frame.pack(fill=tk.X, pady=(0, 4))
    frame._anim_id = None

    if _HAS_PIL:
        _build_pil_toggle(frame, W, H, N, variable, bg, c)
    else:
        _build_canvas_toggle(frame, W, H, variable, bg, c)

    lbl = tk.Label(
        frame, text=text, bg=bg, fg=c['text'],
        font=font(9), cursor="hand2", anchor=tk.W, justify=tk.LEFT,
    )
    lbl.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(8, 0))
    lbl.bind("<Configure>", lambda e, l=lbl: l.config(wraplength=max(e.width - 4, 1)))

    wgt = frame._wgt

    def _click(_e=None):
        new_val = not variable.get()
        variable.set(new_val)
        _animate_toggle(frame, wgt, N, W, H, new_val, bg, c)

    wgt.bind("<Button-1>", _click)
    lbl.bind("<Button-1>", _click)
    return frame


def _build_pil_toggle(frame, W, H, N, variable, bg, c):
    def _ease(t):
        return t * t * (3.0 - 2.0 * t)

    frames = [
        _render_toggle_frame(W, H, _ease(i / (N - 1)), bg, c['dis_bg'], c['green'])
        for i in range(N)
    ]
    frame._frames = frames

    wgt = tk.Label(frame, bg=bg, bd=0, cursor="hand2")
    idx = (N - 1) if variable.get() else 0
    wgt.config(image=frames[idx])
    wgt.pack(side=tk.LEFT)
    frame._wgt = wgt


def _build_canvas_toggle(frame, W, H, variable, bg, c):
    R = H // 2
    KR, PAD = 8, 3
    off_x, on_x = PAD + KR, W - PAD - KR

    wgt = tk.Canvas(
        frame, width=W, height=H, bg=bg,
        highlightthickness=0, cursor="hand2",
    )
    init_clr = c['green'] if variable.get() else c['dis_bg']
    kx = on_x if variable.get() else off_x
    wgt.create_oval(0, 0, H, H, fill=init_clr, outline=init_clr, tags="track")
    wgt.create_oval(W - H, 0, W, H, fill=init_clr, outline=init_clr, tags="track")
    wgt.create_rectangle(R, 0, W - R, H, fill=init_clr, outline=init_clr, tags="track")
    wgt.create_oval(kx - KR, R - KR, kx + KR, R + KR,
                    fill="white", outline="white", tags="knob")
    wgt.pack(side=tk.LEFT)
    frame._wgt = wgt


def _animate_toggle(frame, wgt, N, W, H, to_on, bg, c):
    if frame._anim_id:
        frame.after_cancel(frame._anim_id)
        frame._anim_id = None

    target = N - 1 if to_on else 0
    cur = [0 if to_on else N - 1]
    step = 1 if to_on else -1

    has_pil = hasattr(frame, '_frames')

    def _tick():
        if has_pil:
            wgt.config(image=frame._frames[cur[0]])
        else:
            _draw_canvas_frame(wgt, cur[0], N, W, H, c)
        if cur[0] == target:
            frame._anim_id = None
            return
        cur[0] += step
        frame._anim_id = frame.after(18, _tick)

    _tick()


def _draw_canvas_frame(wgt, idx, N, W, H, c):
    R = H // 2
    KR, PAD = 8, 3
    off_x, on_x = PAD + KR, W - PAD - KR

    def _hex2rgb(s):
        s = s.lstrip('#')
        return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4))

    et = idx / (N - 1)
    et = et * et * (3.0 - 2.0 * et)
    off_rgb, on_rgb = _hex2rgb(c['dis_bg']), _hex2rgb(c['green'])
    rgb = tuple(int(a + (b - a) * et) for a, b in zip(off_rgb, on_rgb))
    clr = f"#{rgb[0]:02x}{rgb[1]:02x}{rgb[2]:02x}"
    wgt.itemconfig("track", fill=clr, outline=clr)
    x = off_x + (on_x - off_x) * et
    wgt.coords("knob", x - KR, R - KR, x + KR, R + KR)
