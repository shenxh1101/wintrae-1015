"""merge 命令 - 多传感器文件合并."""
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field
import os
import json

import click
import pandas as pd
import numpy as np

from ..config import AppConfig
from ..file_io import (
    scan_directory, load_sensor_file, save_dataframe,
    SensorFile, SensorData, detect_file_format
)
from ..filters import (
    filter_by_device, filter_by_sensor_type, filter_by_line,
    filter_by_shift, filter_by_date_range, trim_time_range,
    drop_invalid_rows, drop_duplicates
)
from ..validator import DataValidator, convert_units
from ..progress import ProgressBar, TaskLogger


@dataclass
class MergeResult:
    """合并结果."""
    input_files: int = 0
    merged_files: int = 0
    failed_files: int = 0
    output_path: str = ""
    output_format: str = "csv"
    total_rows: int = 0
    columns: List[str] = field(default_factory=list)
    time_range: Optional[tuple] = None
    groups: Dict[str, int] = field(default_factory=dict)
    errors: List[str] = field(default_factory=list)


def merge_command(
    source: str,
    output: str,
    recursive: bool = True,
    merge_mode: str = "concat",
    group_by: Optional[str] = None,
    sort_by: Optional[str] = "time",
    device_id: Optional[str] = None,
    sensor_type: Optional[str] = None,
    line: Optional[str] = None,
    shift: Optional[str] = None,
    start_time: Optional[str] = None,
    end_time: Optional[str] = None,
    convert_unit: Optional[str] = None,
    clean_before: bool = True,
    add_source_column: bool = True,
    output_format: Optional[str] = None,
    config_path: Optional[str] = None,
    quiet: bool = False,
    verbosity: int = 1
) -> MergeResult:
    """执行文件合并操作."""
    logger = TaskLogger(0 if quiet else verbosity)
    config = AppConfig.load(config_path)
    result = MergeResult(output_path=output)

    # 1. 获取待合并文件列表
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

    result.input_files = len(files)
    if len(files) == 0:
        logger.warning("未找到任何待合并的文件")
        return result

    logger.info(f"将合并 {len(files)} 个文件，模式: {merge_mode}")

    # 2. 确定输出格式
    if output_format is None:
        output_format = detect_file_format(output)
    result.output_format = output_format

    # 3. 加载所有数据
    all_data: List[SensorData] = []
    failed_paths = []

    with ProgressBar(len(files), "加载文件", "文件", quiet=quiet) as pb:
        for sf in files:
            try:
                data = load_sensor_file(sf.path, config)
                if data is None:
                    result.failed_files += 1
                    failed_paths.append(sf.path)
                    pb.update(1, "失败")
                    continue

                # 预处理
                if clean_before:
                    data = drop_invalid_rows(data)
                    data = drop_duplicates(data)

                # 时间范围截取
                if start_time or end_time:
                    data = trim_time_range(data, start_time, end_time)

                # 单位转换
                if convert_unit:
                    data, _ = convert_units(data, convert_unit, config)

                # 添加源文件列
                if add_source_column:
                    data.df['_source_file'] = sf.filename
                    if sf.device_id:
                        data.df['_device_id'] = sf.device_id
                    if sf.sensor_type:
                        data.df['_sensor_type'] = sf.sensor_type
                    if sf.line:
                        data.df['_line'] = sf.line
                    if sf.shift:
                        data.df['_shift'] = sf.shift

                all_data.append(data)
                result.merged_files += 1
                pb.update(1, f"{data.row_count}行")
            except Exception as e:
                result.failed_files += 1
                result.errors.append(f"{sf.filename}: {e}")
                pb.update(1, "异常")

    if len(all_data) == 0:
        logger.error("没有可合并的数据")
        return result

    # 4. 执行合并
    logger.info("正在合并数据...")
    merged_df = _perform_merge(all_data, merge_mode, group_by, sort_by, config, logger)

    result.total_rows = len(merged_df)
    result.columns = list(merged_df.columns)

    # 提取时间范围
    time_cols = [c for c in merged_df.columns if c.lower() in config.time_column_candidates]
    if time_cols:
        times = pd.to_datetime(merged_df[time_cols[0]], errors='coerce').dropna()
        if len(times) > 0:
            result.time_range = (times.min(), times.max())

    # 统计分组
    if group_by and group_by in merged_df.columns:
        result.groups = merged_df[group_by].value_counts().to_dict()

    # 5. 保存结果
    os.makedirs(os.path.dirname(os.path.abspath(output)), exist_ok=True)

    if output_format in ('xlsx', 'xls'):
        _save_to_excel(merged_df, output, result, logger)
    elif output_format == 'json':
        merged_df.to_json(output, orient='records', force_ascii=False, indent=2)
    else:
        merged_df.to_csv(output, index=False, encoding='utf-8-sig')

    # 6. 输出结果
    _print_merge_result(result, logger)
    logger.success(f"合并完成！输出文件: {output}")

    return result


