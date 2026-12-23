# EndfieldCardAgent

《明日方舟：终末地》小游戏「环带斗牌」的 Windows 自动打牌助手，带桌面控制台。它读取游戏窗口画面识别手牌与出牌区，用 LLM 通过工具调用决定出牌，超时或输出不合法时回退本地规则，并把每手动作和结果记录到本地。

当前版本支持：

- 真人快速匹配与训练模式
- 系统提示词与模型接口配置（Base URL、API Key、Model ID、思考级别、超时、最大 tokens、温度）
- 全局紧急停止快捷键、立即停止、下一轮停止
- 局数可设为 0（不限局数，持续运行到手动停止）
- 实时运行日志与最近 3 局历史记录
- 选牌、夺权、结算、离场等流程自动执行

## 运行环境

- Windows 10/11
- Python 3.10+（当前开发环境为 Python 3.15）
- 以管理员权限运行的「终末地」游戏窗口

安装依赖：

```bat
pip install -r requirements.txt
```

## 启动

先打开游戏并停在主界面，然后双击项目根目录的：

```bat
启动AI助手.bat
```

也可以运行：

```bat
python tools\ai_console.py
```

首次启动后，在右侧「模型配置」里填写接口地址、API Key、模型 ID 等参数并保存；需要自定义策略时编辑左上的「系统提示词」。保存后的配置写入 `llm.local.json`，该文件已被 `.gitignore` 忽略。`llm.local.example.json` 是不含真实密钥的配置样例。

更细的界面说明与实际对局注意事项见 [AI控制台使用说明.md](AI控制台使用说明.md)。

## 配置

- `llm.local.json`：模型接口、API Key、超时与可选系统提示词（本地私有，不提交）
- `ui_settings.json`：界面选项（快捷键、局数、模式、单局时限、急停是否离场，本地私有）
- `logs/auto_play_stats.jsonl`：逐局结果与每手事件记录
- `templates/`：牌面模板资源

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

- 本项目基于 [zuogeren1/hddpCardCounter](https://github.com/zuogeren1/hddpCardCounter) 的代码与资源继续开发，许可证保留在 [LICENSE](LICENSE)。
- 自动对局与真人匹配会操作真实游戏客户端，并影响同一局的其他玩家；请自行确认使用边界与游戏规则。
- 仓库不包含 API Key、对局截图或录像；`llm.local.json`、`ui_settings.json`、`logs/`、`recordings/`、`mcp_server/shots/` 默认忽略。
