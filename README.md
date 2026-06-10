# 工业互联网传感器采集文件检查工具

`sensor-check` 是一款面向产线工程师的命令行工具，用于批量检查工业传感器采集的数据文件质量。支持扫描、验证、合并、报告和清理五大核心功能，帮助工程师快速定位采集质量问题。

## 功能特性

### 核心命令

| 命令 | 功能说明 |
|------|----------|
| `scan` | 目录扫描，发现传感器文件，按设备/产线/班次/日期过滤汇总 |
| `validate` | 数据质量验证：缺测点识别、重复检测、单位转换、阈值校验 |
| `merge` | 多文件合并：行拼接、透视对齐、宽表模式 |
| `report` | 生成数据质量报告：异常摘要、趋势分析、改进建议 |
| `clean` | 数据清理：去重、去空、去异常、删临时文件 |

### 关键能力

- ✅ **格式支持**: CSV, Excel (.xlsx/.xls), JSON, TXT
- ✅ **多维度过滤**: 设备号、传感器类型、产线、班次、时间范围
- ✅ **智能识别**: 自动识别时间戳列、数值列、设备列（支持中英文列名）
- ✅ **质量检测**: 缺失值/重复行/时间间隙/超阈值/异常值/类型错误
- ✅ **单位转换**: 温度、压力、长度、体积等常用单位自动换算
- ✅ **报告输出**: 纯文本 / Markdown / HTML / Excel / JSON 多种格式
- ✅ **进度显示**: 实时进度条，任务状态一目了然
- ✅ **离线可用**: 所有功能本地计算，无需网络连接

## 快速开始

### 安装

```bash
# 进入项目目录
cd 1015

# 安装依赖
pip install -e .
# 或者
pip install pandas numpy click tqdm pyyaml openpyxl
```

### 生成测试数据

```bash
python generate_test_data.py
```

将在 `test_data/` 目录下生成 13 个模拟传感器文件（涵盖 CSV/Excel/JSON 格式，包含故意注入的各类质量问题）。

### 验证安装

```bash
# 查看帮助
sensor-check --help
# 或者
python -m sensor_check --help
```

---

## 使用示例

### 1. 扫描文件 (scan)

```bash
# 扫描整个目录
sensor-check scan ./test_data

# 不递归，只看根目录
sensor-check scan ./test_data --no-recursive

# 按产线 + 班次过滤
sensor-check scan ./test_data -l LINE_A -S Shift1

# 按设备号过滤，加载详细信息并导出
sensor-check scan ./test_data -d TEMP001,PRES002 --details -o scan_result.csv --output-format csv
```

**常用参数**:
```
-d, --device-id     按设备号过滤 (逗号分隔)
-s, --sensor-type   按传感器类型过滤
-l, --line          按产线过滤
-S, --shift         按班次过滤
--start-date        起始日期 YYYY-MM-DD
--details           加载文件详细信息（较慢，获取行数、时间范围等）
```

---

### 2. 验证数据质量 (validate)

```bash
# 检查单个文件
sensor-check validate ./test_data/LINE_A_Shift1_TEMP001_temperature_20240610.csv

# 检查整个目录
sensor-check validate ./test_data

# 只检查 LINE_A 的温度传感器，输出报告
sensor-check validate ./test_data -l LINE_A -s temperature -r validation_report.json --output-format json

# 自动修复问题（去重、去空），修复后保存到新目录
sensor-check validate ./test_data --fix --output-dir ./fixed_data -r ./reports/validation_summary.md
```

**高级用法**:
```bash
# 截取指定时间范围 + 单位转换
sensor-check validate ./test_data \
    --start-time "2024-06-10 08:00:00" \
    --end-time "2024-06-10 09:00:00" \
    --convert-unit °F \
    -v

# 详细查看每个问题 (-vv 显示文件详情, -vvv 显示每个问题)
sensor-check validate ./test_data -d TEMP001 -vvv
```

---

### 3. 合并文件 (merge)

