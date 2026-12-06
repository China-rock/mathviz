# MathViz v1.3.1（热修）

这版只拧一颗螺丝，但那颗螺丝会卡住新用户的第一步：**DeepSeek 默认模型名已过期**。

## 修了什么

- 默认模型从 `deepseek-chat` 改为 **`deepseek-flash`**（当前官方模型名，V4.1 Flash）。
  - DeepSeek 官方更新日志写明：`deepseek-chat` / `deepseek-reasoner` 已于 **2026-07-24** 停止使用。
  - 2026-09-10 起，连 `deepseek-v4-flash` 也降级为兼容别名，被路由到 V4.1 Flash；官方当前只列 `deepseek-flash` 与 `deepseek-v4-pro`。
- 新模型默认**开启思考模式**且会忽略 `temperature`。程序现在对 DeepSeek 自家模型显式传入
  `extra_body={"thinking": {"type": "disabled"}}`，延续旧 `deepseek-chat` 的非思考行为，
  避免延迟与 token 无端上涨；换到其他供应商不会插这个参数。
- README 与首次启动向导的模型名同步更新，并补上这段迁移说明。

## 谁需要升级

- **v1.3.0 新装用户、且没在「选项 → 模型」里手动改过模型名**：默认会调用已停用的 `deepseek-chat`，大概率直接报 `model not found`。请升级。
- 已经手动填过 `deepseek-flash`、其他模型或换过供应商的用户：不受影响，但升级也无害。
- v1.3.0 的其他功能（默认全能、新手引导、全能 vs 单学科对照）全部保留，详见
  [v1.3.0 Release](https://github.com/China-rock/mathviz/releases/tag/v1.3.0)。

## 安装 / 升级

下载本页的 `MathViz-1.3.1-Setup.exe` 覆盖安装即可；升级安装会沿用上次路径，
成片、缓存、Key、日志都在 `%LOCALAPPDATA%\MathViz`，不会丢。
程序内「帮助 → 检查更新」也能直接装。
