# Yukin© WorkBuddy 积分+派猫猫旅行助手（本机版 & 云助手版）

> 每日 100 分签到（Buddy 加油站）+ 派猫猫旅行自动闭环：猫猫回来自动接回领奖，额度允许时再次派出多领积分。
> 本仓库是这两个 Skill 的官方开源发布渠道，**不再依赖 SkillHub**，可直接从 GitHub 获取与更新。
>
> skills.sh 专门站主页：<https://www.skills.sh/ai-yukin/workbuddy-points>

## 两个 Skill 怎么选

| Skill | 目录 | 当前版本 | 适用场景 | 凭证存放位置 |
|---|---|---|---|---|
| Yukin©开机领WorkBuddy积分+派猫猫旅行-本机助手 | [`skills/workbuddy-points-local`](skills/workbuddy-points-local) | `2.0.0` | 电脑每天开机即可；即使不开 WorkBuddy 也能自动签到、派猫接猫、桌面弹窗播报 | 你自己电脑里本 Skill 独立的私有凭据文件 |
| Yukin©关机领WorkBuddy积分+派猫猫旅行-云助手 | [`skills/workbuddy-points-cloud`](skills/workbuddy-points-cloud) | `1.3.7` | 电脑关机、WorkBuddy 没开也能跑；执行在飞书云端工作流，本机零负担 | 你自己的飞书多维表格 |

两者互不冲突，也可以只装其中一个。

## 一键下载（免 git）

- **本机助手 v2.0.0**：[下载 workbuddy-points-local-2.0.0.zip](https://github.com/ai-yukin/workbuddy-points/releases/download/local-v2.0.0/workbuddy-points-local-2.0.0.zip)
- **云助手 v1.3.7**：[下载 workbuddy-points-cloud-1.3.7.zip](https://github.com/ai-yukin/workbuddy-points/releases/download/cloud-v1.3.7/workbuddy-points-cloud-1.3.7.zip)

解压后里面就是带 `SKILL.md` 的完整文件夹，放进 `C:\Users\<你的用户名>\.workbuddy\skills\<同名子目录>\` 即可（注意目录名与 `SKILL.md` 里的 `name` 保持一致，如 `workbuddy-points-local`）。

## 安装方法

### 方式一：WorkBuddy 直接安装（推荐）

把对应 Skill 的整个文件夹（含 `SKILL.md` 和 `scripts/`）放到 WorkBuddy 的用户技能目录：

- **本机助手**：放到 `C:\Users\<你的用户名>\.workbuddy\skills\workbuddy-points-local\`
- **云助手**：放到 `C:\Users\<你的用户名>\.workbuddy\skills\workbuddy-points-cloud\`

用 `git` 一键拉取并复制（Git Bash 示例，路径按你的用户名调整）：

```bash
git clone https://github.com/ai-yukin/workbuddy-points.git
mkdir -p ~/.workbuddy/skills
cp -r workbuddy-points/skills/workbuddy-points-local ~/.workbuddy/skills/
cp -r workbuddy-points/skills/workbuddy-points-cloud ~/.workbuddy/skills/
```

放好后新开一个对话，说「帮我设置开机自动签到领积分」或「帮我设置飞书云端自动领积分」即可按引导完成配置。

也可以直接在 GitHub 网页进入对应目录，点击下载或将仓库 ZIP 下载后解压，把 `skills/` 下对应的子文件夹复制到 `.workbuddy/skills/`。

### 方式二：使用 skills CLI（兼容 WorkBuddy / Claude Code / Cursor / Codex 等）

```bash
# 安装仓库内全部 Skill（交互选择目标 Agent）
npx -y skills add ai-yukin/workbuddy-points

# 只安装其中一个
npx -y skills add ai-yukin/workbuddy-points --skill workbuddy-points-local
npx -y skills add ai-yukin/workbuddy-points --skill workbuddy-points-cloud
```

## 更新方法

- 本机助手：重新从本仓库下载或 `git pull` 后，用新版 `skills/workbuddy-points-local/` 覆盖旧的技能目录（已保存的私有凭据文件不在技能目录内，不会被覆盖）。
- 云助手：若只是文档更新，重新安装 Skill 目录即可；若后续涉及云端工作流脚本变更，会在 Release 说明中注明是否需要同步更新飞书侧脚本。

## 隐私与合规说明

- 本 Skill 不经过任何第三方服务器：本机版令牌只存在你自己电脑，云助手令牌只存在你自己的飞书表格里。
- 代码开源透明，`scripts/` 目录内全部脚本可直接审阅；仅请求签到状态、签到、猫猫旅行状态/派出/领奖及令牌刷新等必要接口。
- 平台对自动化操作设有相关使用条款，是否使用及使用频率请自行评估并遵守平台规则，风险自负。

## 版权与许可

© Yukin（GitHub: [@ai-yukin](https://github.com/ai-yukin)）

本仓库内容基于 [MIT-0](LICENSE) 许可开源（保留署名）。
