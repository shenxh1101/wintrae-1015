"""生成测试数据 - 模拟工业传感器采集文件."""
import os
import random
import numpy as np
import pandas as pd
from datetime import datetime, timedelta


def generate_temperature_data(device_id, start_time, n_points=1000, with_issues=True):
    """生成温度传感器数据."""
    times = []
    values = []
    current = start_time
    base_temp = 65.0 + random.uniform(-10, 10)

    for i in range(n_points):
        times.append(current)
        current += timedelta(seconds=1)

        # 基础趋势：缓慢上升
        base_temp += random.uniform(-0.02, 0.05)

        # 叠加噪声
        noise = random.gauss(0, 0.8)
        val = base_temp + noise

        # 注入问题数据
        if with_issues:
            # 10% 概率缺测
            if random.random() < 0.02 and i > 0 and i < n_points - 5:
                current += timedelta(seconds=random.randint(5, 30))
                continue

            # 5% 概率空值
            if random.random() < 0.03:
                values.append(None)
                continue

            # 2% 概率超阈值
            if random.random() < 0.02:
                val = random.choice([-50, 200, 300])

            # 1% 概率异常跳变
            if random.random() < 0.01:
                val += random.choice([-80, 80, 120])

        values.append(round(val, 2))

    df = pd.DataFrame({
        'timestamp': times[:len(values)],
        'device_id': [device_id] * len(values),
        'value': values,
        'unit': ['°C'] * len(values),
    })
    return df


def generate_pressure_data(device_id, start_time, n_points=800, with_issues=True):
    """生成压力传感器数据."""
    times = []
    values = []
    current = start_time
    base_p = 250.0

    for i in range(n_points):
        times.append(current)
        current += timedelta(milliseconds=500)

        base_p += random.uniform(-0.5, 0.5)
        noise = random.gauss(0, 5)
        val = base_p + noise

        if with_issues:
            # 重复行
            if random.random() < 0.02 and i > 0:
                times.append(times[-1])
                values.append(values[-1])
                continue

            if random.random() < 0.015:
                val = random.choice([-100, 1200, 1500])

            if random.random() < 0.02:
                values.append("INVALID")
                continue

        values.append(round(val, 1))

    df = pd.DataFrame({
        'time': times[:len(values)],
        'sensor_id': [device_id] * len(values),
        'reading': values,
    })
    return df


def generate_vibration_data(device_id, start_time, n_points=1200, with_issues=True):
    """生成振动传感器数据."""
    times = []
    values = []
    current = start_time

    for i in range(n_points):
        times.append(current)
        current += timedelta(milliseconds=200)

        # 模拟机械振动的周期信号
        t_sec = i * 0.2
        base_v = 2.5 + 1.2 * np.sin(2 * np.pi * 0.5 * t_sec)
        noise = random.gauss(0, 0.5)
        val = base_v + noise

        if with_issues and i > 100 and i < 1100:
            # 模拟设备异常时段
            if 500 < i < 700:
                val += 8 + random.gauss(0, 3)

            if random.random() < 0.025:
                val = None

        if val is None:
            values.append(None)
        else:
            values.append(round(max(val, 0), 3))

    df = pd.DataFrame({
        'datetime': times,
        'device': device_id,
        'measurement': values,
        'type': ['vibration'] * len(values),
    })
    return df


def generate_humidity_data(device_id, start_time, n_points=600, with_issues=True):
    """生成湿度传感器数据."""
    times = []
    values = []
    current = start_time

    for i in range(n_points):
        times.append(current)
        current += timedelta(seconds=2)

        base_h = 45 + 15 * np.sin(i / 80)
        noise = random.gauss(0, 2)
        val = base_h + noise

        if with_issues:
            if random.random() < 0.04:
                val = random.choice([-5, 110, 120])

        values.append(round(val, 1))

    df = pd.DataFrame({
        'timestamp': times,
        'value': values,
    })
    return df


