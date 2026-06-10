"""report 命令 - 异常摘要生成、趋势文本报告."""
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field
import os
import json
from datetime import datetime

import click
import pandas as pd
import numpy as np

from ..config import AppConfig
from ..file_io import (
    scan_directory, load_sensor_file, SensorFile, SensorData
)
from ..filters import (
    filter_by_device, filter_by_sensor_type, filter_by_line,
    filter_by_shift, filter_by_date_range, trim_time_range
)
from ..validator import DataValidator, ValidationResult
from ..progress import ProgressBar, TaskLogger


@dataclass
class TrendSegment:
    """趋势段."""
    start_time: str
    end_time: str
    direction: str  # rising, falling, stable, fluctuating
    change_pct: float
    start_value: float
    end_value: float
    duration_minutes: float


@dataclass
class ReportSection:
    """报告段落."""
    title: str
    content: str
    level: int = 2  # 1=H1, 2=H2, 3=H3


@dataclass
class ReportResult:
    """报告生成结果."""
    output_path: str = ""
    title: str = "传感器数据质量报告"
    line: str = ""
    shift: str = ""
    generated_at: str = ""
    sections: List[ReportSection] = field(default_factory=list)
    file_count: int = 0
    total_rows: int = 0
    total_issues: int = 0
    device_summaries: List[Dict[str, Any]] = field(default_factory=list)
    anomalies: List[Dict[str, Any]] = field(default_factory=list)
    statistics: Dict[str, Any] = field(default_factory=dict)


def report_command(
    source: str,
    output: str,
    recursive: bool = True,
    title: Optional[str] = None,
    line: Optional[str] = None,
    shift: Optional[str] = None,
    device_id: Optional[str] = None,
    sensor_type: Optional[str] = None,
    start_time: Optional[str] = None,
    end_time: Optional[str] = None,
    report_type: str = "full",
    config_path: Optional[str] = None,
    quiet: bool = False,
    verbosity: int = 1
) -> ReportResult:
    """生成传感器数据报告."""
    logger = TaskLogger(0 if quiet else verbosity)
    config = AppConfig.load(config_path)
    validator = DataValidator(config)

    result = ReportResult(
        output_path=output,
        title=title or "传感器数据质量报告",
        line=line or "",
        shift=shift or "",
        generated_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    )

    # 1. 获取文件列表
    if os.path.isfile(source):
        files = [_file_to_sensorfile(source)]
    elif os.path.isdir(source):
        files = scan_directory(source, config, recursive=recursive)
        from ..filters import (
            filter_by_device, filter_by_sensor_type, filter_by_line,
            filter_by_shift, filter_by_date_range
        )
        if device_id:
            files = filter_by_device(files, device_id)
        if sensor_type:
            files = filter_by_sensor_type(files, sensor_type)
        if line:
            files = filter_by_line(files, line)
        if shift:
            files = filter_by_shift(files, shift)
    else:
        logger.error(f"路径不存在: {source}")
        raise click.BadParameter(f"路径不存在: {source}")

    result.file_count = len(files)
    if len(files) == 0:
        logger.warning("未找到任何数据文件")
        return result

    logger.info(f"分析 {len(files)} 个文件以生成报告...")

    # 2. 验证并收集数据
    all_results: List[ValidationResult] = []
    all_data: List[SensorData] = []

    with ProgressBar(len(files), "分析数据", "文件", quiet=quiet) as pb:
        for sf in files:
            try:
                data = load_sensor_file(sf.path, config)
                if data is None:
                    pb.update(1, "加载失败")
                    continue

                if start_time or end_time:
                    data = trim_time_range(data, start_time, end_time)

                val_result = validator.validate(data)
                val_result.device_id = data.device_id or sf.device_id or ""
                val_result.sensor_type = data.sensor_type or sf.sensor_type or ""

                all_results.append(val_result)
                all_data.append(data)
                result.total_rows += val_result.total_rows
                result.total_issues += val_result.total_issues
                pb.update(1, f"{val_result.total_issues}问题")
            except Exception as e:
                logger.error(f"{sf.filename}: 分析失败 - {e}")
                pb.update(1, "异常")

    if len(all_results) == 0:
        logger.error("没有可分析的数据")
        return result

    # 3. 构建报告内容
    logger.info("正在构建报告...")

    # 封面/标题区
    _add_overview_section(result, all_results, line, shift)

    # 质量总览
    _add_quality_overview(result, all_results)

    # 异常摘要
    if report_type in ('full', 'anomaly'):
        _add_anomaly_summary(result, all_results)

    # 设备/传感器分析
    _add_device_analysis(result, all_results, all_data)

    # 趋势分析
    if report_type in ('full', 'trend'):
        _add_trend_analysis(result, all_data, config)

    # 统计详情
    if report_type == 'full':
        _add_statistics_section(result, all_results)

    # 建议
    _add_recommendations(result)

    # 4. 生成输出文件
    os.makedirs(os.path.dirname(os.path.abspath(output)), exist_ok=True)
    _write_report(result, output, report_type, logger)

    logger.success(f"报告已生成: {output}")
    logger.info(f"  包含 {len(result.sections)} 个章节, 发现 {result.total_issues} 个问题")

    return result


