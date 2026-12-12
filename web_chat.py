# -*- coding: utf-8 -*-
"""网页版免费对话模型通道：DeepSeek / 豆包 / 通义千问 / Kimi / Gemini。

原理：DrissionPage 驱动本机 Chrome/Edge（CDP 协议接管，无需 webdriver），把题面
prompt 输进网页聊天框，等模型回复文本停止变化后取最后一条回复。登录态存在
.web_profile/<通道id> 独立配置目录里，登录一次长期有效（换号就删对应目录）。

依赖：pip install DrissionPage；本机需装 Chrome 或 Edge（DrissionPage 自动探测）。

答题流程（ask）与登录流程（login）可以在不同进程里跑（GUI 里登录、chaoxing.py
子进程里答题）：双方都用同一个 CDP 端口 + 同一个配置目录，浏览器没关就接管，
关了就带着旧登录态重新拉起。

各站点选择器按页面结构维护：input / reply 各给一个候选列表按序尝试，站点改版
后往对应列表里补一个新选择器即可。发送统一「优先点发送按钮、没有就按 Enter」，
响应统一「最后一条回复连续 3 次轮询（约 4.5 秒）不变视为生成完毕」。
"""
import os
import time

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROFILE_ROOT = os.path.join(BASE_DIR, ".web_profile")
CDP_PORT_BASE = 9335  # 每个通道一个端口，避免和多开浏览器抢

try:
    from DrissionPage import ChromiumOptions, ChromiumPage
    _IMPORT_ERR = ""
except Exception as _e:  # ImportError 或安装损坏
    ChromiumPage = None
    _IMPORT_ERR = str(_e)

__pages = {}  # site_id -> ChromiumPage 缓存（浏览器还活着就复用）

# 各站点配置。reply 列表只匹配「模型回复」节点（用户消息气泡用别的样式，天然不撞）；
# 未登录时主页没有输入框，input 是否出现就是登录判定。
SITE = {
    "web_deepseek": {
        "label": "DeepSeek",
        "home": "https://chat.deepseek.com/",
        "login": "https://chat.deepseek.com/sign_in",
        "note": "手机号验证码或扫码登录",
        "input": ["css:#chat-input", "tag:textarea"],
        "send_button": [],
        "reply": ["css:.ds-markdown--block", "css:.ds-markdown", "css:.markdown-body"],
    },
    "web_doubao": {
        "label": "豆包",
        "home": "https://www.doubao.com/chat/",
        "login": "",
        "note": "手机号验证码登录（未登录时主页会弹登录框）",
        "input": [
            'css:textarea[data-testid="chat_input_inputArea"]',
            "tag:textarea",
        ],
        "send_button": ['css:[data-testid="chat_input_send_button"]'],
        "reply": [
            'css:[data-testid="receive_message"]',
            "css:.receive-message",
            "css:.markdown-body",
        ],
    },
    "web_qwen": {
        "label": "通义千问",
        "home": "https://www.tongyi.com/",
        "login": "",
        "note": "阿里账号或手机号登录",
        "input": ["css:#chat-input", "tag:textarea"],
        "send_button": [],
        "reply": [
            "css:.tongyi-markdown",
            "css:.answer-item",
            "css:.markdown-body",
        ],
    },
    "web_kimi": {
        "label": "Kimi",
        "home": "https://www.kimi.com/",
        "login": "",
        "note": "手机号验证码或扫码登录",
        "input": ["tag:textarea"],
        "send_button": ["css:button.send-button", "css:.send-button"],
        "reply": ["css:.markdown-body", "css:.content-render", "css:.msg-content"],
    },
    "web_gemini": {
        "label": "Gemini",
        "home": "https://gemini.google.com/app",
        "login": "https://gemini.google.com/app",
        "note": "Google 账号登录；Google 对自动化浏览器偶有拦截，被拦就换账号或稍后再试",
        "input": [
            "css:rich-textarea .ql-editor",
            'css:rich-textarea div[contenteditable="true"]',
            'css:div[contenteditable="true"]',
        ],
        "send_button": [
            "css:button[aria-label*='发送']",
            "css:button[aria-label*='Send']",
        ],
        "reply": [
            "css:model-response .markdown",
            "css:model-response",
            "css:message-content",
        ],
    },
}


def available():
    """DrissionPage 装好了没。装好返回 True，没装返回错误信息字符串。"""
    if ChromiumPage is None:
        return "未安装 DrissionPage（pip install DrissionPage）：%s" % _IMPORT_ERR
    return True


# DrissionPage 自动探测会漏装在非常规位置的浏览器（实测只装 Edge 时找不到），
# 按 Chrome → Edge 常见路径兜底探测一遍
_BROWSER_CANDIDATES = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe"),
]


def _browser_path():
    for p in _BROWSER_CANDIDATES:
        if p and os.path.exists(p):
            return p
    return ""


def label(site_id):
    return (SITE.get(site_id) or {}).get("label", site_id)


