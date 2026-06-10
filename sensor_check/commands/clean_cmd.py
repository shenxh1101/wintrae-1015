"""clean 命令 - 清理无效数据、去重、空值处理和临时文件清理."""
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field
import os
import glob
import json

import click
import pandas as pd

from ..config import AppConfig
from ..file_io import (
    scan_directory, load_sensor_file, save_sensor_data,
    SensorFile, SensorData
)
from ..filters import (
    filter_by_device, filter_by_sensor_type, filter_by_line,
    filter_by_shift, filter_by_date_range, drop_invalid_rows,
    drop_duplicates, trim_time_range, apply_value_filter
)
from ..validator import DataValidator
from ..progress import ProgressBar, TaskLogger


@dataclass
class CleanAction:
    """清理操作."""
    action: str  # remove_duplicates, remove_invalid, remove_empty, trim_time, filter_value
    description: str = ""
    affected_rows: int = 0
    affected_files: int = 0


@dataclass
class CleanResult:
    """清理结果."""
    total_files: int = 0
    processed_files: int = 0
    failed_files: int = 0
    deleted_files: int = 0
    initial_rows: int = 0
    final_rows: int = 0
    removed_rows: int = 0
    freed_space_bytes: int = 0
    actions: List[CleanAction] = field(default_factory=list)
    file_details: List[Dict[str, Any]] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)


CLEAN_ACTIONS_DESC = {
    "duplicates": "移除重复行（基于时间戳或全列）",
    "invalid": "移除无效行（空时间戳、空数值、非数值）",
    "empty_files": "删除空文件或内容太少的文件",
    "temp_files": "删除临时文件（~$, .tmp, .bak, 等）",
    "time_range": "按时间范围截取",
    "value_range": "按数值范围过滤",
    "threshold": "移除超阈值数据",
    "outlier": "移除极端异常值 (Z-score > 5)",
    "all": "执行所有清理操作",
}