def _add_overview_section(result: ReportResult, results: List[ValidationResult],
                          line: str, shift: str):
    """添加概览部分."""
    lines = []
    lines.append(f"报告生成时间: {result.generated_at}")
    if line:
        lines.append(f"产线: {line}")
    if shift:
        lines.append(f"班次: {shift}")
    lines.append("")
    lines.append(f"本次分析涵盖 {len(results)} 个数据文件，共 {result.total_rows:,} 条采集记录。")

    files_with_errors = sum(1 for r in results if r.has_errors)
    files_with_warnings = sum(1 for r in results if r.has_warnings and not r.has_errors)
    clean_files = sum(1 for r in results if not r.has_errors and not r.has_warnings)

    lines.append(f"- 无问题文件: {clean_files} 个 ({clean_files/len(results)*100:.1f}%)")
    lines.append(f"- 存在警告: {files_with_warnings} 个 ({files_with_warnings/len(results)*100:.1f}%)")
    lines.append(f"- 存在错误: {files_with_errors} 个 ({files_with_errors/len(results)*100:.1f}%)")
    lines.append(f"- 问题总数: {result.total_issues:,} 处")

    result.sections.append(ReportSection(
        title="概览",
        content="\n".join(lines),
        level=2
    ))


def _add_quality_overview(result: ReportResult, results: List[ValidationResult]):
    """添加质量总览."""
    lines = []

    # 问题类型分布
    type_counts: Dict[str, int] = {}
    severity_counts: Dict[str, int] = {}
    for r in results:
        for issue in r.issues:
            type_counts[issue.type] = type_counts.get(issue.type, 0) + issue.count
            severity_counts[issue.severity] = severity_counts.get(issue.severity, 0) + issue.count

    lines.append("问题类型分布:")
    type_names = {
        "missing": "缺失值",
        "duplicate": "重复数据",
        "time_gap": "时间间隙/缺测点",
        "out_of_range": "数值超阈值",
        "outlier": "极端异常值",
        "invalid_type": "数据类型错误",
        "structure": "结构问题",
    }
    for t, c in sorted(type_counts.items(), key=lambda x: -x[1]):
        lines.append(f"  - {type_names.get(t, t)}: {c:,} 处")

    lines.append("")
    lines.append("严重程度分布:")
    sev_names = {"error": "错误", "warning": "警告", "info": "提示"}
    for s, c in sorted(severity_counts.items()):
        lines.append(f"  - {sev_names.get(s, s)}: {c:,} 处")

    # 完整度统计
    completeness_list = [r.summary()['completeness'] for r in results if r.total_rows > 0]
    if completeness_list:
        lines.append("")
        lines.append(f"数据完整度:")
        lines.append(f"  - 平均: {np.mean(completeness_list):.2f}%")
        lines.append(f"  - 最低: {np.min(completeness_list):.2f}%")
        lines.append(f"  - 最高: {np.max(completeness_list):.2f}%")

    result.sections.append(ReportSection(
        title="数据质量总览",
        content="\n".join(lines),
        level=2
    ))


