<p align="center">
  <img src="assets/tokencard-token.png" width="150" alt="TokenCard 图标">
</p>

<h1 align="center">TokenCard</h1>

<p align="center">
  <strong>把散落在不同 AI 服务里的 Token、费用与限额，收进一张 GNOME 桌面卡片。</strong>
</p>

<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/Python-3-3776AB?logo=python&logoColor=white">
  <img alt="GTK" src="https://img.shields.io/badge/GTK-4-4A86CF?logo=gtk&logoColor=white">
  <img alt="libadwaita" src="https://img.shields.io/badge/libadwaita-GNOME-4A86CF?logo=gnome&logoColor=white">
  <img alt="Platform" src="https://img.shields.io/badge/platform-Arch%20Linux-1793D1?logo=archlinux&logoColor=white">
</p>

TokenCard 是一款面向 Arch Linux / GNOME 的桌面 AI 用量看板。它统一追踪 **ChatGPT / Codex、OpenAI API、OpenCode、LiteLLM 与 DeepSeek**，让今日 Token、订阅限额、模型用量、费用、余额和预算一眼可见。

它使用 Python、GTK 4 与 libadwaita 构建，无需 GNOME Shell 扩展。

## 桌面卡片

<p align="center">
  <img src="assets/desktop-card.png" width="420" alt="TokenCard 桌面卡片截图">
</p>

桌面卡片是一块常驻、透明、无边框的小看板，适合工作时随手确认消耗情况。

- **今日 Token**：快速判断当天的使用强度。
- **5 小时与每周限额**：显示 ChatGPT / Codex 当前窗口的剩余比例。
- **累计 Token 与费用**：彩色分组数字便于识别数量级，色带表现预算比例。
- **预算剩余**：费用和 Token 预算由用户设置，只作提醒，不会阻断任何调用。
- **快捷控制**：展开完整统计、固定卡片位置或关闭窗口。
- **轻量刷新**：启动时先读取本地缓存，默认每三分钟后台更新一次。

卡片支持切换数据来源、拖动位置、悬停查看精确值；双击内容区或点击展开按钮即可进入完整应用。

## 完整应用 UI

<p align="center">
  <img src="assets/app-dashboard.png" alt="TokenCard 完整统计界面截图">
</p>

完整界面沿用醒目的波普艺术语言：高饱和平涂、粗黑描边和硬阴影。信息层级保持简单，先看摘要，再看趋势和明细。

- **顶部导航**：在 Token 总览、LiteLLM、OpenAI 与 DeepSeek 页面之间切换。
- **摘要卡片**：同时展示每日、累计和今日 Token。
- **每日趋势**：七级纵轴与分段颜色帮助识别正常、偏高和极端用量。
- **模型与供应商视图**：可按日期或模型查看用量、请求数、输入/输出 Token 和费用。
- **费用分析**：OpenAI 与 DeepSeek 页面可直接展开每日费用图和模型花费。
- **缓存分析**：展示命中率、每日命中/未命中以及缓存失效原因。
- **个性化设置**：选择卡片指标，设置费用预算、Token 月预算和每日 Token 上限。

## 功能一览

| 能力 | 说明 |
| --- | --- |
| 多来源统计 | ChatGPT / Codex、OpenAI API、OpenCode、LiteLLM Proxy、DeepSeek API |
| 用量可视化 | 今日、每日、累计、按模型、按供应商与缓存命中统计 |
| 费用与余额 | 组织费用、代理费用、DeepSeek 官方余额与订阅参考价 |
| 预算提醒 | Token 月预算、费用月预算、每日 Token 图表上限 |
| 桌面集成 | 应用菜单、登录自启动、悬浮卡片、位置固定与后台刷新 |
| 凭据安全 | API 密钥存入 GNOME Keyring，不写入仓库或普通配置文件 |

## 系统要求

- Arch Linux + GNOME / Wayland
- Python 3
- GTK 4、libadwaita、PyGObject、pycairo 与 libsecret