def clean_command(
    source: str,
    output_dir: Optional[str] = None,
    actions: Optional[str] = "all",
    recursive: bool = True,
    inplace: bool = False,
    min_rows: int = 10,
    device_id: Optional[str] = None,
    sensor_type: Optional[str] = None,
    line: Optional[str] = None,
    shift: Optional[str] = None,
    start_time: Optional[str] = None,
    end_time: Optional[str] = None,
    min_value: Optional[float] = None,
    max_value: Optional[float] = None,
    dry_run: bool = False,
    config_path: Optional[str] = None,
    quiet: bool = False,
    verbosity: int = 1
) -> CleanResult:
    """执行清理操作."""
    logger = TaskLogger(0 if quiet else verbosity)
    config = AppConfig.load(config_path)
    validator = DataValidator(config)

    result = CleanResult()

    # 解析要执行的操作
    action_list = _parse_actions(actions)
    logger.info(f"将执行以下清理操作: {', '.join(action_list)}")
    for a in action_list:
        result.actions.append(CleanAction(action=a, description=CLEAN_ACTIONS_DESC.get(a, "")))

    # 1. 清理临时文件（独立于数据处理）
    if "temp_files" in action_list or "all" in action_list:
        temp_count, temp_bytes = _clean_temp_files(source, recursive, dry_run, logger)
        result.deleted_files += temp_count
        result.freed_space_bytes += temp_bytes
        for act in result.actions:
            if act.action in ("temp_files", "all"):
                act.affected_files += temp_count

    # 2. 获取待处理文件列表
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

    result.total_files = len(files)
    if len(files) == 0:
        logger.warning("未找到任何待处理的文件")
        _print_clean_result(result, logger)
        return result

    logger.info(f"待处理文件: {len(files)} 个，{'原地修改' if inplace else '输出到新目录'}，{'预演模式，不实际修改' if dry_run else ''}")

    # 3. 创建输出目录
    if not inplace and output_dir and not dry_run:
        os.makedirs(output_dir, exist_ok=True)

    # 4. 逐个处理文件
    with ProgressBar(len(files), "清理中", "文件", quiet=quiet) as pb:
        for sf in files:
            pb.set_description(f"清理: {sf.filename[:30]}")
            file_detail = {
                "file": sf.path,
                "initial_rows": 0,
                "final_rows": 0,
                "removed_rows": 0,
                "actions": [],
                "status": "skipped"
            }

            # 空文件检查
            if ("empty_files" in action_list or "all" in action_list):
                try:
                    data = load_sensor_file(sf.path, config)
                    if data is None or data.row_count < min_rows:
                        if not dry_run:
                            try:
                                os.remove(sf.path)
                                result.freed_space_bytes += sf.file_size
                            except Exception as e:
                                result.errors.append(f"删除失败 {sf.path}: {e}")
                        file_detail["status"] = "deleted_empty"
                        result.deleted_files += 1
                        result.processed_files += 1
                        for act in result.actions:
                            if act.action in ("empty_files", "all"):
                                act.affected_files += 1
                        if data:
                            file_detail["initial_rows"] = data.row_count
                            result.initial_rows += data.row_count
                        result.file_details.append(file_detail)
                        pb.update(1, "已删除(空)")
                        continue
                except Exception as e:
                    result.failed_files += 1
                    result.errors.append(f"{sf.filename}: {e}")
                    pb.update(1, "失败")
                    continue
            else:
                try:
                    data = load_sensor_file(sf.path, config)
                    if data is None:
                        result.failed_files += 1
                        file_detail["status"] = "load_failed"
                        result.file_details.append(file_detail)
                        pb.update(1, "加载失败")
                        continue
                except Exception as e:
                    result.failed_files += 1
                    result.errors.append(f"{sf.filename}: {e}")
                    pb.update(1, "失败")
                    continue

            initial_rows = data.row_count
            file_detail["initial_rows"] = initial_rows
            result.initial_rows += initial_rows
            current_data = data
            changed = False

            # 时间范围截取
            if ("time_range" in action_list or "all" in action_list) and (start_time or end_time):
                before = current_data.row_count
                current_data = trim_time_range(current_data, start_time, end_time)
                removed = before - current_data.row_count
                if removed > 0:
                    changed = True
                    file_detail["actions"].append(f"时间截取 -{removed}行")
                    for act in result.actions:
                        if act.action in ("time_range", "all"):
                            act.affected_rows += removed
                    if current_data.row_count == 0:
                        break

            # 移除无效行
            if "invalid" in action_list or "all" in action_list:
                before = current_data.row_count
                current_data = drop_invalid_rows(current_data)
                removed = before - current_data.row_count
                if removed > 0:
                    changed = True
                    file_detail["actions"].append(f"去无效 -{removed}行")
                    for act in result.actions:
                        if act.action in ("invalid", "all"):
                            act.affected_rows += removed
                    if current_data.row_count == 0:
                        break

            # 去重
            if "duplicates" in action_list or "all" in action_list:
                before = current_data.row_count
                current_data = drop_duplicates(current_data)
                removed = before - current_data.row_count
                if removed > 0:
                    changed = True
                    file_detail["actions"].append(f"去重 -{removed}行")
                    for act in result.actions:
                        if act.action in ("duplicates", "all"):
                            act.affected_rows += removed

            # 数值范围过滤
            if ("value_range" in action_list or "all" in action_list) and (min_value is not None or max_value is not None):
                before = current_data.row_count
                current_data = apply_value_filter(current_data, min_value, max_value)
                removed = before - current_data.row_count
                if removed > 0:
                    changed = True
                    file_detail["actions"].append(f"数值过滤 -{removed}行")
                    for act in result.actions:
                        if act.action in ("value_range", "all"):
                            act.affected_rows += removed
                    if current_data.row_count == 0:
                        break

            # 超阈值过滤
            if "threshold" in action_list or "all" in action_list:
                before = current_data.row_count
                threshold = config.get_threshold(current_data.sensor_type)
                if threshold.min_value > float('-inf') or threshold.max_value < float('inf'):
                    current_data = apply_value_filter(
                        current_data,
                        threshold.min_value if threshold.min_value > float('-inf') else None,
                        threshold.max_value if threshold.max_value < float('inf') else None
                    )
                    removed = before - current_data.row_count
                    if removed > 0:
                        changed = True
                        file_detail["actions"].append(f"超阈值过滤 -{removed}行")
                        for act in result.actions:
                            if act.action in ("threshold", "all"):
                                act.affected_rows += removed

            # 极端异常值过滤
            if "outlier" in action_list or "all" in action_list:
                if current_data.value_column:
                    before = current_data.row_count
                    df = current_data.df.copy()
                    values = pd.to_numeric(df[current_data.value_column], errors='coerce')
                    valid = values.dropna()
                    if len(valid) > 10:
                        mean = valid.mean()
                        std = valid.std()
                        if std > 0:
                            mask = (values - mean).abs() / std <= 5
                            df = df[mask.fillna(True)]
                            df = df.reset_index(drop=True)
                            current_data = SensorData(
                                file_path=current_data.file_path,
                                df=df,
                                device_id=current_data.device_id,
                                sensor_type=current_data.sensor_type,
                                line=current_data.line,
                                shift=current_data.shift,
                                time_column=current_data.time_column,
                                value_column=current_data.value_column,
                                device_column=current_data.device_column,
                                original_columns=current_data.original_columns
                            )
                            removed = before - current_data.row_count
                            if removed > 0:
                                changed = True
                                file_detail["actions"].append(f"去异常值 -{removed}行")
                                for act in result.actions:
                                    if act.action in ("outlier", "all"):
                                        act.affected_rows += removed

            # 处理空结果
            if ("empty_files" in action_list or "all" in action_list) and current_data.row_count < min_rows:
                if not dry_run and inplace:
                    try:
                        os.remove(sf.path)
                        result.freed_space_bytes += sf.file_size
                    except:
                        pass
                file_detail["status"] = "deleted_after_clean"
                file_detail["final_rows"] = 0
                file_detail["removed_rows"] = initial_rows
                result.deleted_files += 1
                result.removed_rows += initial_rows
                result.processed_files += 1
                result.file_details.append(file_detail)
                pb.update(1, "清理后删除")
                continue

            # 保存结果
            final_rows = current_data.row_count
            file_detail["final_rows"] = final_rows
            file_detail["removed_rows"] = initial_rows - final_rows
            result.final_rows += final_rows
            result.removed_rows += initial_rows - final_rows

            if changed and not dry_run:
                try:
                    if inplace:
                        save_sensor_data(current_data, sf.path)
                    else:
                        out_path = os.path.join(output_dir, sf.filename) if output_dir else sf.path + ".cleaned"
                        save_sensor_data(current_data, out_path)
                        # 计算释放空间
                        try:
                            orig_size = sf.file_size
                            new_size = os.stat(out_path).st_size if os.path.exists(out_path) else 0
                            result.freed_space_bytes += max(0, orig_size - new_size)
                        except:
                            pass
                    file_detail["status"] = "cleaned"
                    result.processed_files += 1
                except Exception as e:
                    result.failed_files += 1
                    file_detail["status"] = "save_failed"
                    result.errors.append(f"保存失败 {sf.filename}: {e}")
            else:
                if not changed:
                    file_detail["status"] = "unchanged"
                    # 即使没变化，如果不是原地修改也要复制
                    if not dry_run and not inplace and output_dir:
                        try:
                            import shutil
                            out_path = os.path.join(output_dir, sf.filename)
                            shutil.copy2(sf.path, out_path)
                        except:
                            pass
                result.processed_files += 1

            result.file_details.append(file_detail)
            status_str = f"{file_detail['removed_rows']}行已移除" if file_detail['removed_rows'] > 0 else "无变化"
            pb.update(1, status_str)

    # 5. 输出结果
    _print_clean_result(result, logger, dry_run)
    return result


