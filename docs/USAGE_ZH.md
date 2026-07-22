# Econ Research OS 中文使用说明

## 项目边界

EconOS 只处理两条链路：Stata 实证和证据约束写作。理论模型在正式实证表格稳定后交给 Opus 4.6，本项目只负责出站证据包、返回结构校验和审核状态，不替 Opus 创造公式。

## 初始化

```bash
git clone https://github.com/lican1213/Econ-Research-Operating-System.git
cd Econ-Research-Operating-System
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
econos init workspaces/my-paper
```

先填写：

- `research.toml`
- `artifacts/research/research-frame.md`
- `artifacts/research/data-readiness.toml`
- `artifacts/research/identification-card.toml`
- `artifacts/research/robustness-plan.toml`
- `artifacts/research/mechanism-map.toml`
- `artifacts/research/paper-spine.toml`

研究问题必须由用户给定或确认。EconOS 不自行发明选题。

## 每次只选择一个任务路由

查看路由：

```bash
econos routes
```

普通实证任务：

```bash
econos route workspaces/my-paper empirical-ordinary
econos route-check workspaces/my-paper
```

把下面的要求交给 Codex：

```text
读取 workspaces/my-paper/artifacts/system/active-route.md，只使用其中允许的上下文完成当前任务。不要加载其他 route、vendor 或完整 ARS。先读取现有 do-file、研究卡片和结果，再执行修改与验证。
```

`econos route` 会通过代码白名单选择并物化一个路由，但不能阻止拥有文件系统权限的模型主动读取其他文件。它提供的是可审计路由，不是假装存在的模型沙箱。

## 实证工作的三种模式

### 开放探索

```bash
econos route workspaces/my-paper empirical-discovery
```

用于数据诊断、替代度量思考、机制探查和开放比较。全部代码与日志进入 `explorations/`，结果只能标记为 `exploratory` 或 `candidate`，不能进入论文主张、正式三线表或 Opus 包。

### 普通正式实证

```bash
econos route workspaces/my-paper empirical-ordinary
```

用于清洗、构造、基准回归、与识别威胁对应的稳健性、机制证据、异质性和三线表。只加载 xianzhu 的前置边界，不自动进入完整规格搜索。

### 显式规格搜索

```bash
econos route workspaces/my-paper empirical-spec-search
```

只有用户明确要求比较变量口径、变换、样本或估计方法时使用。先冻结 `spec-search-plan.toml`，再运行候选集合。所有成功、失败和报错规格写入 `spec-search.csv`，不得根据中途 p 值增加候选。

## 正式 Stata 结果

正式代码只能从 `dofiles/00_master.do` 到编号阶段运行。探索代码不得被 master 调用。
master 引用的每个 stage 必须在运行前已经存在并通过静态审计；不要在 Stata
运行中生成、替换或改写正式 do-file。初始化模板已经为四个编号阶段提供可替换的
占位 do-file。

```bash
econos run-pipeline workspaces/my-paper
```

成功运行后生成：

```text
artifacts/empirical/results.csv
artifacts/empirical/results.manifest.json
```

manifest 绑定本次运行的研究问题、数据准备契约、识别卡、结果台账、master、
被调用 do-file、fresh log、Stata 命令和数据未改写状态。运行中若正式代码或上述
研究契约发生变化，系统拒绝封印；运行后修改任一正式数字、契约、do-file 或
source log，严格验证、写作、表格和 Opus 打包都会失败。

这属于运行后防篡改，不是统计真实性证明。模型仍可能编写错误的 do-file，最终识别设计和经济学解释必须由研究者复核。

## 三线表

```bash
econos validate workspaces/my-paper --strict
econos render-tables workspaces/my-paper
```

DOCX、LaTeX 和产物 manifest 从 sealed `results.csv` 确定性生成。星号、样本量、固定效应和表注不得手填。PDF 只用于版面预览。输出目录必须位于项目的 `output/` 下。

## 交给 Opus 4.6

```bash
econos package-theory workspaces/my-paper
```

把以下四个文件交给 Opus：

```text
handoff/opus_theory_brief.md
handoff/opus_evidence.json
handoff/opus_return_contract.json
handoff/opus_return_instructions.md
```

交接包只能生成在项目的 `handoff/` 目录或其子目录内。

要求 Opus 返回：

1. 按 `opus_return_contract.json` 填写的 JSON；
2. 单独的理论分析与假说 Markdown。

不要让 Opus 修改 `evidence_sha256`，不要允许它引用 evidence 中不存在的 result ID。

## 导入和审核 Opus 返回

```bash
econos import-theory workspaces/my-paper \
  path/to/opus-return.json \
  path/to/theory-and-hypotheses.md
```

导入门槛检查假设、均衡推导、预测、实证映射、旧证据包和虚构 result ID。通过后状态是 `imported_unreviewed`，不能直接标记论文完成。

完成独立方法审核后记录批准：

```bash
econos approve-theory workspaces/my-paper \
  --reviewer "审核者或审核轮次" \
  --review-note "已核对基准模型、假设、推导、预测与实证结果映射。"
```

批准只是明确记录审核决定，不认证审核者身份，也不自动证明理论正确。随后把理论章节整合进论文，并将 paper spine 中对应章节改为 `complete`。

## 写作

分节写作示例：

```bash
econos route workspaces/my-paper writing-section-draft
```

交给 Codex：

```text
只修改我指定的小节。读取 active-route、该小节的 paper-spine 条目、claims.jsonl、正式 result ID、identification-card 和已核验引用。证据充分时直接表达；提示性证据最多一个限定词；无支持主张不写；不显著结果直接说明未发现统计支持。
```

检查稿件：

```bash
econos lint-writing workspaces/my-paper/manuscript/draft.md \
  --project workspaces/my-paper
```

每个小节句首列举型结构词最多三个，同一句不得叠加两个以上弱化表达。因果措辞必须得到 identification card 和正式结果共同支持。

## 独立审稿闭环

```bash
econos route workspaces/my-paper writing-reviewer
```

审稿问题写入 `artifacts/writing/review-findings.jsonl`，严重性为 `blocking`、`bounded` 或 `optional`。每项必须保留处理状态和理由。审稿攻击不得自动塞入正文；只有真实方法缺陷、证据越界或必要范围边界才触发修改。

正式完成前：

```bash
econos route workspaces/my-paper writing-submission-check
econos validate workspaces/my-paper --strict
```

只要存在未解决的 blocking finding、未批准理论、未核验引用、篡改后的结果、越界因果措辞或写作硬约束失败，项目就不能标记为完成。

## 尚未被证明的结论

工程测试只能证明上述门槛按设计工作，不能证明 EconOS 一定优于旧 Skill 流程。`evals/` 冻结了 Sol/Terra 的旧、新流程配对任务；必须填入真实输出并进行盲评后，才能判断是否真正释放了 5.6 的推理能力。
