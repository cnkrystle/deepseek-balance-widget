# DeepSeek Balance Widget

桌面余额小挂件 — Tesla 车机风格暗黑 UI，实时显示 DeepSeek API 账户余额。

## 功能

- 💰 显示 DeepSeek API 总余额、充值/赠送明细、已消耗量
- 🔄 每 N 分钟自动刷新（可配置）
- 🫥 窗口隐藏到屏幕侧边，鼠标靠近自动滑出
- 🎨 Tesla 车机极简风格 — 纯黑主题，圆角窗口
- 🔝 始终置顶，可拖拽，右键菜单

## 使用方式

### 方式一：双击运行

双击桌面 **DeepSeek** 快捷方式，或在项目目录双击 `dist/DeepSeekBalance.exe`。

### 方式二：Python 运行

```bash
pip install -r requirements.txt   # 核心零依赖，可选 pystray+Pillow
python deepseek_widget.py
```

首次运行会提示输入 API Key（在 [platform.deepseek.com](https://platform.deepseek.com) 获取）。

## 打包

```bash
pip install pyinstaller
pyinstaller --onefile --noconsole --name DeepSeekBalance deepseek_widget.py
# 输出: dist/DeepSeekBalance.exe
```

## 配置文件

`config.json` 保存在 exe 同目录，包含 API Key 和窗口位置，请勿分享。