def _add_anomaly_summary(result: ReportResult, results: List[ValidationResult]):
    """添加异常摘要."""
    lines = []
    anomalies = []

    for r in results:
        name = os.path.basename(r.file_path)
        for issue in r.issues:
            if issue.severity in ('error', 'warning') and issue.count > 0:
                type_name = {
                    "missing": "缺失值",
                    "duplicate": "重复数据",
                    "time_gap": "时间间隙",
                    "out_of_range": "超阈值",
                    "outlier": "异常值",
                    "invalid_type": "类型错误",
                }.get(issue.type, issue.type)

                details = ""
                if issue.type == "time_gap" and issue.details.get("gaps"):
                    gaps = issue.details["gaps"][:3]
                    details = f" (最大间隙: {issue.details.get('max_gap_seconds', 0):.0f}秒)"
                elif issue.type == "out_of_range" and issue.details.get("cases"):
                    cases = issue.details["cases"]
                    details_list = [f"{c['direction']}于{c['threshold']}({c['count']}处)" for c in cases]
                    details = f" ({', '.join(details_list)})"

                anomalies.append({
                    "file": name,
                    "device_id": r.device_id,
                    "sensor_type": r.sensor_type,
                    "type": type_name,
                    "severity": issue.severity,
                    "count": issue.count,
                    "details": details
                })

    if not anomalies:
        lines.append("未发现显著异常。")
    else:
        lines.append(f"共发现 {len(anomalies)} 项异常情况 (显示前20项):")
        lines.append("")
        lines.append(f"{'序号':<4} {'文件':<25} {'设备':<12} {'类型':<10} {'严重度':<6} {'数量':>6} 详情")
        lines.append("-" * 90)
        for i, a in enumerate(anomalies[:20], 1):
            sev_mark = "!!!" if a["severity"] == "error" else ("!" if a["severity"] == "warning" else "i")
            lines.append(
                f"{i:<4} {a['file'][:24]:<25} {a['device_id'][:11]:<12} "
                f"{a['type']:<10} {sev_mark:<6} {a['count']:>6,} {a['details']}"
            )
        result.anomalies = anomalies

    result.sections.append(ReportSection(
        title="异常摘要",
        content="\n".join(lines),
        level=2
    ))


def _add_device_analysis(result: ReportResult, results: List[ValidationResult],
                         data_list: List[SensorData]):
    """添加设备分析."""
    # 按设备/传感器分组
    device_map: Dict[str, List[ValidationResult]] = {}
    for r in results:
        key = r.device_id or (r.sensor_type or "未知")
        device_map.setdefault(key, []).append(r)

    lines = []
    lines.append(f"共分析 {len(device_map)} 个设备/传感器:")
    lines.append("")

    summaries = []
    for key, dev_results in sorted(device_map.items()):
        total_rows = sum(r.total_rows for r in dev_results)
        total_issues = sum(r.total_issues for r in dev_results)
        has_errors = any(r.has_errors for r in dev_results)
        has_warnings = any(r.has_warnings for r in dev_results)

        completeness_list = [r.summary()['completeness'] for r in dev_results if r.total_rows > 0]
        avg_completeness = np.mean(completeness_list) if completeness_list else 0

        status = "✓" if not has_errors and not has_warnings else ("⚠" if has_warnings and not has_errors else "✗")

        lines.append(
            f"{status} {key:<20} 文件:{len(dev_results):>3}  "
            f"行数:{total_rows:>8,}  "
            f"问题:{total_issues:>6,}  "
            f"完整度:{avg_completeness:>5.1f}%"
        )

        summaries.append({
            "device": key,
            "files": len(dev_results),
            "rows": total_rows,
            "issues": total_issues,
            "completeness": round(avg_completeness, 2),
            "has_errors": has_errors,
            "has_warnings": has_warnings
        })

    result.device_summaries = summaries
    result.sections.append(ReportSection(
        title="设备/传感器分析",
        content="\n".join(lines),
        level=2
    ))