其他提供上述依赖的 Linux 发行版也可以自行尝试。

## 安装

```sh
sudo pacman -S --needed python python-gobject python-cairo gtk4 libadwaita libsecret
cd ~/MyCode/TokenCard
/usr/bin/python3 desktop.py
gtk-launch io.github.tokencard.TokenCard
```

也可在 GNOME 应用列表打开 **TokenCard**，或运行 `/usr/bin/python3 app.py`。安装脚本不需要 `sudo`，只注册当前用户的应用菜单项和 XDG 登录自启动。保留项目目录原位；移动后重新执行 `desktop.py`。

## 使用与图表规则

- 用小组件顶部的下拉菜单切换来源。双击竖柱区（或点展开图标）打开完整统计，右键关闭，拖动工具栏移动；点图钉可固定当前位置，再次点击恢复拖动。GNOME Wayland 下它是透明无边框窗口，不会固定在壁纸层。
- 平时只显示彩色色带：设置预算后色带长度对应预算比例，未设预算的用量和余额使用对数刻度；悬停可看精确值。卡片顶部可直接看今日已用 Token；每项指标为「小标题 + 数字与色带」的简约两行布局，Token 用量项只显示彩色数字。
- 设置中可填「每日 Token 上限」，它只决定每日 Token 图的高度标准和满格颜色，不会阻断 ChatGPT 或 API 调用。留空时使用默认 500M 上限，纵轴七格（前 4 格 0–50M，50M 以上占后 3 格），只用 K/M、不使用 B；柱子颜色按绝对用量：<10M 青色，10–50M 蓝色，50–100M 橙色，100–500M 紫色，500M+ 红色。点击每日/累计/今日 Token 可切换独立视图。柱子顶部只显示高位数字（如 50,xxx,xxx 显示为 50M），纵轴统一标注 K/M 单位。
- 厂商颜色：OpenAI 与 Codex 统一归入 OpenAI，并使用绿色厂商标签；其模型使用青色系。Claude 厂商使用黄色，模型使用橙色系。
- DeepSeek/OpenAI 统计页点击「费用」会在应用内向下展开每日费用图，不新开窗口。余额仍通过官方余额接口读取。
- 每日费用图七格（前 4 格 0–15 ¥，15–100 ¥ 占后 3 格）；低于 8 ¥ 为青色，8–15 ¥ 蓝色，15–30 ¥ 橙色，30–100 ¥ 紫色，100 ¥ 以上红色。DeepSeek 图下方还列出模型花费。
- ChatGPT 订阅会自动识别 Plus/Pro，按官网价 20/200 USD 每月计入 OpenAI 总费用；余额显示为 0。卡片显示订阅计划，点击费用可查看计划、官网价和本机最早识别日期。
- 统计窗口可拖动标题栏移动、拖边缘缩放；卡片统计缓存在 `~/.cache/tokencard/card.json`，启动时先秒开缓存再后台刷新。完整统计窗口和卡片采用波普艺术风格：4px 黑色粗边、高饱和平涂撞色、2px 圆角与硬阴影；不使用网点纹理，卡片内每项指标是独立的纯色小卡。OpenCode 和 OpenAI API 可切换「按日期」与「按模型」。悬停竖柱看数值，或展开「逐项精确数值」。DeepSeek 余额接口不提供用量明细。
- 点右上角齿轮，可勾选显示项、设置各来源的费用及 Token 月预算、关闭登录自启。预算填空后点应用即可清除。
- 默认每三分钟刷新；也可点左上角的刷新按钮。`—` 代表没有数据、没有预算或来源未连接，不代表零。

## 数据来源

