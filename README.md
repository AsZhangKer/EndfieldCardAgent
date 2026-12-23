# 环带斗牌 · 记牌器

《明日方舟：终末地》小游戏 **环带斗牌**（斗地主玩法）的轻量只读视觉记牌器。

参考 [zuogeren1/bqyw](https://github.com/zuogeren1/bqyw) 的轻量工程思路：**纯 OpenCV + NumPy 模板匹配**（零重型 ML 模型依赖、毫秒级低占用）+ **2560×1440 基准 16:9 等比缩放** + **核心逻辑与平台层解耦**（便于后续移植 Android）。

> 本工具**不读内存、不改文件、不模拟点击**，仅通过屏幕图像识别统计剩余未知牌张数。

---

## 功能特性

- **15 列标准记牌条**：置顶半透明悬浮展示 `大 小 2 A K Q J 10 9 8 7 6 5 4 3` 剩余未知张数。
- **炸弹 / 王炸高亮**：普通点数剩余 4 张高亮黄框；双王均未知高亮洋红框；已出完（`0`）自动变灰。
- **防重复计数**：夺权阶段实时预览手牌；进入对局且身份确定后锁定己方初始手牌（拓荒者 17 张 / 军阀 20 张），后续仅扣除上、下家打出的牌。
- **徽章交叉校验**：结合左右座位剩余张数徽章变化量校验出牌动画，降低误读风险。
- **对手出牌历史**：可展开/收起上家与下家最近出牌记录（含对手「放弃」记录）。
- **退出/结算自动重置**：进入结算页或连续离开牌桌（如返回大厅）后自动重置。
- **防截屏隐身**：启用 `SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)`，悬浮窗拖到牌面上也不会被 `mss` 抓进去干扰识别。
- **手动微调**：任意点数格子支持 **左键 -1 / 右键 +1 / 滚轮 ±1**。
- **全局热键**：
  - `F9`：切换鼠标穿透 / 解锁
  - `F10`：手动重置本局
- **云游戏 / 自定义窗口**：在设置（`⚙`）的「目标窗口」下拉框中可直接选择任意可见窗口（含 Edge/Chrome/Firefox 等浏览器窗口），配置自动保存到 `config.json`。
- **不强制提权**：普通权限即可启动和抓屏；若游戏以管理员权限运行（Windows UIPI 会拦截普通权限全局热键），顶部栏会直接显示 **`提权`** 按钮，也可双击 **`启动管理员.bat`** 或使用 `python gui.py --admin` 启动。

---

## 目录结构

```
hddpCardCounter/
├── core/                  # 纯逻辑层（无 Windows/GUI 依赖，便于移植 Android）
│   ├── cards.py           # 点数枚举、54 张牌堆定义、展示顺序
│   ├── geometry.py        # 2560×1440 基准 16:9 等比缩放 ROI
│   ├── counter.py         # 记牌器计数、炸弹/王炸判定、手动微调
│   ├── state.py           # 夺权 -> 对局 -> 结算状态机与徽章校验
│   ├── templates.py       # 归一化模板加载与 IoU+灰度+宽高比匹配
│   └── vision.py          # 手牌/顶牌/左右出牌区/角色/徽章/结算识别
├── platform_win/          # Windows 平台适配层
│   ├── screen.py          # DPI 感知、窗口查找、mss 抓屏、提权检测
│   ├── overlay_win32.py   # 鼠标穿透与防截屏隐身
│   ├── hotkey.py          # Win32 RegisterHotKey 全局热键
│   └── applog.py          # 日志轮转（保留最近 5 份）与配置持久化
├── templates/             # 归一化字形模板（已全部补齐）
│   ├── ranks/             # 手牌点数模板（13/13，大小王按竖排+红黑区分）
│   ├── played_ranks/      # 中央出牌区专属模板（13/13）
│   └── badge_digits/      # 座位剩余张数徽章数字（10/10）
├── tools/
│   ├── crop_templates.py      # 通用模板切片与标注构建工具（无本地硬编码路径）
│   └── build.py               # PyInstaller 打包脚本
├── gui.py                 # 悬浮记牌器入口
└── main.py                # 命令行自检与离线图片识别工具
```

---

## 运行方式

安装 Python 3.9+ 后安装依赖：

```powershell
pip install -r requirements.txt

# 启动悬浮记牌器（带控制台，方便看日志）
python gui.py

# 无控制台启动
pythonw gui.py

# 检查模板状态
python main.py selftest

# 离线识别单张游戏截图
python main.py inspect <截图路径>
```

### 打包 exe

```powershell
pip install pyinstaller
python tools/build.py
```

产物位于 `dist/hddp-card-counter.exe`（单文件，不强制请求 UAC 提权）。

### 安卓端（`android/`）

纯 Kotlin + Android Bitmap 实现（无需 OpenCV `.so`、无障碍或 Shizuku 权限），复用同一套 `templates/` 资产，支持移动端独立布局标定（按高度铺满分锚边适配 16:9 / 19.5:9 / 20:9 等横屏手机）。

```powershell
cd android
gradle :app:testDebugUnitTest :app:assembleRelease
```

产物位于 `android/app/build/outputs/apk/release/app-release.apk`。

---

## 补充或重建模板

支持从任意 16:9 游戏截图导出切片或按自定义 JSON 清单生成模板：

```powershell
# 导出单张或整个目录下的手牌/出牌/徽章切片
python tools/crop_templates.py <截图或目录> --out samples/crops

# 按自定义标注清单写入模板库（清单内路径相对清单所在目录）
python tools/crop_templates.py --labels labels.json --tpl-dir templates

# 从含高亮「放弃」胶囊的截图提取 pass_text.png
python tools/crop_templates.py --pass-image <截图路径> --pass-side right --tpl-dir templates
```

---

## 注意事项

- 游戏请保持 **16:9 比例**（720p / 900p / 1080p / 1440p / 4K 均可），并使用**窗口化或无边框全屏**，独占全屏会遮挡置顶悬浮窗。
- 抓屏依赖屏幕可见画面，请勿最小化或用其他不透明窗口遮住游戏牌桌。

---

## 许可协议

本项目采用自定义源码可用协议 **MPL-2.0NA-1.3**（`SPDX-License-Identifier: LicenseRef-MPL-2.0NA-1.3`，非 OSI 认证的原始 MPL-2.0），完整条款见 [LICENSE](LICENSE)（来源：[MPL-2.0_NA.md](https://github.com/48ytw4q7zg-sudo/all_license_na/blob/main/licenses/MPL-2.0_NA.md)）。
