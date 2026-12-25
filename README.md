# EndfieldCardAgent

《明日方舟：终末地》1.7限时活动环带斗牌的 Windows端AI打牌助手，带桌面控制台。它读取游戏窗口画面识别手牌与出牌区，用 LLM 通过工具调用决定出牌，并把每手动作和结果记录到本地。
用于帮助哪些不会打斗地主但是还想拿满活动奖励的玩家！
本项目包含AI生成代码，含有AI功能，一切使用本项目造成的后果均由用户自行承担。

当前版本支持：
- 联机匹配与训练模式
- 系统提示词与模型接口配置（Baseurl、API-Key、Model-ID、ThinkingLevel、Timeout、Nax tokens output.. etc）
- 全局紧急停止快捷键
- 设定自动对局数
- 实时运行日志记录
- 选牌、夺权（地主）、自动识别结算UI、离场后自动开下一句等……

## 运行环境

- Windows 7/8.x/10/11（要求py环境、依赖包齐全）
- Python 3.10 ~ 3.15
- Endfield 游戏窗口（建议以管理员身份运行游戏）
- 游戏分辨率必须设置为 1600*900 ! 这很重要！本项目强需求绝对坐标，请不要使用其他分辨率；且必须为窗口化模式、无遮挡；


依赖一键安装bat脚本：
```bat
pip install -r requirements.txt
```

## 启动

先打开Endfield，调整为1600*900，窗口化，进入F7-幸运萝卜的游戏-保持在活动主页（不是活动菜单页）不要动，然后双击项目根目录的：“启动AI助手.bat”

> 启动时会弹出 Windows 的 UAC 管理员权限提示，请点 **“是”**。游戏通常以管理员权限运行，控制台也必须以管理员权限启动才能自动点击；不需要安装任何额外的点击助手。

也可执行（会自动请求管理员权限并重启自身）：
```bat
python tools\ai_console.py
```
也可以双击 `启动管理员.bat`（同样启动 AI 控制台）。

如果日志出现“点击失败／需要管理员权限”，或一直重复“点击「开始匹配」”画面不动，请先确认 UAC 提示已同意、游戏为 1600×900 窗口化且窗口未被其他程序遮挡，再重新双击 `启动AI助手.bat`。

首次启动后，在右侧 模型配置 里填写你的 baseurl、API-Key、Model-ID、思考等级(GPT-6.2-Sol推荐low, Qwen3.8/4.0 flash和deepseek-chat(官)推荐medium,deepseek-v4.1-flash(opencode等第三方)推荐off(因为速度较慢，容易被过牌)) 等参数；
需要自定义策略时编辑左上的系统提示词。保存后的配置写入 `llm.local.json`，该文件已被 `.gitignore` 忽略。`llm.local.example.json` 是不含真实密钥的配置样例。

更细的界面说明与实际对局注意事项见 [AI控制台使用说明.md](AI控制台使用说明.md)。

## 配置

- `llm.local.json`：模型接口、API Key、超时与可选系统提示词（本地私有，不提交）
- `ui_settings.json`：界面选项（快捷键、局数、模式、单局时限、急停是否离场，本地私有）
- `logs/auto_play_stats.jsonl`：逐局结果与每回合实践日志记录
- `templates/`：牌面资源（用于快速ocr比对认牌）

系统提示词可直接在控制台修改；留空时使用 `mcp_server/llm.py` 中的内置默认提示词。

## 项目结构

```text
tools/ai_console.py      桌面控制台（Tkinter）
tools/auto_play.py       自动对局主流程（入口 → 夺权 → 出牌 → 结算）
mcp_server/              抓屏、OCR、视觉识别、规则、LLM 客户端与 MCP 服务
templates/               牌面与 UI 模板
启动AI助手.bat            Windows 启动入口
启动调试窗口.bat          旧版实时调试监视窗口
```

## 说明

- 本项目基于 [zuogeren1/hddpCardCounter](https://github.com/zuogeren1/hddpCardCounter) 的代码与资源继续开发，许可证保留在 [LICENSE](LICENSE)，非常感谢原作者和整个开源社区的无私奉献！
- 若需要匹配真人联机游玩，会影响到同一局的其他玩家，可能造成不公平现象，使用过程中请自行确认使用边界，避免违反游戏规则！
- 仓库不包含 API Key、对局截图或录像；`llm.local.json`、`ui_settings.json`、`logs/`、`recordings/`、`mcp_server/shots/` 默认忽略。
- “明日方舟：终末地”、“Endfield”等均为上海鹰角网路的版权，本项目与之无关，仅为社区创作，仅供学习交流，请在下载后24小时内删除；
- 若使用本项目导致游戏的封号、处罚等问题，本项目开发者概不负责。
