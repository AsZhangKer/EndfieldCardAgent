EndfieldCardAgent

这是给《明日方舟：终末地》小游戏「环带斗牌」做的自动打牌工具，带一个 Windows 桌面控制台。它会自己看游戏窗口认牌和出牌区，让模型决定这手出什么，模型超时或者给出了不合法的牌就回退到本地规则；入局、夺权、结算、再来一局这些流程也会自动点。项目里有 AI 生成的代码，使用造成的一切后果由使用者自己承担。

最省事的用法（不用装 Python）

去 GitHub 的 Releases 页面下载最新的 win64 压缩包，名字类似 EndfieldCardAgent-v1.0.3-win64.zip：https://github.com/AsZhangKer/EndfieldCardAgent/releases/latest
解压到一个固定目录，比如 D:\EndfieldCardAgent，然后双击里面的 EndfieldCardAgent.exe。不需要装 Python，也不需要 pip install 任何东西。别直接在压缩包里双击，要先解压。
第一次运行 Windows 可能会弹“Windows 已保护你的电脑”，点“更多信息”再点“仍要运行”；接着会弹管理员权限提示，点“是”。这个工具要管理员权限才能点得动游戏窗口。
配置和日志会生成在 exe 同目录：llm.local.json、ui_settings.json、logs 文件夹。升级时把旧的 llm.local.json 复制到新目录就行，其他文件不用管。

用之前要知道的

系统是 Windows 10 或 11，64 位。
游戏必须设成 1600×900 窗口化，不能最小化，也不能被别的窗口挡住。这个工具用固定坐标点按钮，换分辨率会点歪。
游戏一般是以管理员身份运行的，所以本工具也要管理员权限。启动时会自己申请，点“是”就行。
还需要一个 OpenAI 兼容的模型接口和自己的 API Key，模型调用产生的费用自己承担。

版本说明

v1.0.3 的 exe 版已经不需要 Python、不需要 pip、不需要额外的点击助手。
v1.0.3 还把模型决定出牌之后的选牌和点出牌提速了：删掉了每次点击前等待不存在助手的 2 秒超时，牌与牌之间的间隔缩到 20 毫秒左右，6 张牌点完大约 0.3 秒。
旧版本 v1.0.0、v1.0.1、v1.0.2 都有各自的问题，别再用，下载最新的 v1.0.3。
源码里只剩一个启动脚本 启动AI助手.bat，给装了 Python 的人用。

启动后怎么用

先把游戏打开，调成 1600×900 窗口化，停在「幸运萝卜」活动主页，就是能看到「环带斗牌」和「开始匹配」的那一页，不要停在活动列表或大厅。
双击 EndfieldCardAgent.exe，权限提示点“是”。
第一次打开先在右边把 Base URL、API Key、模型 ID、思考级别这些填好，点保存；可以点“测试连接”看通不通。模型配置不对或者经常超时的话，会一直走本地规则。
左上角可以改系统提示词，不想改就留空，用内置默认提示词。
都填好后点「开始运行」。详细界面说明看同目录的 AI控制台使用说明.txt。

源码运行（装了 Python 的人用）

需要 Python 3.10 或更高版本。在项目目录打开终端，执行：
pip install -r requirements.txt
然后先打开游戏，停在「幸运萝卜」活动主页，双击目录里的 启动AI助手.bat，UAC 提示点“是”。也可以直接运行：
python app_entry.py
如果要用命令行跑自动对局，需要管理员身份的终端：
python tools\auto_play.py 3 260 pvp
三个参数分别是局数（0 是无限）、单局最长秒数、模式（pvp 真人匹配，train 训练模式）。

配置和日志放在哪

llm.local.json：模型接口、API Key、提示词和超时这些，本地私有，别发给别人或者上传。仓库里有不含密钥的样例 llm.local.example.json。
ui_settings.json：界面选项，快捷键、局数、模式、单局最长秒数、急停时是否自动离场。
logs/auto_play_stats.jsonl：每局结果和每一手的记录，找问题先看这个。
logs/events.jsonl：点击和界面的流水日志，排查卡在哪一步时看它。
templates/：牌面模板图片，exe 版打在 _internal 里面，不要删。

其他说明

真人匹配会操作真实游戏客户端，也会影响到同一局的其他玩家，用不用、怎么用自己判断，出了问题自己负责。
仓库和发行包里没有 API Key、日志、截图或录像；注意不要把 llm.local.json、ui_settings.json 和 logs 目录打包发出去。
本项目是在 zuogeren1/hddpCardCounter 的代码和资源基础上继续改的，许可证看 LICENSE，感谢原作者。
「明日方舟：终末地」「Endfield」这些都是上海鹰角的版权，本项目跟官方没关系，只是社区做的东西，仅供学习交流，下载后请在 24 小时内删除。