def _parse_actions(actions_str: Optional[str]) -> List[str]:
    """解析操作列表."""
    if not actions_str:
        return ["all"]
    if actions_str.lower() == "all":
        return list(k for k in CLEAN_ACTIONS_DESC.keys() if k != "all")
    parts = [a.strip().lower() for a in actions_str.split(',') if a.strip()]
    valid = list(CLEAN_ACTIONS_DESC.keys())
    return [p for p in parts if p in valid] or ["all"]


def _clean_temp_files(source: str, recursive: bool, dry_run: bool,
                      logger: TaskLogger) -> tuple:
    """清理临时文件."""
    temp_patterns = [
        '~$*',  # Excel 临时文件
        '*.tmp', '*.temp',
        '*.bak', '*.backup',
        '*.swp', '*.swo',
        '.DS_Store', 'Thumbs.db',
        '*.crdownload', '*.part',
    ]

    deleted_count = 0
    deleted_bytes = 0

    if os.path.isfile(source):
        search_dirs = [os.path.dirname(source)]
    else:
        search_dirs = [source]
        if recursive:
            for root, dirs, _ in os.walk(source):
                search_dirs.append(root)

    for d in search_dirs:
        for pattern in temp_patterns:
            for fpath in glob.glob(os.path.join(d, pattern)):
                try:
                    size = os.stat(fpath).st_size
                    if not dry_run:
                        os.remove(fpath)
                    deleted_count += 1
                    deleted_bytes += size
                    logger.debug(f"删除临时文件: {fpath}")
                except:
                    pass

    if deleted_count > 0:
        logger.info(f"清理临时文件: 删除 {deleted_count} 个，释放 {deleted_bytes/1024:.1f} KB")

    return deleted_count, deleted_bytes


