# -*- coding: utf-8 -*-
"""答题模型通道切换（供 gui.py 选模型、chaoxing.py 调用）。

通道一览：
  web_*  —— 五个网页版免费对话模型（DeepSeek/豆包/通义千问/Kimi/Gemini），
            DrissionPage 驱动本机浏览器作答，登录态存 .web_profile/<通道id>，
            见 web_chat.py（GUI 里登录、chaoxing.py 子进程里答题共用同一浏览器）
  api    —— 自定义 API Key（OpenAI 兼容接口：base_url + key + model）
  local  —— 本地模型（OpenAI 兼容接口，如 Ollama http://127.0.0.1:11434/v1）
  skip   —— 暂不接入：ask() 返回 None，题目留空

选择保存在本项目 llm_config.json。chaoxing.py 的 __ask_llm 会先问本模块，
未接入或通道失败时该题本轮留空，下一轮再试——怎么切都不会把刷课弄挂。

旧通道（内置硅基流动免费链 / dsh / WorkBuddy CLI）已按需求移除：
内置免费模型删除，本机网关与 CLI 场景由 api / local 两个通用通道覆盖。
"""
import json
import os
import re
import urllib.request

import web_chat

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "llm_config.json")

WEB_ORDER = ["web_deepseek", "web_doubao", "web_qwen", "web_kimi", "web_gemini"]

PROVIDERS = [
    {"id": pid, "label": "网页版 · %s" % web_chat.SITE[pid]["label"]}
    for pid in WEB_ORDER
] + [
    {"id": "api", "label": "API Key（OpenAI 兼容接口）"},
    {"id": "local", "label": "本地模型（OpenAI 兼容接口）"},
    {"id": "skip", "label": "暂不接入（答题留空）"},
]

PROVIDER_IDS = [p["id"] for p in PROVIDERS]

DEFAULT_CONFIG = {
    "provider": "skip",
    "video_speed": "auto",
    "api": {
        "base_url": "https://api.deepseek.com/v1",
        "key": "",
        "model": "deepseek-chat",
    },
    "local": {"base_url": "http://127.0.0.1:11434/v1", "key": "", "model": ""},
}


# ---------- 配置 ----------
def load_config():
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            saved = json.load(f)
        if isinstance(saved, dict):
            pid = saved.get("provider")
            cfg["provider"] = pid if pid in PROVIDER_IDS else cfg["provider"]
            # video_speed 透传（auto / 1 / 1.25 / 1.5 / 2），chaoxing.py 按它推进视频进度
            speed = str(saved.get("video_speed", "auto")).strip().lower()
            if speed in ("auto", "1", "1.25", "1.5", "2"):
                cfg["video_speed"] = speed
            for key in ("api", "local"):
                if isinstance(saved.get(key), dict):
                    cfg[key].update({k: v for k, v in saved[key].items() if v not in (None, "")})
    except (OSError, ValueError):
        pass
    return cfg


def save_config(cfg):
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


def provider_label(pid):
    for p in PROVIDERS:
        if p["id"] == pid:
            return p["label"]
    return pid


# ---------- OpenAI 兼容接口（api / local 通道共用） ----------
def _chat_completions(base_url, key, model, prompt, timeout):
    url = base_url.rstrip("/") + "/chat/completions"
    payload = {
        "model": model,
        "temperature": 0.1,
        "messages": [{"role": "user", "content": prompt}],
    }
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST"
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read().decode("utf-8", "replace"))
    try:
        text = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as e:
        raise RuntimeError("接口响应格式异常: %s" % e)
    return (text or "").strip()


def _ask_openai_compat(prompt, timeout, sub, label):
    url = (sub.get("base_url") or "").strip()
    model = (sub.get("model") or "").strip()
    if not url or not model:
        raise RuntimeError("%s的接口地址或模型名没配置，先点「登录/配置」补全" % label)
    return _chat_completions(url, sub.get("key") or "", model, prompt, timeout)


# ---------- 对外入口 ----------
def ask(prompt, timeout=60, provider_id=None):
    """按 llm_config.json 的选择答一题。返回文本；返回 None = 未接入（题目留空）。
    provider_id 传入时强制用该通道（selftest 用），否则读保存的选择。"""
    cfg = load_config()
    pid = provider_id or cfg.get("provider", "skip")
    if pid in ("skip", "", None):
        return None
    if pid.startswith("web_"):
        # 网页模型出全答常要 30~90 秒，答题超时下限放宽到 120 秒
        return web_chat.ask(prompt, pid, timeout=max(timeout, 120))
    sub = cfg.get(pid) or {}
    return _ask_openai_compat(prompt, timeout, sub, provider_label(pid))


def selftest(provider_id):
    """GUI「测试」按钮用：对选定通道发一道 1+1，返回 (ok, 消息)。"""
    if provider_id == "skip":
        return True, "未接入答题模型：测验/考试/作业的题目将留空提交"
    prompt = "1+1=?只回答一个数字，不要解释"
    try:
        if provider_id.startswith("web_"):
            state = web_chat.available()
            if state is not True:
                return False, state
            reply = web_chat.ask(prompt, provider_id, timeout=120)
        else:
            reply = ask(prompt, timeout=90, provider_id=provider_id)
    except Exception as e:
        return False, "测试失败：%s" % str(e)[:300]
    if not reply:
        return False, "通道返回了空回复"
    return True, "通道正常，回复：%s" % reply.strip()[:80]


def web_login(provider_id, log=print, timeout=600):
    """GUI「登录/配置」与向导用：拉起浏览器完成网页模型登录。"""
    state = web_chat.available()
    if state is not True:
        raise RuntimeError(state)
    return web_chat.login(provider_id, log=log, timeout=timeout)