# ---------- 浏览器管理 ----------
def _co(site_id):
    co = ChromiumOptions()
    co.set_local_port(CDP_PORT_BASE + list(SITE).index(site_id))
    co.set_user_data_path(os.path.join(PROFILE_ROOT, site_id))
    co.set_argument("--window-size=1280,900")
    co.set_argument("--lang=zh-CN")
    path = _browser_path()
    if path:
        co.set_browser_path(path)
    return co


def _page(site_id):
    if ChromiumPage is None:
        raise RuntimeError(available())
    pg = __pages.get(site_id)
    if pg is not None:
        try:
            pg.url  # 心跳：浏览器还活着就复用
            return pg
        except Exception:
            __pages.pop(site_id, None)
    try:
        pg = ChromiumPage(_co(site_id))
    except Exception as e:
        raise RuntimeError(
            "无法启动/接管浏览器（确认本机装了 Chrome 或 Edge，且该端口没被占用）：%s" % e
        )
    __pages[site_id] = pg
    return pg


def _find(page, selectors, timeout=2):
    """按序尝试候选选择器，返回第一个命中的元素（可能为 None）。"""
    for s in selectors:
        el = page.ele(s, timeout=timeout)
        if el:
            return el
    return None


def _reply_texts(page, site):
    for s in site["reply"]:
        els = page.eles(s, timeout=1)
        if els:
            out = []
            for e in els:
                try:
                    t = (e.text or "").strip()
                except Exception:
                    t = ""
                if t:
                    out.append(t)
            if out:
                return out
    return []


# ---------- 登录 ----------
def check_login(site_id, timeout=15):
    """打开主页看聊天输入框在不在，在 = 已登录。"""
    site = SITE[site_id]
    page = _page(site_id)
    page.get(site["home"], timeout=30)
    return _find(page, site["input"], timeout=timeout) is not None


def login(site_id, log=print, timeout=600):
    """拉起/接管浏览器完成登录。已是登录态直接返回 True；
    否则打开登录页，轮询等用户在浏览器里操作完（主页出现输入框即成功）。"""
    site = SITE[site_id]
    page = _page(site_id)
    page.get(site["home"], timeout=30)
    if _find(page, site["input"], timeout=15):
        log("✅ %s 已处于登录状态，无需重复登录" % site["label"])
        return True
    page.get(site.get("login") or site["home"], timeout=30)
    log("🌐 请在弹出的浏览器窗口里完成 %s 登录（%s）" % (site["label"], site["note"]))
    deadline = time.time() + timeout
    while time.time() < deadline:
        time.sleep(2)
        try:
            if _find(page, site["input"], timeout=1):
                log("✅ %s 登录成功，登录态已保存，之后答题自动使用" % site["label"])
                return True
        except Exception:
            log("❌ 浏览器窗口被关闭，登录中断")
            __pages.pop(site_id, None)
            return False
    log("❌ 等待登录超时（%d 分钟），可稍后在「登录/配置」里重试" % (timeout // 60))
    return False


# ---------- 答题 ----------
def _fill(page, el, text):
    try:
        el.clear()
    except Exception:
        pass  # contenteditable 没有 clear，靠 input() 覆盖
    try:
        el.input(text)
        return
    except Exception:
        pass
    page.actions.click(el).type(text)


def _send(page, site):
    for s in site.get("send_button") or []:
        btn = page.ele(s, timeout=1)
        if btn:
            try:
                btn.click()
                return
            except Exception:
                pass
    # Actions 没有 .key()（4.x 实测），按下+抬起两步等价一次回车
    page.actions.key_down("Enter").key_up("Enter")


def ask(prompt, site_id, timeout=120):
    """发一条 prompt 给网页版模型，等回复停止变化后返回文本。
    抛 RuntimeError = 未登录/页面改版/超时，上层可提示用户。"""
    site = SITE[site_id]
    page = _page(site_id)
    page.get(site["home"], timeout=30)
    inp = _find(page, site["input"], timeout=20)
    if not inp:
        raise RuntimeError(
            "%s 未登录或页面加载失败，请先在 GUI 里完成网页登录" % site["label"]
        )
    _fill(page, inp, prompt)
    base = _reply_texts(page, site)  # 发送前已有的回复（旧对话残留），用于识别新回复
    _send(page, site)
    prev, stable, seen_new = None, 0, False
    deadline = time.time() + max(int(timeout), 90)
    while time.time() < deadline:
        time.sleep(1.5)
        texts = _reply_texts(page, site)
        if not texts:
            continue
        cur = texts[-1].strip()
        if not seen_new:
            seen_new = (not base) or len(texts) > len(base) or cur != base[-1].strip()
        if seen_new and cur and cur == prev:
            stable += 1
            if stable >= 3:  # 连续约 4.5 秒没变化 = 生成完毕
                return cur
        else:
            stable = 0
        prev = cur
    raise RuntimeError(
        "%s %d 秒内没有返回完整回复（检查登录态/网络，或站点改版）"
        % (site["label"], max(int(timeout), 90))
    )
