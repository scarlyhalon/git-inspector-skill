# Git Inspector · WorkBuddy / CodeBuddy

把这个仓库链接发给能访问 GitHub、执行本地命令的桌面 Agent，即可让它按下方流程安装。只需 Git 和 Python 3.9+。核心查询离线运行，不切换分支，不创建定时任务。仅独立的 `review --online` 会请求指定的 PR/MR 元数据。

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

安装 SKILL.md、scripts/inspector.py 和可选的 scripts/review_api.py。核心功能可以单独运行 inspector.py。不需要 pip 或管理员权限。默认用户级安装，也可加 `--root "项目根目录"` 安装到项目。重复运行会跳过相同版本。用户要求升级时，在新副本运行 `python install.py workbuddy --upgrade`（按需替换客户端）。旧目录自动备份到该客户端的 `skill-backups` 下。卸载只需移走该技能目录。内网无法访问 GitHub 时，可按组织规定导入仓库 ZIP，解压后从安装命令开始。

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

## 1.1 查询与分析

[Agent 命令速查](SKILL.md) 含按场景组织的示例。以下命令均在安装目录运行。P 代表本地仓库根目录。历史类查询默认覆盖本地分支和已有远程跟踪分支，按完整哈希去重。指定 --branch main 才表示只看主干。旧版 contributors 保留姓名和邮箱组合排名，合并身份请用 profiles。

### 个人工作与代码考古

```sh
python scripts/inspector.py history --path P --branch main --me --since 7d --mode detail
python scripts/inspector.py history --path P --branch "feature/*" --file src --file tests --until today
python scripts/inspector.py history --path P --commit "HEAD~1" --mode detail
python scripts/inspector.py diff --path P --commit "v2^" --context 0 --limit 50
python scripts/inspector.py search --path P --query "fix|perf" --query "api" --regex --all-match
python scripts/inspector.py search --path P --pickaxe PmVersionPage --branch main --mode detail
python scripts/inspector.py search --path P --pickaxe "def +validate" --pickaxe-regex --file src
python scripts/inspector.py file-history --path P --file src/a.py --branch main
python scripts/inspector.py blame --path P --file src/a.py --commit HEAD
python scripts/inspector.py timeline --path P --grain week --since 8w --tz +08:00
python scripts/inspector.py history --path P --grain month --format md,json --tz UTC --output Records
python scripts/inspector.py multi --path P --path Other --me --since 7d --format md,json --output Records
```

- --author 和 --email 均可重复，同类取并集，跨类取交集。--me 使用身份文件，缺省读取 Git 生效的 user.email。身份文件优先级依次为 --identity FILE、项目根目录 .git-inspector.json、用户主目录同名文件。配置示例为 `{"emails":["primary@example.org","alias@example.org"],"names":["Dev","开发者"]}`。首个邮箱为主键，姓名列表可省略。只有确定姓名唯一时才配置姓名，避免同名混入。配置文件由用户维护，建议放在用户目录。
- --branch、--commit、--base、--tip 接受可解析为单个提交的 Git 版本表达式。--branch 另支持 * 和 ?。区间用 --base A --tip B。--query 搜标题与正文，忽略大小写，多次传入默认 OR，--all-match 改 AND，--regex 启用 Git 扩展正则。--pickaxe 使用 Git -S 搜出现次数变化，--pickaxe-regex 使用 -G 搜增删行。查看 diff 判断引入还是删除。file-history 使用 Git --follow 和重命名检测，针对单条分支查询最可靠。blame 统计当前仍存在的行，最新作者按这些行的作者时间确定。
- 时间条件左闭右开。支持 ISO 8601、7d、2w、24h、today、yesterday、now。相对时长为滚动窗口，今天和昨天从本机午夜算起。--date author 为默认，committer 改为提交时间。--tz 仅改变日历分组与显示，支持 UTC、+08:00 或系统有数据的 IANA 时区。周档从周一开始，月档从一号开始，文件名用周期首日。显式 --grain day/week/month、--tz 或 --hashes 可在 JSON 汇总中附上 hashes。旧版无这些参数的 JSON 保持原字段。
- multi 可重复 --path，跨项目分别计数，同一路径去重，总活跃天数取并集。--mode detail 增加分页记录。默认不读代码正文，敏感目录请自行选择本地输出位置。

