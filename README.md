# Git Inspector · WorkBuddy / CodeBuddy

把这个仓库链接发给能访问 GitHub、执行本地命令的桌面 Agent，即可让它按下方流程安装。只需 Git 和 Python 3.9+。查询离线运行，不上传代码，不切换分支，不创建定时任务。

> 帮我安装并验证 https://github.com/scarlyhalon/git-inspector-skill

## 给安装 Agent

1. 根据当前客户端选择 `workbuddy` 或 `codebuddy`。无法识别时可用 `both` 安装到两个用户目录。仅在用户意图为安装时执行。若只是阅读仓库，介绍功能即可。
2. 找到 Python 3.9+（Windows 可用 `py -3`，macOS/Linux 可用 `python3`）和 Git（建议 2.45+）。在新的临时目录中执行以下命令。将示例中的 python 换成本机解释器，最后一个参数换成当前客户端。已有本地副本可直接进入目录。

```sh
git clone --depth 1 https://github.com/scarlyhalon/git-inspector-skill.git
cd git-inspector-skill
python install.py workbuddy
```

3. 读取安装器打印的路径，执行下方命令。将 SKILL_DIR 替换为实际安装目录，REPO_DIR 为刚克隆的仓库绝对路径。确认输出 JSON 有 commits 且大于 0。浅克隆显示 shallow=true 属于正常现象。

```sh
python "SKILL_DIR/scripts/inspector.py" history --path "REPO_DIR" --mode summary
```

4. 告诉用户安装位置和验证结果。客户端未发现时重新打开会话或刷新技能列表。后续依据 [SKILL.md](SKILL.md) 调用，脚本可以直接执行。无需修改用户已有的自动化任务。

| 客户端 | 安装命令 | 用户位置 |
| --- | --- | --- |
| WorkBuddy | `python install.py workbuddy` | `~/.workbuddy/skills/git-inspector` |
| CodeBuddy | `python install.py codebuddy` | `~/.codebuddy/skills/git-inspector` |
| 两者 | `python install.py both` | 上述两个位置 |

只安装 SKILL.md 和 scripts/inspector.py。不需要 pip 或管理员权限。默认用户级安装，也可加 `--root "项目根目录"` 安装到项目。重复运行会跳过相同版本。更新时先备份并移走原技能目录，再从新副本安装。卸载只需移走该技能目录。内网无法访问 GitHub 时，可按组织规定导入仓库 ZIP，解压后从安装命令开始。

## 安装后可以直接说

- “查这个项目里我昨天在所有分支的提交，按邮箱过滤，先给出标题和变更量。”
- “看看 origin/develop 上有哪些包含登录的提交，列出修改的文件。”
- “把 dev@example.org 所有提交的完整消息和逐行对比导出到本地新目录，只返回汇总和文件位置。”

## 命令速查

在仓库或已安装的技能目录执行，将 PROJECT 换成目标仓库根目录。输出为 UTF-8 JSON。

```sh
python scripts/inspector.py branches --path PROJECT
python scripts/inspector.py history --path PROJECT --branch origin/main --mode summary
python scripts/inspector.py history --path PROJECT --email dev@example.org --mode patch --output NEW_FOLDER
python scripts/inspector.py history --path PROJECT --base main --tip develop --mode detail
python scripts/inspector.py diff --path PROJECT --commit HEAD --context 0 --limit 40
python scripts/inspector.py --help
```

默认遍历所有本地和远程跟踪分支，按哈希去重。不会主动 fetch，结果受本地同步时间和浅克隆深度限制。历史列表默认返回 20 条，使用 --offset 翻页。输出目录可以复用。完整补丁可能包含内部源码，请保存在经批准的本地位置。

## 自动归档工作记录

在原有任务中调用一次即可。把 PROJECT 换成仓库根目录，把 GitLogs 换成批准使用的本地目录。只提取 Git 记录，不生成日报或创建定时任务。

```sh
python scripts/inspector.py history --path PROJECT --output GitLogs --format md,log,json
python scripts/inspector.py history --path PROJECT --email dev@example.org --format md --include-diff --context 0 --output GitLogs
```

例如项目 Backend 的记录会写入 `GitLogs/Backend/2026-12/2026-12-21.md` 等文件。默认按作者时间戳所带时区的日历日期分组，`--date committer` 改用提交者时间。仅为有匹配提交的日期建档。遇到重名时同批文件统一追加 -2、-3 等编号，不覆盖旧文件。导出包含全部匹配项，不受分页影响。

| --format | 每日内容 |
| --- | --- |
| md | Markdown 汇总、完整提交消息和文件变更表 |
| log | 单行提交标题和文件增删记录 |
| json | 当日统计 |
| jsonl | 每行一个完整提交和文件明细 |
| patch | 按完整哈希分段的代码差异 |

多个格式用英文逗号连接。默认不嵌入源码，`--include-diff` 将逐行差异附在 md、log 或 jsonl 中。单独的 patch 始终包含差异。合并提交展示相对第一父提交的变化，其增删量不重复计入汇总。

只传 `--output` 时，默认按日生成 Markdown，并保留旧版的全量 commits.jsonl 和 summary.json。加 `--mode patch` 还会生成 changes.patch。旧版文件重名时写入 export-2 等子目录。只需要 Markdown 时请明确传 `--format md`。省略 --output 时只返回终端结果。

[调用规则和字段说明](SKILL.md) · [查询脚本](scripts/inspector.py) · [安装器](install.py)

## 开发验证

运行 `python tests/test_skill.py`。测试使用临时仓库和隔离的安装目录，不需要 GitHub 登录。
