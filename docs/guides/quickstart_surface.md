# 地面业务命令 adsb surface

在仓库根目录用 PowerShell 执行。先确认配置指向预期数据库和机场图，数据库已应用[当前表结构](../../sql/schema/create_core_tables.sql)。首次匹配和路径入库见[路径匹配指南](quickstart_matching.md)。

```powershell
.venv\Scripts\adsb.exe surface --help
.venv\Scripts\adsb.exe surface status
```

`status` 只读当前图的构建登记。`available=false` 表示没有该图记录。存在记录时，核对机场、构建时间、算法与配置、`stale`、`stale_reason` 和 `inference_released`。命令成功退出不代表数据新鲜或已发布。

## 预览与重建

四个构建命令默认预览，加 `--write` 才写数据库。`--timings` 将分段计时输出到标准错误，标准输出保留 JSON。`turnaround`、`reference`、`infer` 可指定 `--airport`，默认北京首都。`timing` 固定北京首都。

| 命令 | 用途与常用选项 |
|---|---|
| `turnaround` | 单独预筛，检查配对和共轨。写入时重建本场配对 |
| `timing` | 计算[六时刻](../surface-enrichment/timing.md)。`--models` 启用模型，`--include-fast` 纳入符合条件的软删高速点，`--no-provider` 关闭默认启用的报送回退 |
| `reference` | 重建参考库。可用 `--stand-aprons PATH` 指定机坪表，`--ratio` 默认 0.8，`--max-tail-edges` 默认不限 |
| `infer` | 生成离线推断。`--stand-aprons PATH` 与 `--no-stand-aprons` 互斥。显式禁用传空映射，未指定时优先图内映射，北京首都按需回退默认 CSV |

### 追踪单班

将 12345 换成实际主键。可重复传入 `--flight-pk`，重复值自动去重。追踪只记录显式指定的航班，局部写入会联动新旧过站对侧。训练仍使用本场符合条件的样本。

```powershell
.venv\Scripts\adsb.exe surface timing --models --include-fast --flight-pk 12345 --trace
```

### 北京首都全量重建

以下命令会替换当前结果。确认已有匹配和正式路径绑定，记录图版本、输入范围与参数。逐条运行，上一步成功后再继续。

```powershell
.venv\Scripts\adsb.exe surface timing --screen-first --models --include-fast --write --timings
.venv\Scripts\adsb.exe surface reference --write --timings
.venv\Scripts\adsb.exe surface infer --write --timings
.venv\Scripts\adsb.exe surface status
```

`--screen-first` 仅支持全量写入，不能与 `--flight-pk` 同用。预筛和时刻在同一事务内执行，任一步失败则一起回滚。参考库和推断各自提交，后一步失败不会撤销前一步。联合运行的预筛总耗时已包含子项，比较总耗时不要重复累加。

## 只读诊断与单笔恢复

```powershell
.venv\Scripts\adsb.exe surface audit turnaround --airport 北京首都 --clusters --replay --review-list
.venv\Scripts\adsb.exe surface audit runway --airport 北京首都 --replay 10
.venv\Scripts\adsb.exe surface audit timing --stride 1
.venv\Scripts\adsb.exe surface recover --help
```

- 过站审计的 `--replay` 是开关，`--review-list` 依赖它。跑道审计的 `--replay` 是每个方向的样本数，默认 0。两者均须提供机场。时刻诊断固定北京首都，`--stride` 指定抽样步长。
- `recover` 每次复核一班一个字段。提供 `--flight-pk`、`--graph-id`、带时区的 ISO 8601 `--updated-at`、`--field`（`stand` 或 `runway`）和 `--value`。机场默认北京首都。先预览并核对输出等级。只有经批准才加 `--write`，通过图与版本核验、重匹配和质检后原子写回，保留修订记录。

## 评估与发布

`.venv\Scripts\adsb.exe surface evaluate` 只读数据库，但会写入或覆盖 `docs/surface-enrichment/phase-c3-holdout.json`。需要保留旧报告时先备份。评估按过站分组留出，模拟抽稀、中段缺口、机位端缺失和跑道端缺失。评估真值筛选仅用于验证，详见 [C3 档案](../surface-enrichment/archive/phase-c3.md)。

重建参考库会清除旧发布登记，推断重建后保持未发布。`adsb surface` 不提供发布命令。正式留出评估、全量重建、资源占用与工作台可见范围需针对实际图和数据单独核实。区分算法产出、可发布候选和工作台实际展示，不能把过期结果当作当前结论，也不能将推断结果回填为实测匹配。发布和 OD 正式写回各自授权。