def _add_trend_analysis(result: ReportResult, data_list: List[SensorData], config: AppConfig):
    """添加趋势分析."""
    lines = []

    trends_found = 0
    for data in data_list[:10]:  # 最多分析10个数据集
        if not data.time_column or not data.value_column:
            continue
        if data.row_count < 10:
            continue

        df = data.df.copy()
        df[data.time_column] = pd.to_datetime(df[data.time_column])
        df[data.value_column] = pd.to_numeric(df[data.value_column], errors='coerce')
        df = df.dropna(subset=[data.time_column, data.value_column])
        if len(df) < 10:
            continue

        df = df.sort_values(data.time_column)

        # 分段分析趋势
        values = df[data.value_column].values
        times = df[data.time_column].values
        n = len(values)
        segments = min(5, max(3, n // 50))
        seg_size = n // segments

        label = data.device_id or data.sensor_type or os.path.basename(data.file_path)
        lines.append(f"\n[{label}] 趋势分析 ({n} 个数据点):")

        for i in range(segments):
            start = i * seg_size
            end = n if i == segments - 1 else (i + 1) * seg_size
            seg_vals = values[start:end]

            if len(seg_vals) < 2:
                continue

            start_val = seg_vals[0]
            end_val = seg_vals[-1]
            change_pct = ((end_val - start_val) / abs(start_val) * 100) if start_val != 0 else 0
            std_ratio = np.std(seg_vals) / (abs(np.mean(seg_vals)) + 1e-10)

            if change_pct > 5 and std_ratio < 0.1:
                direction = "↑持续上升"
            elif change_pct < -5 and std_ratio < 0.1:
                direction = "↓持续下降"
            elif std_ratio > 0.2:
                direction = "~波动剧烈"
            elif abs(change_pct) < 2:
                direction = "→基本稳定"
            else:
                direction = "↕小幅变化"

            start_time_str = pd.Timestamp(times[start]).strftime("%H:%M:%S")
            end_time_str = pd.Timestamp(times[end - 1]).strftime("%H:%M:%S")
            lines.append(
                f"  {start_time_str} - {end_time_str}: "
                f"{direction}  "
                f"{start_val:.2f} → {end_val:.2f} "
                f"({change_pct:+.1f}%)  "
                f"σ={np.std(seg_vals):.3f}"
            )
            trends_found += 1

    if trends_found == 0:
        lines.append("数据量不足，无法进行趋势分析。")
    else:
        lines.append(f"\n共完成 {trends_found} 个趋势段分析。")

    result.sections.append(ReportSection(
        title="趋势分析",
        content="\n".join(lines),
        level=2
    ))


def _add_statistics_section(result: ReportResult, results: List[ValidationResult]):
    """添加统计详情."""
    lines = []

    all_stats = []
    for r in results:
        if r.statistics:
            s = r.statistics.copy()
            s['file'] = os.path.basename(r.file_path)
            s['device_id'] = r.device_id
            s['sensor_type'] = r.sensor_type
            all_stats.append(s)

    if not all_stats:
        lines.append("暂无统计数据。")
    else:
        lines.append(f"数值统计摘要 (共 {len(all_stats)} 个数据源):")
        lines.append("")

        value_means = [s.get('value_mean') for s in all_stats if 'value_mean' in s and not np.isnan(s['value_mean'])]
        value_stds = [s.get('value_std') for s in all_stats if 'value_std' in s and not np.isnan(s['value_std'])]

        if value_means:
            lines.append(f"  均值范围: {min(value_means):.3f} ~ {max(value_means):.3f}")
            lines.append(f"  均值的均值: {np.mean(value_means):.3f}")
        if value_stds:
            lines.append(f"  标准差范围: {min(value_stds):.4f} ~ {max(value_stds):.4f}")

        # 采集频率统计
        intervals = [s.get('interval_mean') for s in all_stats if 'interval_mean' in s and not np.isnan(s['interval_mean'])]
        if intervals:
            lines.append(f"  平均采样间隔: {np.mean(intervals):.2f}秒 ({1/np.mean(intervals):.2f} Hz)")

    result.statistics = {"sources": len(all_stats)}
    result.sections.append(ReportSection(
        title="统计详情",
        content="\n".join(lines),
        level=2
    ))


def _add_recommendations(result: ReportResult):
    """添加建议."""
    lines = []

    # 基于问题给出建议
    suggestions = []

    for section in result.sections:
        if "超阈值" in section.content or "out_of_range" in section.content.lower():
            suggestions.append("1. 检查超阈值传感器：建议校准传感器或检查现场工况是否异常。")
            break

    for section in result.sections:
        if "时间间隙" in section.content or "time_gap" in section.content.lower() or "缺测点" in section.content:
            suggestions.append("2. 检查缺测/时间间隙：建议排查网络中断、传感器断电或采集程序异常。")
            break

    for section in result.sections:
        if "缺失值" in section.content or "missing" in section.content.lower():
            suggestions.append("3. 处理缺失值：建议使用插值补全或确认是否为传感器正常离线时段。")
            break

    for section in result.sections:
        if "重复" in section.content or "duplicate" in section.content.lower():
            suggestions.append("4. 移除重复数据：建议执行 `validate --fix` 命令自动清理重复记录。")
            break

    # 通用建议
    suggestions.append("5. 定期使用本工具执行质量检查，建立数据质量基线。")
    suggestions.append("6. 建议为每个传感器建立独立的采集文件，便于追踪和定位问题。")

    if result.total_issues > 1000:
        suggestions.insert(0, "【重要】问题数量较多，建议优先处理错误级别问题后再进行分析。")

    if suggestions:
        lines.extend(suggestions)
    else:
        lines.append("数据质量良好，建议继续保持当前采集配置。")

    result.sections.append(ReportSection(
        title="改进建议",
        content="\n".join(lines),
        level=2
    ))


def _write_report(result: ReportResult, output: str, report_type: str, logger: TaskLogger):
    """将报告写入文件."""
    ext = os.path.splitext(output)[1].lower()

    if ext == '.md' or report_type == 'markdown':
        _write_markdown_report(result, output)
    elif ext == '.html':
        _write_html_report(result, output)
    elif ext == '.json':
        _write_json_report(result, output)
    elif ext in ('.xlsx', '.xls'):
        _write_excel_report(result, output)
    else:
        # 默认文本格式
        _write_text_report(result, output)


def _write_text_report(result: ReportResult, output: str):
    """写纯文本报告."""
    with open(output, 'w', encoding='utf-8') as f:
        f.write("=" * 70 + "\n")
        f.write(f"  {result.title}\n")
        f.write("=" * 70 + "\n\n")
        for section in result.sections:
            underline = "=" * 40 if section.level <= 2 else "-" * 30
            f.write(f"\n{'#' * section.level} {section.title}\n{underline}\n")
            f.write(section.content + "\n")


def _write_markdown_report(result: ReportResult, output: str):
    """写Markdown报告."""
    with open(output, 'w', encoding='utf-8') as f:
        f.write(f"# {result.title}\n\n")
        f.write(f"> 生成时间: {result.generated_at}  \n")
        if result.line:
            f.write(f"> 产线: {result.line}  \n")
        if result.shift:
            f.write(f"> 班次: {result.shift}  \n")
        f.write(f"> 文件数: {result.file_count} | 行数: {result.total_rows:,} | 问题数: {result.total_issues:,}\n\n")

        # 目录
        f.write("## 目录\n\n")
        for i, s in enumerate(result.sections, 1):
            anchor = s.title.lower().replace(' ', '-')
            f.write(f"{i}. [{s.title}](#{anchor})\n")
        f.write("\n---\n\n")

        for section in result.sections:
            f.write(f"{'#' * (section.level + 1)} {section.title}\n\n")
            # 处理内容为代码块显示
            content = section.content.strip()
            if any(line.startswith('  ') for line in content.split('\n')):
                f.write("```\n" + content + "\n```\n\n")
            else:
                f.write(content + "\n\n")


def _write_html_report(result: ReportResult, output: str):
    """写HTML报告."""
    html_header = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<title>{result.title}</title>
<style>
body {{ font-family: "Microsoft YaHei", Arial, sans-serif; max-width: 1000px; margin: 40px auto; padding: 20px; background: #f5f5f5; }}
.header {{ background: linear-gradient(135deg, #667eea 0%, #764ba2 100%); color: white; padding: 30px; border-radius: 10px; margin-bottom: 30px; }}
.header h1 {{ margin: 0 0 10px 0; }}
.meta {{ font-size: 14px; opacity: 0.9; }}
.section {{ background: white; padding: 25px; margin-bottom: 20px; border-radius: 8px; box-shadow: 0 2px 8px rgba(0,0,0,0.08); }}
.section h2 {{ margin-top: 0; border-bottom: 2px solid #667eea; padding-bottom: 10px; color: #333; }}
.section h3 {{ color: #555; }}
pre {{ background: #f8f9fa; padding: 15px; border-radius: 5px; overflow-x: auto; font-size: 13px; }}
.footer {{ text-align: center; color: #888; padding: 20px; font-size: 12px; }}
</style>
</head>
<body>
<div class="header">
<h1>{result.title}</h1>
<div class="meta">
生成时间: {result.generated_at} | 文件数: {result.file_count} | 行数: {result.total_rows:,} | 问题: {result.total_issues:,}
</div>
</div>
"""
    html_footer = """
<div class="footer">
Generated by Sensor-Check Tool | Industrial IoT Data Quality Platform
</div>
</body>
</html>"""

    with open(output, 'w', encoding='utf-8') as f:
        f.write(html_header)
        for section in result.sections:
            tag = f"h{section.level + 1}"
            f.write(f'<div class="section">\n<{tag}>{section.title}</{tag}>\n')
            f.write(f"<pre>{section.content}</pre>\n</div>\n")
        f.write(html_footer)


def _write_json_report(result: ReportResult, output: str):
    """写JSON报告."""
    data = {
        "title": result.title,
        "generated_at": result.generated_at,
        "line": result.line,
        "shift": result.shift,
        "file_count": result.file_count,
        "total_rows": result.total_rows,
        "total_issues": result.total_issues,
        "sections": [{"title": s.title, "level": s.level, "content": s.content} for s in result.sections],
        "anomalies": result.anomalies,
        "device_summaries": result.device_summaries,
        "statistics": result.statistics,
    }
    with open(output, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def _write_excel_report(result: ReportResult, output: str):
    """写Excel报告."""
    with pd.ExcelWriter(output, engine='openpyxl') as writer:
        # 汇总页
        summary_df = pd.DataFrame([{
            "项目": "报告标题",
            "值": result.title
        }, {
            "项目": "生成时间",
            "值": result.generated_at
        }, {
            "项目": "分析文件数",
            "值": result.file_count
        }, {
            "项目": "数据总行数",
            "值": result.total_rows
        }, {
            "项目": "问题总数",
            "值": result.total_issues
        }])
        summary_df.to_excel(writer, sheet_name='报告概览', index=False)

        # 异常页
        if result.anomalies:
            anomaly_df = pd.DataFrame(result.anomalies)
            anomaly_df.to_excel(writer, sheet_name='异常详情', index=False)

        # 设备分析页
        if result.device_summaries:
            device_df = pd.DataFrame(result.device_summaries)
            device_df.to_excel(writer, sheet_name='设备分析', index=False)

        # 章节文本页
        sections_df = pd.DataFrame([
            {"标题": s.title, "级别": s.level, "内容": s.content}
            for s in result.sections
        ])
        sections_df.to_excel(writer, sheet_name='报告章节', index=False)


def _file_to_sensorfile(path: str) -> SensorFile:
    """将单文件转换为SensorFile."""
    from ..file_io import extract_metadata_from_filename, detect_file_format
    stat = os.stat(path)
    fname = os.path.basename(path)
    meta = extract_metadata_from_filename(fname)
    return SensorFile(
        path=path,
        filename=fname,
        device_id=meta['device_id'],
        sensor_type=meta['sensor_type'],
        line=meta['line'],
        shift=meta['shift'],
        file_size=stat.st_size,
        format=detect_file_format(path),
        metadata=meta
    )


@click.command(name="report")
@click.argument('source', type=click.Path(exists=True))
@click.argument('output', type=click.Path())
@click.option('--no-recursive', is_flag=True, default=False, help='不递归子目录')
@click.option('--title', 'title', default=None, help='报告标题')
@click.option('-l', '--line', 'line', default=None, help='产线标识（显示在报告中）')
@click.option('-S', '--shift', 'shift', default=None, help='班次标识（显示在报告中）')
@click.option('-d', '--device-id', 'device_id', default=None, help='按设备号过滤')
@click.option('-s', '--sensor-type', 'sensor_type', default=None, help='按传感器类型过滤')
@click.option('--start-time', 'start_time', default=None, help='起始时间')
@click.option('--end-time', 'end_time', default=None, help='结束时间')
@click.option('--type', 'report_type', default='full',
              type=click.Choice(['full', 'summary', 'anomaly', 'trend']),
              help='报告类型: full=完整, summary=摘要, anomaly=异常, trend=趋势')
@click.option('-c', '--config', 'config_path', default=None, help='配置文件路径')
@click.option('-q', '--quiet', is_flag=True, default=False, help='安静模式')
@click.option('-v', '--verbose', 'verbosity', count=True, help='详细输出')
def report_cli(source, output, no_recursive, title, line, shift,
               device_id, sensor_type, start_time, end_time,
               report_type, config_path, quiet, verbosity):
    """生成传感器数据质量报告和趋势分析."""
    report_command(
        source=source,
        output=output,
        recursive=not no_recursive,
        title=title,
        line=line,
        shift=shift,
        device_id=device_id,
        sensor_type=sensor_type,
        start_time=start_time,
        end_time=end_time,
        report_type=report_type,
        config_path=config_path,
        quiet=quiet,
        verbosity=verbosity + 1
    )