```bash
# 简单行拼接合并所有文件
sensor-check merge ./test_data ./merged/all_data.csv

# 按时间对齐的透视合并（适合对比多个传感器）
sensor-check merge ./test_data ./merged/pivot.xlsx --mode pivot

# 只合并 LINE_A Shift1 的数据
sensor-check merge ./test_data ./merged/line_a_shift1.csv -l LINE_A -S Shift1

# 合并前自动清理 + 统一单位
sensor-check merge ./test_data ./merged/clean_merged.csv \
    -s temperature \
    --convert-unit °F
```

**合并模式说明**:
- `concat` (默认): 简单按行追加，适合同类传感器批量归档
- `pivot`: 按时间戳对齐，每个传感器一列，适合横向对比
- `wide`: 宽表模式，保留全部列

---

### 4. 生成报告 (report)

```bash
# 生成完整的 Markdown 报告（推荐）
sensor-check report ./test_data ./reports/quality_report.md \
    --title "6月10日 A线数据质量报告" \
    -l LINE_A

# 生成 HTML 格式报告（浏览器直接打开，样式美观）
sensor-check report ./test_data ./reports/Shift2_report.html \
    -S Shift2 --type full

# 只生成异常摘要报告
sensor-check report ./test_data ./reports/anomalies_only.md --type anomaly

# 只生成趋势分析报告
sensor-check report ./test_data ./reports/trend_analysis.md --type trend

# 按设备号过滤并生成 Excel 报告
sensor-check report ./test_data ./reports/device_report.xlsx \
    -d TEMP001,PRES002
```

**报告章节构成**（完整报告）:
1. **概览** - 文件数、行数、问题统计
2. **数据质量总览** - 问题分布、完整度
3. **异常摘要** - Top 20 异常详情表格
4. **设备/传感器分析** - 各设备质量评级
5. **趋势分析** - 分段趋势识别（上升/下降/稳定/波动）
6. **统计详情** - 均值、标准差、采样率
7. **改进建议** - 针对性优化建议

---

### 5. 清理数据 (clean)

```bash
# 预演模式，先看会执行什么（推荐先运行！）
sensor-check clean ./test_data -o ./cleaned --dry-run

# 执行所有清理操作，输出到新目录
sensor-check clean ./test_data -o ./cleaned

# 只去重和去空
sensor-check clean ./test_data -o ./cleaned -a duplicates,invalid

# 按时间范围截取 + 数值范围过滤
sensor-check clean ./test_data -o ./cleaned \
    -a time_range,value_range \
    --start-time "2024-06-10 08:30:00" \
    --min-value 0 --max-value 100

# ⚠️ 原地修改（危险！请先备份）
sensor-check clean ./test_data --inplace
```

**可用清理操作**:
| 操作 | 说明 |
|------|------|
| `duplicates` | 移除重复行（基于时间戳或全列） |
| `invalid` | 移除无效行（空时间戳/空数值/非数值） |
| `empty_files` | 删除行数不足的空文件（默认 < 10 行） |
| `temp_files` | 删除临时文件（~$, .tmp, .bak 等） |
| `time_range` | 按时间范围截取 |
| `value_range` | 按数值范围过滤 |
| `threshold` | 按传感器类型的默认阈值过滤 |
| `outlier` | 移除极端异常值（Z-score > 5） |
| `all` | 执行以上全部操作 |

---

## 典型工作流程

```
            ┌─────────────┐
            │  原始数据   │
            └──────┬──────┘
                   │
            ┌──────▼──────┐
            │  scan 扫描  │ 发现文件、了解全貌
            └──────┬──────┘
                   │
            ┌──────▼──────┐
            │ validate 验 │ 发现质量问题
            └──────┬──────┘
                   │
       ┌───────────┼───────────┐
       │           │           │
┌──────▼─────┐ ┌──▼──────┐ ┌──▼────────┐
│ report 报  │ │ clean 清 │ │ merge 合  │
│ 告可视化   │ │ 理数据   │ │ 并归档    │
└────────────┘ └─────────┘ └───────────┘
```

### 场景 1：产线巡检

```bash
# 1. 快速了解昨天采集了多少数据
sensor-check scan ./20240610_data -l LINE_A --details

# 2. 检查是否有质量问题
sensor-check validate ./20240610_data -l LINE_A -r ./daily_report.json

# 3. 如果有问题，看详细报告
sensor-check report ./20240610_data ./reports/20240610.html -l LINE_A -S Shift1
```