def generate_all_test_data(output_dir="test_data"):
    """生成全套测试数据."""
    os.makedirs(output_dir, exist_ok=True)

    base_date = datetime(2024, 6, 10, 8, 0, 0)

    # LINE_A, Shift1 - 4个设备
    print("生成 LINE_A Shift1 数据...")
    df = generate_temperature_data('TEMP001', base_date, 1200)
    df.to_csv(os.path.join(output_dir, 'LINE_A_Shift1_TEMP001_temperature_20240610.csv'),
              index=False, encoding='utf-8-sig')
    print(f"  TEMP001: {len(df)} 行")

    df = generate_pressure_data('PRES002', base_date, 1500)
    df.to_csv(os.path.join(output_dir, 'LINE_A_Shift1_PRES002_pressure_20240610.csv'),
              index=False, encoding='utf-8-sig')
    print(f"  PRES002: {len(df)} 行")

    df = generate_vibration_data('VIB003', base_date, 2000)
    df.to_csv(os.path.join(output_dir, 'LINE_A_Shift1_VIB003_vibration_20240610.xlsx'),
              index=False)
    print(f"  VIB003: {len(df)} 行 (Excel)")

    df = generate_humidity_data('HUM004', base_date, 900)
    df.to_csv(os.path.join(output_dir, 'LINE_A_Shift1_HUM004_humidity_20240610.csv'),
              index=False, encoding='utf-8-sig')
    print(f"  HUM004: {len(df)} 行")

    # LINE_A, Shift2 - 3个设备
    print("\n生成 LINE_A Shift2 数据...")
    base_date2 = datetime(2024, 6, 10, 16, 0, 0)
    df = generate_temperature_data('TEMP001', base_date2, 1100, with_issues=False)
    df.to_csv(os.path.join(output_dir, 'LINE_A_Shift2_TEMP001_temperature_20240610.csv'),
              index=False, encoding='utf-8-sig')
    print(f"  TEMP001 (干净): {len(df)} 行")

    df = generate_pressure_data('PRES002', base_date2, 1400)
    df.to_csv(os.path.join(output_dir, 'LINE_A_Shift2_PRES002_pressure_20240610.csv'),
              index=False, encoding='utf-8-sig')
    print(f"  PRES002: {len(df)} 行")

    df = generate_vibration_data('VIB005', base_date2, 1800)
    df.to_csv(os.path.join(output_dir, 'LINE_A_Shift2_VIB005_vibration_20240610.csv'),
              index=False, encoding='utf-8-sig')
    print(f"  VIB005: {len(df)} 行")

    # LINE_B, Shift1 - 3个设备
    print("\n生成 LINE_B Shift1 数据...")
    df = generate_temperature_data('TEMP010', base_date, 1000)
    df.to_csv(os.path.join(output_dir, 'LINE_B_Shift1_TEMP010_temperature_20240610.csv'),
              index=False, encoding='utf-8-sig')
    print(f"  TEMP010: {len(df)} 行")

    df = generate_pressure_data('PRES011', base_date, 1200)
    df.to_excel(os.path.join(output_dir, 'LINE_B_Shift1_PRES011_pressure_20240610.xlsx'),
                index=False)
    print(f"  PRES011: {len(df)} 行 (Excel)")

    df = generate_humidity_data('HUM012', base_date, 700)
    df.to_csv(os.path.join(output_dir, 'LINE_B_Shift1_HUM012_humidity_20240610.csv'),
              index=False, encoding='utf-8-sig')
    print(f"  HUM012: {len(df)} 行")

    # 一个空文件
    pd.DataFrame(columns=['timestamp', 'value']).to_csv(
        os.path.join(output_dir, 'LINE_A_Shift1_TEMP999_empty.csv'),
        index=False, encoding='utf-8-sig'
    )
    print("\n  生成空文件: LINE_A_Shift1_TEMP999_empty.csv")

    # 一个临时文件
    with open(os.path.join(output_dir, '~$TEMP001.xlsx'), 'w') as f:
        f.write('temp')
    print("  生成临时文件: ~$TEMP001.xlsx")

    # 生成 JSON 格式
    json_data = []
    base = datetime(2024, 6, 10, 8, 0, 0)
    for i in range(500):
        t = base + timedelta(seconds=i)
        json_data.append({
            'timestamp': t.isoformat(),
            'device_id': 'CURR100',
            'value': round(25 + random.gauss(0, 3), 2),
            'unit': 'A'
        })
    import json
    with open(os.path.join(output_dir, 'LINE_A_Shift1_CURR100_current_20240610.json'),
              'w', encoding='utf-8') as f:
        json.dump(json_data, f, ensure_ascii=False, indent=2)
    print(f"  CURR100 (JSON): {len(json_data)} 行")

    print(f"\n✅ 测试数据生成完成！目录: {os.path.abspath(output_dir)}")
    print(f"   共 13 个数据文件（含空文件、临时文件、多格式）")


if __name__ == '__main__':
    random.seed(42)
    np.random.seed(42)
    generate_all_test_data()