def _perform_merge(data_list: List[SensorData], mode: str, group_by: Optional[str],
                   sort_by: Optional[str], config: AppConfig, logger: TaskLogger) -> pd.DataFrame:
    """执行实际的合并操作."""
    dfs = [d.df for d in data_list]

    if mode == "concat":
        # 简单按行拼接
        merged = pd.concat(dfs, ignore_index=True, sort=False)

        # 按时间排序
        if sort_by == "time":
            time_col = _find_common_column(data_list, config.time_column_candidates)
            if time_col and time_col in merged.columns:
                merged = merged.sort_values(time_col).reset_index(drop=True)

    elif mode == "pivot":
        # 透视表模式：按时间对齐，不同设备/传感器作为不同列
        time_col = _find_common_column(data_list, config.time_column_candidates)
        value_col = _find_common_column(data_list, config.value_column_candidates)
        device_col = _find_common_column(data_list, config.device_column_candidates)

        if not time_col or not value_col:
            logger.warning("缺少时间列或数值列，回退到 concat 模式")
            return _perform_merge(data_list, "concat", group_by, sort_by, config, logger)

        # 构建透视表
        pivot_dfs = []
        for d in data_list:
            if time_col in d.df.columns and value_col in d.df.columns:
                df_pivot = d.df[[time_col, value_col]].copy()
                label = d.device_id or d.sensor_type or os.path.basename(d.file_path)
                df_pivot.columns = [time_col, f"{label}_{value_col}"]
                pivot_dfs.append(df_pivot)

        if len(pivot_dfs) == 0:
            merged = pd.concat(dfs, ignore_index=True)
        elif len(pivot_dfs) == 1:
            merged = pivot_dfs[0]
        else:
            merged = pivot_dfs[0]
            for pdf in pivot_dfs[1:]:
                merged = pd.merge(merged, pdf, on=time_col, how='outer')
            merged = merged.sort_values(time_col).reset_index(drop=True)

    elif mode == "wide":
        # 宽表模式：按时间和设备分组
        merged = pd.concat(dfs, ignore_index=True, sort=False)

    else:
        logger.warning(f"未知合并模式 '{mode}'，使用 concat")
        merged = pd.concat(dfs, ignore_index=True, sort=False)

    # 最终排序
    if sort_by:
        if sort_by in merged.columns:
            merged = merged.sort_values(sort_by).reset_index(drop=True)

    return merged


def _find_common_column(data_list: List[SensorData], candidates: List[str]) -> str:
    """查找多个数据集共有的列."""
    candidates_lower = [c.lower() for c in candidates]
    for d in data_list:
        for col in d.df.columns:
            if col.lower() in candidates_lower:
                return col
    return ""


def _save_to_excel(df: pd.DataFrame, output: str, result: MergeResult, logger: TaskLogger):
    """保存为Excel，支持大数据量分sheet."""
    max_rows_per_sheet = 1048576 - 100  # Excel行数限制

    with pd.ExcelWriter(output, engine='openpyxl') as writer:
        # 写汇总sheet
        summary_data = {
            "项目": [
                "输入文件数", "成功合并", "失败", "总行数",
                "列数", "输出格式"
            ],
            "值": [
                result.input_files, result.merged_files, result.failed_files,
                f"{result.total_rows:,}",
                len(result.columns), result.output_format
            ]
        }
        if result.time_range:
            summary_data["项目"].extend(["时间范围开始", "时间范围结束"])
            summary_data["值"].extend([str(result.time_range[0]), str(result.time_range[1])])
        pd.DataFrame(summary_data).to_excel(writer, sheet_name='汇总', index=False)

        # 写数据sheet
        if len(df) <= max_rows_per_sheet:
            df.to_excel(writer, sheet_name='数据', index=False)
        else:
            # 分sheet
            total = len(df)
            num_sheets = (total + max_rows_per_sheet - 1) // max_rows_per_sheet
            logger.info(f"数据量较大，将分为 {num_sheets} 个 Sheet")
            for i in range(num_sheets):
                start = i * max_rows_per_sheet
                end = min(start + max_rows_per_sheet, total)
                sheet_name = f'数据_{i+1}'
                df.iloc[start:end].to_excel(writer, sheet_name=sheet_name, index=False)