### 场景 2：数据分析前预处理

```bash
# 1. 先看有什么问题
sensor-check validate ./raw_data --dry-run -v

# 2. 清理数据（去重去空去异常）
sensor-check clean ./raw_data -o ./analysis_ready -a all

# 3. 合并同类型传感器
sensor-check merge ./analysis_ready ./ready/temperature_all.csv -s temperature

# 4. 生成报告留档
sensor-check report ./analysis_ready ./reports/preprocess.md
```

---

## 配置文件

使用 YAML 或 JSON 自定义传感器阈值、采样间隔等：

```yaml
# config.yaml
sampling_interval: 1.0  # 期望采样间隔（秒）

thresholds:
  # 自定义传感器阈值
  temperature:
    min: 0
    max: 120
    unit: "°C"
    description: "自定义温度范围"
  my_custom_sensor:
    min: -100
    max: 500
    unit: "kPa"
```

使用：
```bash
sensor-check validate ./data -c config.yaml
```

## 支持的传感器类型与默认阈值

| 传感器类型 | 范围 | 单位 |
|-----------|------|------|
| temperature / temp | -40 ~ 150 | °C |
| pressure | 0 ~ 1000 | kPa |
| humidity | 0 ~ 100 | %RH |
| vibration | 0 ~ 50 | mm/s |
| current | 0 ~ 500 | A |
| voltage | 0 ~ 1000 | V |
| flow | 0 ~ 10000 | L/min |
| rpm | 0 ~ 20000 | RPM |
| force | 0 ~ 100000 | N |
| level | 0 ~ 100 | % |

## 支持的单位转换

- **温度**: °C ↔ °F
- **压力**: kPa ↔ bar ↔ MPa
- **长度**: mm ↔ cm
- **体积**: L ↔ m³

## 文件命名约定

工具会自动从文件名解析元数据，推荐命名格式：

```
{产线}_{班次}_{设备号}_{传感器类型}_{日期}.{扩展名}
```

示例:
```
LINE_A_Shift1_TEMP001_temperature_20240610.csv
LINE-B_SHIFT-2_PRES-002_20240610-160000.xlsx
```

如果不遵循此格式，工具会尝试从文件内容的 `device_id` / `sensor_id` 列识别。

## 退出码

| 退出码 | 含义 |
|--------|------|
| 0 | 成功执行 |
| 1 | 一般性错误 |
| 2 | 参数错误 |
| 130 | 用户中断 (Ctrl+C) |

## 环境变量

| 变量 | 说明 |
|------|------|
| `SENSOR_CHECK_DEBUG=1` | 出错时打印完整堆栈跟踪 |

## 常见问题

**Q: 中文列名识别不了？**  
A: 已内置常见中英文列名映射（时间戳/采集时间/数值/设备号等）。如果使用特殊列名，建议在报告中使用通用列名 `timestamp`, `value`, `device_id`。

**Q: Excel 文件打开失败？**  
A: 确保安装了 `openpyxl` (xlsx) 和可选 `xlrd` (xls, 已废弃，建议转 xlsx)。

**Q: 进度条显示乱码？**  
A: 请使用支持 UTF-8 的终端（Windows 推荐 Windows Terminal/PowerShell 7）。

## 项目结构

```
1015/
├── pyproject.toml              # 项目配置
├── generate_test_data.py       # 测试数据生成脚本
├── README.md                   # 本文档
└── sensor_check/
    ├── __init__.py
    ├── __main__.py             # python -m 入口
    ├── cli.py                  # CLI 主入口
    ├── config.py               # 配置管理、阈值、单位转换
    ├── file_io.py              # 文件读写、元数据提取
    ├── filters.py              # 过滤、时间截取
    ├── validator.py            # 数据验证逻辑
    ├── progress.py             # 进度条、日志
    └── commands/
        ├── __init__.py
        ├── scan_cmd.py         # scan 命令
        ├── validate_cmd.py     # validate 命令
        ├── merge_cmd.py        # merge 命令
        ├── report_cmd.py       # report 命令
        └── clean_cmd.py        # clean 命令
```

## License

MIT
