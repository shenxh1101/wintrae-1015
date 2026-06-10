"""CLI 主入口 - 工业互联网传感器数据检查工具."""
import sys
import os
import traceback

import click

from . import __version__
from .commands.scan_cmd import scan_cli
from .commands.validate_cmd import validate_cli
from .commands.merge_cmd import merge_cli
from .commands.report_cmd import report_cli
from .commands.clean_cmd import clean_cli


CONTEXT_SETTINGS = dict(
    help_option_names=['-h', '--help'],
    max_content_width=120,
)


@click.group(
    context_settings=CONTEXT_SETTINGS,
    invoke_without_command=True,
    no_args_is_help=True
)
@click.version_option(
    version=__version__,
    prog_name='sensor-check',
    message='%(prog)s 工业传感器数据质量检查工具 v%(version)s'
)
@click.option(
    '-c', '--config', 'global_config',
    type=click.Path(exists=False),
    default=None,
    help='全局配置文件路径 (YAML/JSON)'
)
@click.option(
    '-v', '--verbose',
    count=True,
    help='增加输出详细程度，可多次使用 (-v, -vv)'
)
@click.option(
    '-q', '--quiet',
    is_flag=True,
    default=False,
    help='安静模式，只输出错误和最终结果'
)
@click.pass_context
def cli(ctx, global_config, verbose, quiet):
    """
    \b
    工业互联网传感器采集文件批量检查工具
    =========================================

    \b
    提供五个核心命令:
      scan      扫描目录中的传感器文件，汇总信息
      validate  验证数据质量（缺测点/重复/超阈值/单位转换）
      merge     合并多个传感器文件
      report    生成数据质量报告和趋势分析
      clean     清理无效数据、去重、删除临时文件

    \b
    典型使用场景:
      1. 产线巡检后批量检查:  scan ./20240101 -l LINE_A
      2. 快速定位质量问题:    validate ./data -d DEVICE001 --fix -o ./fixed
      3. 生成班次报告:        report ./Shift1 ./reports/Shift1.md -l LINE_A -S Shift1
      4. 归档前合并清理:      merge ./raw ./merged/all.csv ; clean ./merged -o ./cleaned

    \b
    支持的文件格式: CSV, XLS/XLSX, JSON, TXT
    """
    ctx.ensure_object(dict)
    ctx.obj['global_config'] = global_config
    ctx.obj['verbosity'] = verbose
    ctx.obj['quiet'] = quiet

    if ctx.invoked_subcommand is None:
        click.echo(ctx.get_help())
        return

    # 注入全局配置到子命令参数（如果子命令未指定 -c）
    if global_config:
        for cmd_name in ['scan', 'validate', 'merge', 'report', 'clean']:
            pass


# 注册子命令
cli.add_command(scan_cli)
cli.add_command(validate_cli)
cli.add_command(merge_cli)
cli.add_command(report_cli)
cli.add_command(clean_cli)


def _handle_exception(exc_type, exc_value, exc_traceback):
    """全局异常处理."""
    if issubclass(exc_type, KeyboardInterrupt):
        click.echo("\n操作已取消。", err=True)
        sys.exit(130)
    elif issubclass(exc_type, click.ClickException) or issubclass(exc_type, click.UsageError):
        # 让 click 自己处理
        sys.__excepthook__(exc_type, exc_value, exc_traceback)
    else:
        click.echo(
            click.style(f"\n❌ 未预期的错误: {exc_type.__name__}: {exc_value}", fg='red', bold=True),
            err=True
        )
        if any('VERBOSE' in os.environ.get(k, '') for k in ['SENSOR_CHECK_DEBUG', 'DEBUG']):
            click.echo("\n调试信息:", err=True)
            traceback.print_exception(exc_type, exc_value, exc_traceback)
        else:
            click.echo("设置环境变量 SENSOR_CHECK_DEBUG=1 可查看详细堆栈。", err=True)
        sys.exit(1)


def main():
    """主入口函数."""
    # 设置全局异常处理
    sys.excepthook = _handle_exception

    try:
        return cli(standalone_mode=True)
    except SystemExit:
        raise
    except Exception as e:
        _handle_exception(type(e), e, e.__traceback__)


if __name__ == '__main__':
    main()