def _print_clean_result(result: CleanResult, logger: TaskLogger, dry_run: bool = False):
    """打印清理结果."""
    sep = "=" * 55

    logger.info("")
    logger.info(sep)
    if dry_run:
        logger.info("清理结果 (预演模式，未实际修改)")
    else:
        logger.info("清理结果")
    logger.info(sep)
    logger.info(f"  处理文件总数    : {result.total_files}")
    logger.info(f"  成功处理        : {result.processed_files}")
    logger.info(f"  失败            : {result.failed_files}")
    logger.info(f"  已删除文件      : {result.deleted_files} (空文件/清理后为空)")
    logger.info("")
    logger.info(f"  初始总行数      : {result.initial_rows:,}")
    logger.info(f"  清理后总行数    : {result.final_rows:,}")
    logger.info(f"  已移除行数      : {result.removed_rows:,}")
    if result.initial_rows > 0:
        logger.info(f"  数据精简率      : {result.removed_rows / result.initial_rows * 100:.2f}%")
    logger.info(f"  释放磁盘空间    : {_format_bytes(result.freed_space_bytes)}")
    logger.info("")

    if result.actions:
        logger.info("各操作效果:")
        for act in result.actions:
            parts = []
            if act.affected_rows > 0:
                parts.append(f"{act.affected_rows:,}行")
            if act.affected_files > 0:
                parts.append(f"{act.affected_files}文件")
            affect = ", ".join(parts) if parts else "无影响"
            logger.info(f"  - {act.action}: {affect}")

    if result.errors:
        logger.warning(f"\n遇到 {len(result.errors)} 个问题:")
        for err in result.errors[:10]:
            logger.warning(f"  * {err}")

    logger.info(sep)


def _format_bytes(n: int) -> str:
    """格式化字节大小."""
    if n < 1024:
        return f"{n} B"
    elif n < 1024 * 1024:
        return f"{n/1024:.1f} KB"
    elif n < 1024 * 1024 * 1024:
        return f"{n/1024/1024:.1f} MB"
    else:
        return f"{n/1024/1024/1024:.2f} GB"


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


@click.command(name="clean")
@click.argument('source', type=click.Path(exists=True))
@click.option('-o', '--output-dir', 'output_dir', default=None, help='输出目录（非原地修改时必填）')
@click.option('-a', '--actions', 'actions', default="all",
              help=f'清理操作，逗号分隔。可选: {", ".join(CLEAN_ACTIONS_DESC.keys())}')
@click.option('--no-recursive', is_flag=True, default=False, help='不递归子目录')
@click.option('--inplace', is_flag=True, default=False, help='原地修改（危险！请先备份）')
@click.option('--min-rows', 'min_rows', type=int, default=10, help='文件最少行数（低于则删除，默认10）')
@click.option('-d', '--device-id', 'device_id', default=None, help='按设备号过滤')
@click.option('-s', '--sensor-type', 'sensor_type', default=None, help='按传感器类型过滤')
@click.option('-l', '--line', 'line', default=None, help='按产线过滤')
@click.option('-S', '--shift', 'shift', default=None, help='按班次过滤')
@click.option('--start-time', 'start_time', default=None, help='起始时间（配合 time_range）')
@click.option('--end-time', 'end_time', default=None, help='结束时间（配合 time_range）')
@click.option('--min-value', 'min_value', type=float, default=None, help='最小值过滤（配合 value_range）')
@click.option('--max-value', 'max_value', type=float, default=None, help='最大值过滤（配合 value_range）')
@click.option('--dry-run', is_flag=True, default=False, help='预演模式，只显示将执行的操作')
@click.option('-c', '--config', 'config_path', default=None, help='配置文件路径')
@click.option('-q', '--quiet', is_flag=True, default=False, help='安静模式')
@click.option('-v', '--verbose', 'verbosity', count=True, help='详细输出')
def clean_cli(source, output_dir, actions, no_recursive, inplace, min_rows,
              device_id, sensor_type, line, shift, start_time, end_time,
              min_value, max_value, dry_run, config_path, quiet, verbosity):
    """清理传感器数据文件：去重、去空、去异常、删临时文件."""
    if not inplace and not output_dir:
        raise click.UsageError("非原地修改时必须指定 --output-dir，或使用 --inplace 原地修改（请先备份）")
    if inplace and not dry_run:
        click.confirm("⚠ 原地修改会覆盖原文件，确认已备份数据？继续？", abort=True)

    clean_command(
        source=source,
        output_dir=output_dir,
        actions=actions,
        recursive=not no_recursive,
        inplace=inplace,
        min_rows=min_rows,
        device_id=device_id,
        sensor_type=sensor_type,
        line=line,
        shift=shift,
        start_time=start_time,
        end_time=end_time,
        min_value=min_value,
        max_value=max_value,
        dry_run=dry_run,
        config_path=config_path,
        quiet=quiet,
        verbosity=verbosity + 1
    )
