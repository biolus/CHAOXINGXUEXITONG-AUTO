# -*- coding: utf-8 -*-
"""超星学习通刷课 —— 图形界面

Tkinter 原生窗口（Python 自带，零额外依赖）：
  · 输入账号/密码/课程序号，点按钮后台启动 chaoxing.py 子进程；
  · 子进程输出逐行读进日志区实时滚动，窗口不卡死（子线程 + 队列）；
  · 自动识别「📊 任务点: x/y」行，解析成真正的进度条；
  · 运行日志同时落盘到 运行日志/，关窗口也不丢；
  · [停止运行] 直接结束子进程；关窗口自动收尾。

协议层完全复用 chaoxing.py，本文件只做壳，不碰刷课逻辑。
"""
import os
import queue
import re
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox, scrolledtext, ttk

import llm_providers
import web_chat

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

# 输出解析
PROG_RE = re.compile(r"任务点:\s*(\d+)/(\d+)")
DONE_RE = re.compile(r"已完成\s*(\d+)\s*个任务点")
COURSE_RE = re.compile(r"当前课程：(.+?)\s*$")
CHAPTER_RE = re.compile(r"进入章节\s*(.+?)\s*$")

FONT = ("Microsoft YaHei UI", 10)


class App:
    def __init__(self, root):
        self.root = root
        self.proc = None
        self.q = queue.Queue()
        self.running = False
        self.log_fp = None
        self._login_dlg = None  # 等待登录弹窗（login_done 消息到达时关闭它）
        self._login_result = None

        root.title("超星学习通 自动刷课")
        root.geometry("900x600")
        root.minsize(720, 500)

        main = ttk.Frame(root, padding=12)
        main.pack(fill="both", expand=True)

        # ---------- 参数区 ----------
        row1 = ttk.Frame(main)
        row1.pack(fill="x")
        ttk.Label(row1, text="账号", font=FONT).pack(side="left")
        self.e_user = ttk.Entry(row1, width=20, font=FONT)
        self.e_user.pack(side="left", padx=(6, 18))

        ttk.Label(row1, text="密码", font=FONT).pack(side="left")
        self.e_pass = ttk.Entry(row1, width=20, font=FONT, show="*")
        self.e_pass.pack(side="left", padx=(6, 18))

        ttk.Label(row1, text="课程序号", font=FONT).pack(side="left")
        self.e_idx = ttk.Entry(row1, width=8, font=FONT)
        self.e_idx.pack(side="left", padx=6)

        # ---------- 按钮区 ----------
        row2 = ttk.Frame(main)
        row2.pack(fill="x", pady=(10, 6))
        self.btn_ls = ttk.Button(
            row2, text="查看课程列表", command=self.run_ls, width=16
        )
        self.btn_ls.pack(side="left")
        self.btn_run = ttk.Button(
            row2, text="开始刷课", command=self.run_main, width=16
        )
        self.btn_run.pack(side="left", padx=10)
        self.btn_stop = ttk.Button(
            row2, text="停止运行", command=self.stop, width=16, state="disabled"
        )
        self.btn_stop.pack(side="left")

        # ---------- 模型切换区 ----------
        rowm = ttk.Frame(main)
        rowm.pack(fill="x", pady=(4, 2))
        ttk.Label(rowm, text="答题模型", font=FONT).pack(side="left")
        self.cb_provider = ttk.Combobox(
            rowm, state="readonly", width=28, font=FONT,
            values=[p["label"] for p in llm_providers.PROVIDERS],
        )
        self.cb_provider.pack(side="left", padx=(6, 14))
        ttk.Label(rowm, text="模型", font=FONT).pack(side="left")
        self.model_var = tk.StringVar()
        self.cb_model = ttk.Combobox(rowm, width=30, font=FONT, textvariable=self.model_var)
        self.cb_model.pack(side="left", padx=6, fill="x", expand=True)
        self.btn_cfg = ttk.Button(
            rowm, text="登录/配置", command=self.open_provider_setup, width=12
        )
        self.btn_cfg.pack(side="left", padx=(8, 0))
        self.btn_test = ttk.Button(
            rowm, text="测试", command=self.test_provider, width=10
        )
        self.btn_test.pack(side="left", padx=(8, 0))
        self.lbl_model_hint = ttk.Label(rowm, text="", font=FONT, foreground="#777777")
        self.lbl_model_hint.pack(side="left", padx=(8, 0))
        self.cb_provider.bind("<<ComboboxSelected>>", self.on_provider_change)
        self.cb_model.bind("<<ComboboxSelected>>", self.on_model_change)
        self.cb_model.bind("<FocusOut>", self.on_model_change)
        self._load_model_cfg()

        # ---------- 看课倍速区 ----------
        SPEED_ITEMS = [
            ("auto", "auto（自动探测服务端允许的最快倍速）"),
            ("1", "1×（和真实看课一样，最稳）"),
            ("1.25", "1.25×"),
            ("1.5", "1.5×"),
            ("2", "2×"),
        ]
        rows = ttk.Frame(main)
        rows.pack(fill="x", pady=(2, 2))
        ttk.Label(rows, text="看课倍速", font=FONT).pack(side="left")
        self.cb_speed = ttk.Combobox(
            rows, state="readonly", width=34, font=FONT,
            values=[label for _, label in SPEED_ITEMS],
        )
        self.cb_speed.pack(side="left", padx=6)
        self.lbl_speed_hint = ttk.Label(
            rows, text="心跳被拒会自动降档，进度不会丢", font=FONT,
            foreground="#777777",
        )
        self.lbl_speed_hint.pack(side="left", padx=(8, 0))
        self._speed_items = SPEED_ITEMS
        self.cb_speed.bind("<<ComboboxSelected>>", self.on_speed_change)
        self._load_speed_cfg()

        # ---------- 进度区 ----------
        row3 = ttk.Frame(main)
        row3.pack(fill="x", pady=(8, 2))
        self.bar = ttk.Progressbar(row3, maximum=100, value=0)
        self.bar.pack(side="left", fill="x", expand=True)
        self.lbl_pct = ttk.Label(row3, text="0%", font=FONT, width=6)
        self.lbl_pct.pack(side="left", padx=(8, 0))

        self.lbl_status = ttk.Label(
            main, text="状态：待输入账号密码", font=FONT, foreground="#555555"
        )
        self.lbl_status.pack(fill="x", pady=(4, 8))

        # ---------- 日志区 ----------
        self.log = scrolledtext.ScrolledText(
            main, font=FONT, wrap="word", state="disabled", height=18
        )
        self.log.pack(fill="both", expand=True)
        self.log.tag_configure("err", foreground="#c0392b")
        self.log.tag_configure("ok", foreground="#1e8449")
        self.log.tag_configure("warn", foreground="#b8860b")

        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self._poll()

    # ---------- 动作 ----------
    def _creds(self):
        user = self.e_user.get().strip()
        pwd = self.e_pass.get()
        if not user or not pwd:
            messagebox.showwarning("缺少信息", "请先填写账号和密码")
            return None
        return user, pwd

    def run_ls(self):
        creds = self._creds()
        if not creds:
            return
        self._start(list(creds) + ["ls"])

    def run_main(self):
        creds = self._creds()
        if not creds:
            return
        idx = self.e_idx.get().strip()
        if not idx.isdigit():
            messagebox.showwarning(
                "课程序号有误", "课程序号必须是数字。\n先点「查看课程列表」，"
                "每行行首的序号就是要填的数字。"
            )
            return
        pid = self._setup_wizard()
        if pid is None:
            self._append("⚠️ 未完成答题模型选择，本次不开始刷课。\n", "warn")
            return
        self._start(list(creds) + [idx])

    def stop(self):
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.terminate()
            except OSError:
                pass
            self._append("⚠️ 已发送停止指令，正在结束当前任务...\n", "warn")

    # ---------- 模型切换 ----------
    def _current_pid(self):
        idx = self.cb_provider.current()
        return llm_providers.PROVIDERS[idx]["id"] if idx >= 0 else "skip"

    def _save_model_cfg(self):
        pid = self._current_pid()
        self.cfg["provider"] = pid
        if pid in ("api", "local"):
            model = self.cb_model.get().strip()
            if model:
                self.cfg.setdefault(pid, {})["model"] = model
        try:
            llm_providers.save_config(self.cfg)
        except OSError:
            pass

    def _load_model_cfg(self):
        self._loading_cfg = True
        self.cfg = llm_providers.load_config()
        pid = self.cfg.get("provider", "skip")
        ids = [p["id"] for p in llm_providers.PROVIDERS]
        # 旧配置里的废弃通道（builtin/dsh/wb 等）落到最后一项「暂不接入」
        self.cb_provider.current(ids.index(pid) if pid in ids else len(ids) - 1)
        self._sync_model_entry()
        self._loading_cfg = False

    def _sync_model_entry(self):
        pid = self._current_pid()
        sub = self.cfg.get(pid) or {}
        self.cb_model.configure(values=[])
        if pid.startswith("web_"):
            # 统一用 textvariable 赋值改文本：disabled 状态下 entry 的
            # insert/delete 会被 Tk 静默忽略（实测踩过），set() 不受限
            self.model_var.set("网页版，无需填模型名")
            self.cb_model.configure(state="disabled")
            self.lbl_model_hint["text"] = "需网页登录：点「登录/配置」"
            self.btn_cfg.configure(state="normal")
        elif pid in ("api", "local"):
            self.model_var.set(sub.get("model", ""))
            self.cb_model.configure(state="normal")
            self.lbl_model_hint["text"] = "OpenAI 兼容接口，点「登录/配置」填地址/密钥"
            self.btn_cfg.configure(state="normal")
        else:  # skip
            self.model_var.set("暂不接入，答题留空")
            self.cb_model.configure(state="disabled")
            self.lbl_model_hint["text"] = ""
            self.btn_cfg.configure(state="disabled")

    def open_provider_setup(self):
        """「登录/配置」按钮：网页通道开登录流程，api/local 开配置弹窗。"""
        pid = self._current_pid()
        if pid.startswith("web_"):
            self._web_login_flow(pid)
        elif pid == "api":
            self._endpoint_dialog(
                "api", "配置 API Key",
                [("base_url", "接口地址"), ("key", "API Key"), ("model", "模型名")],
            )
        elif pid == "local":
            self._endpoint_dialog(
                "local", "配置本地模型",
                [("base_url", "接口地址"), ("model", "模型名"), ("key", "密钥(可空)")],
            )

    def _web_login_flow(self, pid):
        self._append(
            "\n🌐 正在打开 %s 的浏览器窗口，请在浏览器里完成登录...\n"
            % web_chat.SITE[pid]["label"],
            "warn",
        )

        def work():
            def log(s):
                self.q.put(("line", str(s)))

            try:
                ok = llm_providers.web_login(pid, log=log)
            except Exception as e:
                self.q.put(("line", "❌ %s" % e))
                ok = False
            if ok:
                self.q.put(("save_provider", pid))

        threading.Thread(target=work, daemon=True).start()

    def on_provider_change(self, _event=None):
        if getattr(self, "_loading_cfg", False):
            return
        self._sync_model_entry()
        self._save_model_cfg()

    def on_model_change(self, _event=None):
        if getattr(self, "_loading_cfg", False):
            return
        self._save_model_cfg()

    # ---------- 开始刷课前的弹窗向导 ----------
    def _center(self, dlg):
        dlg.update_idletasks()
        w, h = dlg.winfo_reqwidth(), dlg.winfo_reqheight()
        x = self.root.winfo_x() + (self.root.winfo_width() - w) // 2
        y = self.root.winfo_y() + (self.root.winfo_height() - h) // 3
        dlg.geometry("+%d+%d" % (max(x, 0), max(y, 0)))

    def _choice_dialog(self, title, msg, buttons):
        """模态选择弹窗：点按钮返回对应值，点右上角 × / 关闭返回 None。"""
        dlg = tk.Toplevel(self.root)
        dlg.title(title)
        dlg.resizable(False, False)
        dlg.transient(self.root)
        result = {"v": None}
        body = ttk.Frame(dlg, padding=18)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text=msg, font=FONT, wraplength=430, justify="left").pack(
            anchor="w"
        )
        row = ttk.Frame(body)
        row.pack(fill="x", pady=(14, 0))
        for val, text in buttons:
            def cb(v=val):
                result["v"] = v
                dlg.destroy()

            ttk.Button(row, text=text, command=cb).pack(side="left", padx=(0, 8))
        dlg.protocol("WM_DELETE_WINDOW", dlg.destroy)
        dlg.grab_set()
        self._center(dlg)
        self.root.wait_window(dlg)
        return result["v"]

    def _setup_wizard(self):
        """开始刷课前询问答题方式。返回通道 id；返回 None = 用户取消。"""
        choice = self._choice_dialog(
            "接入网页端答题模型？",
            "是否接入网页端免费对话模型进行答题？\n\n"
            "（模型水平可能影响答题正确率；不接入且不配置其它方式时，题目将留空提交）",
            [("yes", "是"), ("no", "否，暂时不需要")],
        )
        if choice == "yes":
            return self._wizard_web()
        if choice == "no":
            return self._wizard_offline()
        return None

    def _wizard_web(self):
        """第二步：选网页端模型 → 打开浏览器登录 → 登录成功自动继续。"""
        dlg = tk.Toplevel(self.root)
        dlg.title("选择网页端模型")
        dlg.resizable(False, False)
        dlg.transient(self.root)
        body = ttk.Frame(dlg, padding=18)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="选择要接入的网页端模型：", font=FONT).pack(anchor="w")
        var = tk.StringVar(value=llm_providers.WEB_ORDER[0])
        for pid in llm_providers.WEB_ORDER:
            ttk.Radiobutton(
                body, text=web_chat.SITE[pid]["label"], value=pid, variable=var
            ).pack(anchor="w", pady=2)
        ttk.Label(
            body,
            text="点「打开浏览器登录」后，在弹出的浏览器窗口完成登录，\n"
                 "登录成功会自动继续刷课；登录态会保存，之后无需重复登录。",
            font=FONT, foreground="#777777", justify="left",
        ).pack(anchor="w", pady=(10, 0))
        result = {"pid": None}
        row = ttk.Frame(body)
        row.pack(fill="x", pady=(14, 0))

        def start_login():
            pid = var.get()
            dlg.destroy()
            if self._web_login_wait(pid):
                result["pid"] = pid

        ttk.Button(row, text="打开浏览器登录", command=start_login).pack(
            side="left", padx=(0, 8)
        )
        ttk.Button(row, text="取消", command=dlg.destroy).pack(side="left")
        dlg.protocol("WM_DELETE_WINDOW", dlg.destroy)
        dlg.grab_set()
        self._center(dlg)
        self.root.wait_window(dlg)
        pid = result["pid"]
        if pid:
            self.cfg["provider"] = pid
            try:
                llm_providers.save_config(self.cfg)
            except OSError:
                pass
            self._load_model_cfg()
        return pid

    def _web_login_wait(self, pid):
        """登录等待弹窗：后台线程跑登录，完成/失败/取消都会关窗返回。"""
        self._login_result = None
        dlg = tk.Toplevel(self.root)
        dlg.title("等待登录")
        dlg.resizable(False, False)
        dlg.transient(self.root)
        body = ttk.Frame(dlg, padding=18)
        body.pack(fill="both", expand=True)
        ttk.Label(
            body,
            text="正在打开 %s 的浏览器窗口…\n请在浏览器里完成登录，登录成功后会自动继续。\n"
                 "（登录进度见主窗口日志区）" % web_chat.SITE[pid]["label"],
            font=FONT, justify="left",
        ).pack(anchor="w")

        def work():
            def log(s):
                self.q.put(("line", str(s)))

            try:
                ok = llm_providers.web_login(pid, log=log)
            except Exception as e:
                self.q.put(("line", "❌ %s" % e))
                ok = False
            self.q.put(("login_done", ok))

        threading.Thread(target=work, daemon=True).start()
        self._login_dlg = dlg

        def cancel():
            self._login_result = None
            dlg.destroy()

        row = ttk.Frame(body)
        row.pack(fill="x", pady=(14, 0))
        ttk.Button(row, text="取消登录", command=cancel).pack(side="right")
        dlg.grab_set()
        self._center(dlg)
        self.root.wait_window(dlg)
        self._login_dlg = None
        ok = self._login_result
        if ok is None:
            self._append("⚠️ 已取消登录，本次不开始刷课。\n", "warn")
            return False
        if not ok:
            messagebox.showerror(
                "登录未完成",
                "网页模型登录未成功，本次不开始刷课。\n"
                "可稍后在「登录/配置」里重试。",
            )
        return bool(ok)

    def _wizard_offline(self):
        """「否」分支：配置 API Key / 本地模型 / 暂时跳过。"""
        choice = self._choice_dialog(
            "离线答题方式",
            "不接入网页端模型时，选择一种答题方式：",
            [("api", "配置 API Key"), ("local", "本地模型"), ("skip", "暂时跳过")],
        )
        if choice == "api":
            return self._endpoint_dialog(
                "api", "配置 API Key",
                [("base_url", "接口地址"), ("key", "API Key"), ("model", "模型名")],
            )
        if choice == "local":
            return self._endpoint_dialog(
                "local", "配置本地模型",
                [("base_url", "接口地址"), ("model", "模型名"), ("key", "密钥(可空)")],
            )
        if choice == "skip":
            self.cfg["provider"] = "skip"
            try:
                llm_providers.save_config(self.cfg)
            except OSError:
                pass
            self._load_model_cfg()
            self._append(
                "ℹ️ 已选择暂不接入答题模型：测验/考试/作业的题目将留空提交。\n", "warn"
            )
            return "skip"
        return None

    def _endpoint_dialog(self, pid, title, fields):
        """api/local 配置弹窗：确定后保存并返回 pid，取消返回 None。"""
        cfg = self.cfg.setdefault(pid, {})
        dlg = tk.Toplevel(self.root)
        dlg.title(title)
        dlg.resizable(False, False)
        dlg.transient(self.root)
        body = ttk.Frame(dlg, padding=18)
        body.pack(fill="both", expand=True)
        ents = {}
        for key, name in fields:
            r = ttk.Frame(body)
            r.pack(fill="x", pady=4)
            ttk.Label(r, text=name, font=FONT, width=12).pack(side="left")
            e = ttk.Entry(r, width=42, font=FONT)
            if key == "key":
                e.configure(show="*")
            e.pack(side="left", padx=(6, 0))
            e.insert(0, str(cfg.get(key, "")))
            ents[key] = e

        def ok():
            for key, e in ents.items():
                cfg[key] = e.get().strip()
            self.cfg["provider"] = pid
            try:
                llm_providers.save_config(self.cfg)
            except OSError:
                pass
            dlg.result_ok = True
            dlg.destroy()

        dlg.result_ok = False
        row = ttk.Frame(body)
        row.pack(fill="x", pady=(14, 0))
        ttk.Button(row, text="确定", command=ok).pack(side="left", padx=(0, 8))
        ttk.Button(row, text="取消", command=dlg.destroy).pack(side="left")
        dlg.grab_set()
        self._center(dlg)
        self.root.wait_window(dlg)
        if getattr(dlg, "result_ok", False):
            self._load_model_cfg()
            self._append("✅ 答题通道已设为：%s\n" % llm_providers.provider_label(pid), "ok")
            return pid
        return None

    # ---------- 看课倍速 ----------
    def _load_speed_cfg(self):
        self._loading_cfg = True
        speed = str(self.cfg.get("video_speed", "auto"))
        ids = [sid for sid, _ in self._speed_items]
        self.cb_speed.current(ids.index(speed) if speed in ids else 0)
        self._loading_cfg = False

    def on_speed_change(self, _event=None):
        if getattr(self, "_loading_cfg", False):
            return
        speed = self._speed_items[self.cb_speed.current()][0]
        self.cfg["video_speed"] = speed
        try:
            llm_providers.save_config(self.cfg)
        except OSError:
            pass
        if speed == "auto":
            self._append(
                "ℹ️ 倍速已选 auto：从 2× 起逐档试探，哪档服务端接受用哪档；"
                "被拒的档自动降级，进度不会丢。\n", "warn"
            )
        else:
            self._append("ℹ️ 倍速已选 %s×，下一个视频开始生效。\n" % speed, "warn")

    def test_provider(self):
        pid = self._current_pid()
        self._append(
            "\n🧪 正在测试通道「%s」（发一道 1+1 验证连通性）...\n"
            % llm_providers.provider_label(pid),
            "warn",
        )
        self.btn_test["state"] = "disabled"

        def work():
            ok, msg = llm_providers.selftest(pid)
            self.q.put(("line", ("✅ 通道测试通过: " if ok else "❌ 通道测试失败: ") + msg))
            self.q.put(("test_done", None))

        threading.Thread(target=work, daemon=True).start()

    def _start(self, args):
        if self.running:
            return
        self._append("\n" + "=" * 46 + "\n")
        self._append(
            "===== 开始 %s | python chaoxing.py %s\n"
            % (time.strftime("%Y-%m-%d %H:%M:%S"), " ".join("***" for _ in args)),
            "warn",
        )
        # 每次运行单独一份日志，和控制台版的 tee_log 保持同一目录
        log_dir = os.path.join(BASE_DIR, "运行日志")
        try:
            os.makedirs(log_dir, exist_ok=True)
            path = os.path.join(
                log_dir, "gui_%s.log" % time.strftime("%Y%m%d_%H%M%S")
            )
            self.log_fp = open(path, "wb")
        except OSError:
            self.log_fp = None
        self.bar["value"] = 0
        self.lbl_pct["text"] = "0%"
        self.lbl_status["text"] = "状态：启动中..."
        self.running = True
        self.btn_ls["state"] = "disabled"
        self.btn_run["state"] = "disabled"
        self.btn_stop["state"] = "normal"
        threading.Thread(target=self._worker, args=(args,), daemon=True).start()

    def _worker(self, args):
        code = None
        try:
            env = os.environ.copy()
            env["PYTHONIOENCODING"] = "utf-8"
            self.proc = subprocess.Popen(
                [sys.executable, "chaoxing.py"] + args,
                cwd=BASE_DIR,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                env=env,
                creationflags=CREATE_NO_WINDOW,
            )
            for raw in iter(self.proc.stdout.readline, b""):
                line = raw.decode("utf-8", "replace").rstrip("\r\n")
                self.q.put(("line", line))
            code = self.proc.wait()
            self.q.put(("done", code))
        except Exception as e:  # 子进程起不来等意外
            self.q.put(("error", "%s: %s" % (type(e).__name__, e)))

    # ---------- 输出消费 ----------
    def _poll(self):
        try:
            while True:
                kind, data = self.q.get_nowait()
                if kind == "line":
                    self._on_line(data)
                elif kind == "login_done":
                    self._login_result = bool(data)
                    if self._login_dlg is not None:
                        try:
                            self._login_dlg.destroy()
                        except tk.TclError:
                            pass
                        self._login_dlg = None
                elif kind == "save_provider":
                    self.cfg["provider"] = data
                    try:
                        llm_providers.save_config(self.cfg)
                    except OSError:
                        pass
                    self._load_model_cfg()
                elif kind == "test_done":
                    self.btn_test["state"] = "normal"
                elif kind == "done":
                    self._finish("运行结束（退出码 %s）" % data)
                elif kind == "error":
                    self._finish("启动失败：%s" % data, err=True)
        except queue.Empty:
            pass
        self.root.after(80, self._poll)

    def _on_line(self, line):
        self._append(line + "\n", tag=self._pick_tag(line))
        self._parse(line)
        if self.log_fp:
            try:
                self.log_fp.write((line + "\n").encode("utf-8"))
                self.log_fp.flush()
            except OSError:
                pass

    @staticmethod
    def _pick_tag(line):
        if "❌" in line or "登录失败" in line or "Traceback" in line:
            return "err"
        if "✅" in line:
            return "ok"
        if "⚠️" in line:
            return "warn"
        return None

    def _parse(self, line):
        m = PROG_RE.search(line)
        if m:
            done, total = int(m.group(1)), int(m.group(2))
            self.bar.configure(maximum=max(total, 1), value=min(done, total))
            self.lbl_pct["text"] = "%d%%" % (done * 100 // total if total else 0)
            return
        m = DONE_RE.search(line)
        if m:
            n = int(m.group(1))
            self.bar.configure(mode="determinate", maximum=100, value=0)
            self.lbl_pct["text"] = "%d 个" % n
            return
        m = COURSE_RE.search(line)
        if m:
            self.lbl_status["text"] = "当前课程：%s" % m.group(1)
            return
        m = CHAPTER_RE.search(line)
        if m:
            self.lbl_status["text"] = "当前章节：%s" % m.group(1)

    def _append(self, text, tag=None):
        self.log.configure(state="normal")
        self.log.insert("end", text, tag or ())
        self.log.see("end")
        self.log.configure(state="disabled")

    def _finish(self, msg, err=False):
        self.running = False
        if self.log_fp:
            try:
                tail = ("\n===== %s | %s =====\n" % (msg, time.strftime("%H:%M:%S"))).encode("utf-8")
                self.log_fp.write(tail)
                self.log_fp.close()
            except OSError:
                pass
            self.log_fp = None
        self._append("\n💡 %s\n" % msg, "err" if err else "ok")
        self.lbl_status["text"] = "状态：" + msg
        self.btn_ls["state"] = "normal"
        self.btn_run["state"] = "normal"
        self.btn_stop["state"] = "disabled"

    def on_close(self):
        if self.proc and self.proc.poll() is None:
            if not messagebox.askyesno(
                "仍在运行", "任务还在后台跑，确定要退出吗？（退出会中断刷课）"
            ):
                return
            try:
                self.proc.terminate()
            except OSError:
                pass
        self.root.destroy()


def main():
    try:
        from ctypes import windll

        windll.shcore.SetProcessDpiAwareness(1)  # 高分屏不模糊
    except Exception:
        pass
    root = tk.Tk()
    try:
        style = ttk.Style(root)
        if "vista" in style.theme_names():
            style.theme_use("vista")
    except Exception:
        pass
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