| 来源 | 显示什么 | 如何接入 |
| --- | --- | --- |
| OpenCode | 本机当月输入、输出、推理和缓存 Token、按日及前 50 条模型明细；Agent 自身费用显示为零 | `opencode stats --json` 无需密钥；逐日 Token 通过 OpenCode 的统计 API 查询 |
| OpenAI API | 组织当月 Completions Token、按模型用量及组织费用（UTC，可能延迟） | 使用组织管理员密钥，不是普通 API Key，也不适用于 ChatGPT 订阅 |
| LiteLLM Proxy | 所有经过代理的供应商、模型、Token、每日用量和费用 | 在设置中填写 Proxy 地址与可读取 spend logs 的 Key |
| DeepSeek API | LiteLLM 中的 DeepSeek 用量；DeepSeek 官方余额 | DeepSeek Key 只读取余额；用量由 LiteLLM 提供，失败时回退 Downloads 导出 |

OpenCode 返回的模型记录仍包含各供应商成本；TokenCard 将其中 DeepSeek provider 的成本归入 DeepSeek 费用，不把它算作 OpenCode Agent 自身费用。

OpenAI 配置：登录 [OpenAI 平台的组织管理员密钥页面](https://platform.openai.com/settings/organization/admin-keys)，用组织所有者账号创建 **Admin API Key**。没有权限时请联系组织所有者；普通项目密钥或 ChatGPT 订阅都不能替代它。

在 GNOME 终端运行需要的命令。`secret-tool` 会提示输入密钥；不要把密钥写在命令行里，也不要发到聊天中。存入后在小组件选择 **OpenAI API** 并点刷新。

```sh
secret-tool store --label='TokenCard · OpenAI' application tokencard source openai
secret-tool store --label='TokenCard · DeepSeek' application tokencard source deepseek
secret-tool store --label='TokenCard · LiteLLM Proxy' application tokencard source litellm
```

LiteLLM 需要启用 PostgreSQL 与 spend logs。TokenCard 使用官方推荐的分页接口
`/spend/logs/v2`，在独立的 LITELLM 页面按 `custom_llm_provider` 展示全部供应商的
请求数、输入/输出 Token、总 Token 与费用；OpenAI 页另有独立的代理流量区块，
不会与 OpenAI 官方组织接口的数据相加；
DeepSeek 页面只取其中的 DeepSeek 请求。Proxy 不可用时，DeepSeek 会回退读取
`~/Downloads/usage_data_*`。

仓库的 `litellm-config.yaml` 还提供 `gpt-*` 和 `codex-*` 的 ChatGPT 订阅路由。
Codex 可保留自己的 ChatGPT 登录，由 LiteLLM 做访问控制并记录请求与 Token；
给 Codex 的 Virtual Key 只需模型调用权限，TokenCard 则应使用有权读取
`/spend/logs/v2` 的管理 Key 或独立只读 Key。

所有需要统计的客户端都必须把 OpenAI 兼容 Base URL 改为 LiteLLM，例如
`http://localhost:4000/v1`，并使用 LiteLLM 创建的 Virtual Key。仍然直接请求供应商
官方地址的调用不会经过 Proxy，因此不会进入 LiteLLM 统计。

移除连接时，用相同的 `application tokencard source …` 参数运行 `secret-tool clear`，并移除可能设置的 `OPENAI_ADMIN_KEY` / `DEEPSEEK_API_KEY` / `LITELLM_API_KEY` 环境变量。这些环境变量可用于临时测试，登录自启动请优先用 GNOME 密钥环。应用不读取 OpenCode 的登录凭据。没有配置密钥时不请求该远程来源；配置后凭据仅发送到对应 API。

**真实余额与预算不同。** Token 预算与费用预算是手动设置的月上限，卡片显示上限减去已用值（最低为零），不会限制调用。它们不是官方剩余配额或账户余额。OpenCode 的费用是工具记录值，不是账单；OpenAI 费用接口返回组织成本，不是余额。DeepSeek 官方余额接口不提供剩余 Token；App 不按价格换算或猜测剩余 Token。不同来源可能重复覆盖同一次调用，因此不相加。

## 验证

```sh
/usr/bin/python3 -B -m unittest -v
```