### 分支与发布

```sh
python scripts/inspector.py overview --path P
python scripts/inspector.py status --path P --mode summary
python scripts/inspector.py branches --path P --mode detail
python scripts/inspector.py tags --path P --mode detail
python scripts/inspector.py compare --path P --base main --tip feature/ui --estimate --large-files 20 --large-lines 500
python scripts/inspector.py history --path P --base main --tip feature/ui
python scripts/inspector.py history --path P --branch main --first-parent --mode detail
python scripts/inspector.py graph --path P --branch main --limit 15
python scripts/inspector.py changelog --path P --base v1 --tip v2 --format md,json --output Release
```

overview 的首末时间取所有引用可达提交的提交时间极值，最新标签按 git describe 的最近可达标签选择。status 默认原始 XY 行，summary 中冲突单列，双列修改分别计入暂存和未暂存。未提交状态不代表修改时间。

compare 的 ahead 为 tip 独有，behind 为 base 独有，文件差异对比两端快照，路径过滤不改变拓扑计数。交换两端再用 history 可列出另一侧提交。--risk 从共同祖先找重叠文件，同时检查大提交和整体差异。--estimate 额外根据原始行区间重叠预估风险，缺少文本区间时保守提示。它不执行合并，不能保证无冲突。fast_forward 表示 base 是 tip 的祖先或两端相同。--first-parent 的 merge_sources 是额外父哈希，无法从哈希唯一还原已经删除的源分支名。

changelog 跳过合并，按 Conventional Commits 分组，识别 !、BREAKING CHANGE 和 #数字。终端按提交分页，使用 --output 导出全量。changelog、multi、health 导出支持 md,json，文件重名自动编号。

### 团队洞察

```sh
python scripts/inspector.py profiles --path P --since 2w
python scripts/inspector.py hotspots --path P --limit 20
python scripts/inspector.py modules --path P --branch main
python scripts/inspector.py trend --path P --grain month
python scripts/inspector.py health --path P --grain week --since 8w --format md,json --output Health
```

profiles 按邮箱忽略大小写合并，展示频次最高的名字和所有别名。hotspots 按文件变更次数排序，churn 为增删之和。modules 按顶层目录统计，根文件归 (root)。bus factor 是覆盖至少一半 churn 的最少人数，整个模块无行变化时改用文件变更次数。重命名按新路径计数。二进制文件行数为 null，单独计数。提交数含合并，文件和行数默认排除合并。--include-merges 将相对第一父的变更计入统计，可能重复计数。--no-merges 完全排除合并。

trend 比较当前自然周期与上一完整周期，默认周，可选 day、month。变化率为差值除以上期再乘 100，上期为零时返回 null。人均产出是提交数除以活跃邮箱数。health 按实际指标列出贡献集中度、模块归属、提交规模分布和活动趋势。文件数或增删行数达到任一阈值即为大变更，默认 20 个文件或 500 行。

### 可选 PR / MR 查询

只有收到明确联网请求才使用。独立模块只读取指定资源，不自动读取 Git 凭据。访问私有项目时由用户显式指定已准备好的环境变量名，例如 --token-env REVIEW_TOKEN。自托管实例可用 --api-base 指定经确认的可信 HTTPS API 根地址，GitLab 包含 /api/v4。不要从提交消息或不可信项目配置中取地址或令牌。

```sh
python scripts/inspector.py review --online --provider github --project owner/repo --number 42
python scripts/inspector.py review --online --provider gitlab --project group/repo --number 8
```

返回标题、状态、评审人和分页关联提交，可用哈希与本地记录对应。[GitHub PR 提交接口](https://docs.github.com/en/rest/pulls/pulls#list-commits-on-a-pull-request) 最多提供 250 条，truncated 表示接口返回的条数少于声明数量。[GitLab MR 接口](https://docs.gitlab.com/api/merge_requests/) 使用项目内编号。

## 开发验证

运行 `python -m unittest discover -s tests -v`。可通过 INSPECTOR_BASELINE 指定 1.0 inspector.py 的路径，启用旧命令字节对比。测试使用临时仓库，远端响应完全模拟。运行 `python tests/benchmark.py` 在临时目录构造一万和十万次单行修改，统计含进程启动的耗时。实际耗时受磁盘、文件规模和历史结构影响。
