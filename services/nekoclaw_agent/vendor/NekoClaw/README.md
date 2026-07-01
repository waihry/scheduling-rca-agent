# NekoClaw

`NekoClaw` 是 `openclaw-mini` 的轻量级 Python 实现，提供核心 Agent 运行时能力，包含会话管理、上下文优化、技能系统和 WebSocket 网关。

## Features

- **持久化会话**：JSONL 格式存储对话历史
- **智能上下文**：自动裁剪/压缩长对话
- **技能扩展**：支持按需加载的技能系统（如文档生成）
- **多工具链**：内置 read/write/exec 等基础工具
- **长期记忆**：关键决策自动归档
- **WebSocket 网关**：支持外部客户端接入

## Requirements

- Python 3.11+
- 环境变量配置（见 Configuration）

## Installation
```bash
python -m pip install -e .
```

## Quick Start

**交互模式**
```bash
nekoclaw chat
```

**WebSocket 网关 + 通过网关聊天**
```bash
# 终端1：如有旧实例先关闭（本机仅允许一个网关）
nekoclaw gateway close

# 终端1：启动网关
nekoclaw gateway --port 8080 --token demo-token

# 终端2：通过网关聊天
nekoclaw chat --gateway --gateway-url ws://127.0.0.1:18789 --gateway-token demo-token
```

**仅启动 WebSocket 网关**
```bash
nekoclaw gateway --port 18789
```

**关闭本机所有网关**
```bash
nekoclaw gateway close
```

> 网关在本机只允许一个实例；如需重启请先执行 `nekoclaw gateway close`。

## Configuration

### 必填配置
```env
NEKOCLAW_MODEL=qwen-plus
OPENAI_API_KEY=your_key_here
```

### 可选配置
```env
NEKOCLAW_PROVIDER=dashscope
NEKOCLAW_GW_PORT=18789
NEKOCLAW_HOME=~/.nekoclaw
```

默认会话/记忆/网关运行数据统一写入 `~/.nekoclaw`（可用 `NEKOCLAW_HOME` 覆盖）。
若工作区存在旧目录 `./.nekoclaw`，CLI 启动时会自动合并到新的数据目录。

> 提示：复制 `.env.example` 开始配置

## Development

```bash
# 运行测试
python -m pytest -q

# 技能开发
skills/new-skill/{skill.yaml,SKILL.md,tools.py}
```

## FAQ

**Q: 如何复用会话？**  
A: 使用 `--session my-name` 参数

**Q: 技能系统如何工作？**  
A: 每个技能独立目录，命中时动态加载工具

## Skill Match: 局限与优化方向

### 当前局限性

- 自动匹配依赖一次 LLM 打分，结果受提示词和候选描述质量影响，稳定性一般。
- 目前是“单 skill 选择”，无法组合多个 skill 来完成复合任务。
- 没有显式置信度阈值，低质量匹配可能仍会被选中。
- 缺少历史反馈闭环，匹配结果不会基于成功率自动调优。
- 冷启动时只看当前用户输入，未充分利用会话上下文与用户偏好。

### 未来优化方向

- 引入两阶段匹配：规则预筛选（关键词/路径/命令）+ LLM 重排，降低误选率。
- 增加 `min_score` 与 `fallback` 策略，低置信度时退回“仅基础工具”模式。
- 支持多 skill 编排（主 skill + 辅助 skill），并定义冲突处理规则。
- 为 `skill.yaml` 增加领域标签与触发条件（`tags`/`domains`/`patterns`），提升可控性。
- 建立观测指标（命中率、误匹配率、任务成功率）并用于离线评估与提示词迭代。
- 引入用户反馈信号（确认/拒绝）作为在线学习数据，持续优化匹配策略。

## License

[MIT](LICENSE)