def _print_merge_result(result: MergeResult, logger: TaskLogger):
    """打印合并结果."""
    sep = "-" * 50
    logger.info("")
    logger.info(sep)
    logger.info("合并结果:")
    logger.info(f"  输入文件数    : {result.input_files}")
    logger.info(f"  成功合并      : {result.merged_files}")
    logger.info(f"  失败          : {result.failed_files}")
    logger.info(f"  输出格式      : {result.output_format}")
    logger.info(f"  合并后总行数  : {result.total_rows:,}")
    logger.info(f"  列数          : {len(result.columns)}")
    if result.time_range:
        logger.info(f"  时间范围      : {result.time_range[0]} ~ {result.time_range[1]}")
    if result.groups:
        logger.info(f"  分组统计 (Top 5):")
        for k, v in list(result.groups.items())[:5]:
            logger.info(f"    {k}: {v:,} 行")
    if result.errors:
        logger.warning(f"  错误 ({len(result.errors)} 个):")
        for err in result.errors[:5]:
            logger.warning(f"    - {err}")
    logger.info(sep)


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


@click.command(name="merge")
@click.argument('source', type=click.Path(exists=True))
@click.argument('output', type=click.Path())
@click.option('--no-recursive', is_flag=True, default=False, help='不递归子目录')
@click.option('--mode', 'merge_mode', default='concat',
              type=click.Choice(['concat', 'pivot', 'wide']),
              help='合并模式: concat=行拼接, pivot=时间对齐透视, wide=宽表')
@click.option('--group-by', 'group_by', default=None, help='分组列名 (用于统计)')
@click.option('--sort-by', 'sort_by', default='time', help='排序列名，time=按时间')
@click.option('-d', '--device-id', 'device_id', default=None, help='按设备号过滤')
@click.option('-s', '--sensor-type', 'sensor_type', default=None, help='按传感器类型过滤')
@click.option('-l', '--line', 'line', default=None, help='按产线过滤')
@click.option('-S', '--shift', 'shift', default=None, help='按班次过滤')
@click.option('--start-time', 'start_time', default=None, help='起始时间')
@click.option('--end-time', 'end_time', default=None, help='结束时间')
@click.option('--convert-unit', 'convert_unit', default=None, help='统一单位转换')
@click.option('--no-clean', is_flag=True, default=False, help='合并前不清理（不去重不去空）')
@click.option('--no-source-col', is_flag=True, default=False, help='不添加源文件标识列')
@click.option('--output-format', 'output_format', default=None,
              type=click.Choice(['csv', 'xlsx', 'json']), help='输出格式 (默认按扩展名)')
@click.option('-c', '--config', 'config_path', default=None, help='配置文件路径')
@click.option('-q', '--quiet', is_flag=True, default=False, help='安静模式')
@click.option('-v', '--verbose', 'verbosity', count=True, help='详细输出')
def merge_cli(source, output, no_recursive, merge_mode, group_by, sort_by,
              device_id, sensor_type, line, shift, start_time, end_time,
              convert_unit, no_clean, no_source_col, output_format,
              config_path, quiet, verbosity):
    """合并多个传感器采集文件."""
    merge_command(
        source=source,
        output=output,
        recursive=not no_recursive,
        merge_mode=merge_mode,
        group_by=group_by,
        sort_by=sort_by,
        device_id=device_id,
        sensor_type=sensor_type,
        line=line,
        shift=shift,
        start_time=start_time,
        end_time=end_time,
        convert_unit=convert_unit,
        clean_before=not no_clean,
        add_source_column=not no_source_col,
        output_format=output_format,
        config_path=config_path,
        quiet=quiet,
        verbosity=verbosity + 1
    )
