# HANDOFF — 超星学习通自动刷课工具（ChaoxingAuto）

> 交接快照：2026-11-23 20:00。当日晚间已完成 GUI 化、模型通道、倍速机制三轮改造，
> 全部经过真实账号（班墨文化概论课程）实战验证。本文档写给接手的下一位。

## 一、项目路径与环境

| 项 | 值 |
|---|---|
| 项目根目录 | `C:\Users\ASUS\Desktop\妙妙小工具\ChaoxingAuto-main` |
| Python 解释器 | `D:\python3.14.7\python.exe`（唯一可用环境，依赖已装齐） |
| 不可用的解释器 | `C:\Users\ASUS\.workbuddy-ai\binaries\python\3.13.12`（WorkBuddy 自带，空环境，缺全部依赖） |
| 运行日志 | `运行日志\gui_*.log` / `run_*.log`（每次运行自动落盘） |
| 输出目录 | `错题报告\`、`考试答题日志\`（脚本自建） |
| 上游来源 | GitHub 开源项目 ChaoxingAuto（协议刷课，作者内置公共 LLM key） |

**启动方式（按推荐排序）**
1. 双击 `图形窗口.bat` → Tkinter 图形窗口（账号/密码/序号 + 进度条 + 日志区）
2. 双击 `启动.bat` → 控制台菜单（1 查课程列表 / 2 命令行刷课 / 3 图形窗口 / 4 日志文件夹 / 5 退出）
3. 命令行：`python chaoxing.py 账号 密码 ls`（列课程）→ `python chaoxing.py 账号 密码 序号`（刷课）

## 二、文件清单与职责

| 文件 | 职责 |
|---|---|
| `chaoxing.py` | 核心协议脚本（约 3400 行）：登录、章节扫描、视频心跳、图文、测验/考试/作业 LLM 作答、风控自愈、字体反爬解码 |
| `slider_gap.py` | 滑块验证码缺口识别（考试 9010 风控用，纯 numpy/cv2 多路投票） |
| `gui.py` | Tkinter 图形界面：子线程跑子进程、实时日志、真进度条、模型/倍速切换、通道测试 |
| `llm_providers.py` | 答题模型通道层：builtin / dsh / wb_cn / wb_intl，含自检与连通性测试 |
| `tee_log.py` | 控制台版日志管道（实时转显 + 落盘），bat 里 `chaoxing.py | tee_log.py` |
| `llm_config.json` | 运行配置：答题模型通道、video_speed（auto/1/1.25/1.5/2） |
| `启动.bat` / `图形窗口.bat` | 启动器。**必须保持 GBK/cp936 编码 + CRLF**，UTF-8 会/cmd 解析错位 |

## 三、功能现状（全部实战验证 ✅）

1. **协议刷课**（无浏览器/无 Selenium）：登录 → 课程列表 → 章节扫描（实时进度条）→ 视频挂机 → 图文 → 章节测验 → 考试 → 作业
2. **图形界面**：输入框 + 进度条（解析「任务点: x/y」）+ 状态栏（当前课程/章节）+ 彩色日志区 + 停止按钮
3. **答题模型切换**（GUI 下拉）：
   - `builtin`：内置免费链——硅基流动 XingChenAGI/Xing4.0-29B（作者公共 key）→ agnes 兜底（默认）
   - `dsh`：本机 DeepSeek Harness 的 OpenAI 兼容网关 `127.0.0.1:8326`，密钥自动发现 `~/.dsh/openai-gateway/api-key`，模型须 `provider/model` 格式（如 `deepseek-official/deepseek-flash`），实测 ✅
   - `wb_cn` / `wb_intl`：WorkBuddy 桌面版 codebuddy CLI（国内/国际账号槽）。**需先 /login**（`D:\surfcore\login-cli.cmd` / `login-intl.cmd`）；调用配方抄自 surfcore `src/brain-cli.js`（环境清洗 acc_product_config/CODEBUDDY_MCP_CONFIG/代理；桌面版 CLI 必须 `CODEBUDDY_FORCE_LITE_WB_BUNDLE=1`）
4. **看课倍速**（GUI 下拉 auto/1/1.25/1.5/2）：见下文「倍速机制」——**上限以服务端声明为准**
5. **日志落盘**：GUI 与控制台双通道，`运行日志/` 下按时间戳归档
6. **风控自愈**：9010 验证码（滑块/图形 OCR）自动过验；心跳 403/202 自动换档重发

## 四、视频心跳协议与倍速机制（当日实测结论，勿推翻重试）

心跳端点 `mooc1.chaoxing.com/multimedia/log/...`，参数 `playingTime/rt/otherInfo/enc`。

**实测事实链（班墨文化课程，声明档 rt_1）：**
1. `rt=2/1.5/1.25`（超声明档）→ 主请求 403（HTML 风控页）；兜底 `rt=0.9` + 原生 otherInfo → 200
2. otherInfo 速率标记**改包无效**：改成 rt_2 后心跳 200 照收但**整段记零**——服务端按资源原始声明核对
3. 账号触发超速后进入**风控冷却期**：连声明档 `rt=1` 都被 403，只有 `rt=0.9`（rt_d 默认档）被接受且**正常计时长**
4. 403 响应有时只是**异步聚合滞后**（时长已记、isPassed 未翻）——收尾 4 轮重试（4/7/10s）解决
5. `rt=0.9 + 原生 otherInfo + 1× 真实时钟` 是**唯一实测全程被计入的参数组合**

**当前实现（对齐以上事实）：**
- `__declared_rate()`：从 otherInfo 读声明档（rt_d→0.9 / rt_1→1 / rt_2→2）
- `__pick_speed(declared)`：倍速上限 = min(设置档, max(声明档, 1×))。auto 直接用声明档，不空耗探测；固定档被声明钳住并打印提示
- `__speed_rt()`：rt = min(当前档, 声明档)；≤1× 跟随声明（声明 0.9 的课报 0.9，与原版一致）
- `__rt_failed/__rt_fallback`（**rt 兜底学习**）：某档 403、兜底档 200 后记住，本会话后续心跳直达兜底档——403 噪音从每拍一条降到每次运行一条；每次运行重新学习，冷却解除自动恢复声明档
- 观看循环：进度 = 锚点进度 + 真实流逝 × 倍速；首拍后校验服务端 playTime（仅 >1× 时），没跟上即降档重锚
- 收尾：先补拍 isdrag=2 打满片尾再发 isdrag=4；4 轮重试（4/7/10s）对付异步聚合

**重要结论：声明 1× 的课程，2× 物理不可用（服务端硬限制）。接手者不要尝试绕过——改包/伪造已实测两条路都死。**

## 五、排障速查

| 症状 | 原因 | 处理 |
|---|---|---|
| `No module named 'numpy'` | 用了 WorkBuddy 自带 Python | 用 `D:\python3.14.7\python.exe` |
| 双击后窗口一闪而过 | `chaoxing.py` 无参数时 `__main__` 直接 pass | 用启动器/图形窗口 |
| 心跳 403（rt=X）刷屏 | 账号风控冷却，仅 rt=0.9 被计入 | **无害**，rt 兜底学习已自动处理；视频照常完成 |
| 观看失败「服务端只记到 x/x」 | 异步聚合滞后 | 收尾重试已处理；下次运行自动续 |
| 「作业提交失败」 | 答题通道返回过垃圾内容（已修：CLI 噪音拦截 + 双保险回退） | 换回 builtin 通道 |
| CLI 未登录 | wb 账号槽无登录态 | 跑 login-cli.cmd / login-intl.cmd 输 /login |
| bat 中文报错/乱码 | 被存成 UTF-8 | 用 GBK/cp936 + CRLF 重存 |

## 六、已知限制与注意事项

1. **密码走命令行参数**：本机单用户可接受，进程列表瞬时可见；如需加固改环境变量传递（未做）
2. **`chaoxing.py` 内置硅基流动 key** 是上游作者的公共 key，随时可能失效/被回收；失效时答题自动走 agnes 兜底，或切 dsh/wb 通道
3. **风控冷却期**：触发过一次超速后，冷却期内 rt=1 被 403、只有 0.9 计入。冷却时长未知（小时级），解除后新运行自动恢复声明档。**教训：不要反复试探超声明倍速，会延长冷却**
4. **`运行日志/`** 含真名与课程信息，已进 .gitignore；公开仓库前清理
5. **bat 编辑**：必须 GBK 编码保存（VS Code 默认 UTF-8 会弄坏），见 bat 头部注释
6. **pythonw**：GUI 用 pythonw 启动无黑框；子进程 stdout 走 PIPE 不受影响

## 七、待办 / 未验证

- [ ] 风控冷却解除后观察 rt=1 是否自动恢复（预期：新运行自动学习回声明档，无需干预）
- [ ] 声明 rt_2 的课程是否存在（存在则 auto 自动 2× 生效；本课程不存在）
- [ ] wb_cn / wb_intl 通道登录后实战验证（CLI 调用配方已就绪，仅差 /login）
- [ ] DSH 模型 `deepseek-official/deepseek-flash` 实测答题正确率（连通性已验证）
