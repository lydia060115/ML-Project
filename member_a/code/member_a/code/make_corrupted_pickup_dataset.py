"""Create reproducible feature-noise and missing-block datasets for pickup alerts."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil

import numpy as np
import pandas as pd


STEP = 1800
DAY = 86400
KEYS = ['region_id', 'snapshot', 'order_id']
CORRUPTED_FEATURES = ['waiting', 'courier_open_orders']


def sha256(path):
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def make_outages(slots, rng, rate, duration):
    steps = duration // 30
    possible = slots.copy()
    possible['day'] = possible.snapshot // DAY
    last = possible.groupby(['courier_id', 'day'], sort=False).snapshot.shift(-(steps - 1))
    if steps == 1:
        last = possible.snapshot
    possible = possible.loc[last.sub(possible.snapshot).eq((steps - 1) * STEP)]
    groups = list(possible.groupby(['courier_id', 'day'], sort=False).indices.values())
    selected = rng.choice(len(groups), size=round(len(groups) * rate), replace=False)
    rows = [possible.iloc[rng.choice(groups[i])] for i in selected]
    blocks = pd.DataFrame(rows, columns=['courier_id', 'snapshot', 'day'])
    blocks = blocks.rename(columns={'snapshot': 'start_snapshot'}).drop(columns='day')
    blocks['end_snapshot_exclusive'] = blocks.start_snapshot + duration * 60
    blocks['start_local'] = pd.to_datetime(blocks.start_snapshot, unit='s')
    blocks['end_local_exclusive'] = pd.to_datetime(blocks.end_snapshot_exclusive, unit='s')
    expanded = blocks[['courier_id', 'start_snapshot']].loc[blocks.index.repeat(steps)].copy()
    expanded['snapshot'] = expanded.start_snapshot + np.tile(np.arange(steps), len(blocks)) * STEP
    expanded['outage'] = True
    mask = slots[['courier_id', 'snapshot']].merge(
        expanded[['courier_id', 'snapshot', 'outage']], how='left',
        on=['courier_id', 'snapshot'], validate='one_to_one', sort=False,
    ).outage.eq(True).to_numpy()
    return blocks, mask, len(groups)


def corrupt_split(source, courier_mapping, out, split, args):
    split_seed = {'train': 0, 'validation': 1, 'test': 2}[split]
    rng = np.random.default_rng(np.random.SeedSequence([args.seed, split_seed]))
    clean = pd.read_parquet(source)
    if clean[CORRUPTED_FEATURES].isna().any().any():
        raise ValueError('This generator expects complete source values for the two affected features.')
    if clean.duplicated(KEYS).any():
        raise ValueError('Duplicate candidate keys in source.')
    if not clean.snapshot.mod(STEP).eq(0).all():
        raise ValueError('Expected a half-hour snapshot grid.')
    courier = clean.order_id.map(courier_mapping)
    if courier.isna().any():
        raise ValueError('Some orders lack a courier ID in the raw source.')
    context = pd.DataFrame({'courier_id': courier.to_numpy(), 'snapshot': clean.snapshot.to_numpy()})
    slot_index = pd.MultiIndex.from_frame(context)
    slot_codes, unique_slots = pd.factorize(slot_index, sort=True)
    slots = unique_slots.to_frame(index=False)
    slots.columns = ['courier_id', 'snapshot']
    blocks, slot_outage, eligible_days = make_outages(
        slots, rng, args.outage_rate, args.outage_minutes,
    )
    outage = slot_outage[slot_codes]

    result = clean.copy()
    audit = clean[KEYS].copy()
    audit['courier_id'] = courier.to_numpy()
    audit['continuous_outage'] = outage
    counts = {}
    for feature in CORRUPTED_FEATURES:
        original = clean[feature].to_numpy(dtype=float)
        if feature == 'courier_open_orders':
            # All visible orders of one courier at the same instant share one count.
            representatives = np.full(len(slots), -1, dtype=np.int64)
            representatives[slot_codes] = np.arange(len(clean))
            center = original[representatives]
            if not np.array_equal(original, center[slot_codes]):
                raise ValueError('Source workload disagrees within a courier/snapshot group.')
            chosen = rng.random(len(slots)) < args.noise_rate
            delta = np.rint(rng.normal(0, np.maximum(1.0, args.workload_noise_fraction * center)))
            noisy = np.where(chosen, np.maximum(1, center + delta), center)[slot_codes]
            missing = (rng.random(len(slots)) < args.missing_rate)[slot_codes]
        else:
            # A fixed per-order clock/reporting offset avoids a different error every round.
            order_codes, unique_orders = pd.factorize(clean.order_id, sort=True)
            chosen = rng.random(len(unique_orders)) < args.noise_rate
            offset = np.where(chosen, rng.normal(0, args.waiting_noise_minutes, len(unique_orders)), 0)
            noisy = np.maximum(0, original + offset[order_codes])
            missing = rng.random(len(clean)) < args.missing_rate
        observed_noise = (noisy != original) & ~missing & ~outage
        final = noisy.copy()
        final[missing | outage] = np.nan
        result[feature] = final
        audit[f'{feature}_noise'] = observed_noise
        audit[f'{feature}_random_missing'] = missing
        counts[feature] = {
            'visible_noisy_rows': int(observed_noise.sum()),
            'random_missing_rows_before_overlap': int(missing.sum()),
            'final_missing_rows': int(np.isnan(final).sum()),
            'final_missing_fraction': float(np.isnan(final).mean()),
        }

    protected = [column for column in clean.columns if column not in CORRUPTED_FEATURES]
    pd.testing.assert_frame_equal(clean[protected], result[protected], check_exact=True)
    for feature in CORRUPTED_FEATURES:
        untouched = ~(audit[f'{feature}_noise'] | audit[f'{feature}_random_missing'] | outage)
        np.testing.assert_array_equal(result.loc[untouched, feature], clean.loc[untouched, feature])
    if not result.loc[outage, CORRUPTED_FEATURES].isna().all().all():
        raise AssertionError('Incomplete missing block.')
    if result.waiting.dropna().lt(0).any() or result.courier_open_orders.dropna().lt(1).any():
        raise AssertionError('Invalid corrupted feature values.')

    destination = out / source.name
    result.to_parquet(destination, index=False)
    audit.to_parquet(out / f'{split}_corruption_flags.parquet', index=False)
    blocks.to_parquet(out / f'{split}_outage_windows.parquet', index=False)
    changed = result[CORRUPTED_FEATURES].ne(clean[CORRUPTED_FEATURES]).any(axis=1)
    example = pd.concat([
        audit.loc[changed, KEYS + ['courier_id', 'continuous_outage']],
        clean.loc[changed, CORRUPTED_FEATURES].add_suffix('_clean'),
        result.loc[changed, CORRUPTED_FEATURES].add_suffix('_corrupted'),
    ], axis=1).head(40)
    example.to_csv(out / f'{split}_examples.csv', index=False, encoding='utf-8-sig')
    summary = {
        'rows': len(result), 'unique_orders': int(result.order_id.nunique()),
        'affected_rows': int(changed.sum()), 'affected_fraction': float(changed.mean()),
        'eligible_courier_days_for_outage': eligible_days,
        'outage_windows': len(blocks), 'outage_rows': int(outage.sum()),
        'features': counts,
        'protected_columns_verified_equal': protected,
        'source_sha256': sha256(source), 'output_sha256': sha256(destination),
    }
    print(f'{split}: {len(result):,} rows; {int(changed.sum()):,} affected; {len(blocks):,} outages', flush=True)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bundle', type=Path, required=True)
    parser.add_argument('--raw', type=Path, required=True, help='Raw Shanghai file, used only for order/courier lookup.')
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--splits', nargs='+', choices=['train', 'validation', 'test'],
                        default=['train', 'validation'])
    parser.add_argument('--seed', type=int, default=20261124)
    parser.add_argument('--noise-rate', type=float, default=0.2)
    parser.add_argument('--missing-rate', type=float, default=0.1)
    parser.add_argument('--outage-rate', type=float, default=0.1)
    parser.add_argument('--outage-minutes', type=int, default=60)
    parser.add_argument('--waiting-noise-minutes', type=float, default=5.0)
    parser.add_argument('--workload-noise-fraction', type=float, default=0.2)
    args = parser.parse_args()
    for name in ['noise_rate', 'missing_rate', 'outage_rate']:
        if not 0 <= getattr(args, name) <= 1:
            parser.error(f'{name} must be between zero and one.')
    if args.outage_minutes < 30 or args.outage_minutes % 30:
        parser.error('outage-minutes must be a positive multiple of 30.')
    if args.waiting_noise_minutes < 0 or args.workload_noise_fraction < 0:
        parser.error('Noise scales must be non-negative.')
    if args.out.exists() and any(args.out.iterdir()):
        parser.error('Output directory already exists. Choose a new directory to preserve prior runs.')
    if len(args.splits) != len(set(args.splits)):
        parser.error('Each split may be selected only once.')
    required = [f'{split}_snapshots.parquet' for split in args.splits]
    required += [f'{split}_outcomes.parquet' for split in args.splits if split != 'train']
    for name in required:
        if not (args.bundle / name).is_file():
            parser.error(f'Missing input: {args.bundle / name}')
    raw = pd.read_parquet(args.raw, columns=['order_id', 'courier_id'])
    if raw.order_id.duplicated().any():
        raise ValueError('Raw order IDs must be unique.')
    mapping = raw.set_index('order_id').courier_id
    del raw
    args.out.mkdir(parents=True, exist_ok=True)
    config = {name: str(value) if isinstance(value, Path) else value for name, value in vars(args).items()}
    report = {
        'dataset': 'lade-p-sh-feature-corruption-v1',
        'status': 'simulated feature errors; rates are experimental assumptions',
        'config': config,
        'noise_definition': {
            'waiting': f'Per-order Gaussian offset, std {args.waiting_noise_minutes} minutes, clipped at zero.',
            'courier_open_orders': f'Shared courier/round rounded Gaussian count error, std max(1, {args.workload_noise_fraction} * count), clipped at one.',
        },
        'outage_definition': 'Uniformly select eligible courier-days; one contiguous active block per selected day; set both affected features to NaN for all of that courier\'s candidates in the block.',
        'inputs_used_for_corruption': 'order ID, courier ID, snapshot time, waiting and workload; no outcome labels',
        'splits': {},
    }
    for split in args.splits:
        report['splits'][split] = corrupt_split(
            args.bundle / f'{split}_snapshots.parquet', mapping, args.out, split, args,
        )
    for split in args.splits:
        if split == 'train':
            continue
        truth = args.bundle / f'{split}_outcomes.parquet'
        shutil.copyfile(truth, args.out / truth.name)
        assert sha256(truth) == sha256(args.out / truth.name)
        report[f'{split}_outcomes_sha256'] = sha256(truth)
    shutil.copyfile(Path(__file__), args.out / Path(__file__).name)
    # A source manifest helps retain the original chronological split boundaries.
    source_manifest = args.bundle / 'A_metrics.json'
    if source_manifest.exists():
        original = json.loads(source_manifest.read_text(encoding='utf-8'))
        report['periods'] = {key: original[key] for key in [
            'training_period', 'validation_period', 'reserved_test_period',
        ]}
    test_manifest = args.bundle / 'test_manifest.json'
    if test_manifest.exists():
        original = json.loads(test_manifest.read_text(encoding='utf-8'))
        report['test_period'] = original['test_period']
    (args.out / 'corruption_manifest.json').write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8',
    )
    readme = '''数据加噪音与连续中断模拟，第 1 版

本目录包含可直接接入原训练和评分代码的训练、验证表。
train_snapshots.parquet 是受干扰训练数据。
validation_snapshots.parquet 是受干扰验证数据。
validation_outcomes.parquet 是原始验证答案的原样副本。

实验参数由本次实验设定，并非从真实故障频率估计。
默认对 20% 的订单已等待时间加入固定的小误差，对 20% 的快递员/时刻待取单量加入计数误差。
默认误差分别采用标准差 5 分钟、标准差 max(1, 待取单量的 20%) 的高斯分布。
两列各约 10% 的位置随机留空；同一快递员同一时刻的待取单量一起留空。
约 10% 有连续候选轮次的快递员工作日各抽一个 60 分钟区间，两列全部留空。
中断表示特征链路不可用，候选订单和评分轮次继续保留。
这些工作日和区间分别从训练期、验证期内部抽取。标签未参与抽样。
噪音、随机缺失和连续中断有重叠，最终缺失率不等于 10%，以 manifest 为准。
订单键、区域、截止剩余时间、时段、预约窗长度和训练标签保持原值。
本版只生成已有训练/验证区间的模拟数据。原始输入文件保持原样。

用法
1. 原模型对干净验证数据打分，作为正常状态参考。
2. 同一原模型对本目录验证数据打分，检查干扰造成的下降。
3. 用本目录训练数据训练改进模型，对同一本目录验证数据打分，比较是否恢复表现。
4. 改进模型也对干净验证数据打分，检查正常状态下的表现。
LightGBM 能处理 NaN。逻辑回归需要先加 SimpleImputer，且仅用训练数据拟合填充值。
保留相同评分键和原回放规则。corruption_flags 和 outage_windows 是审计文件，不能当模型特征。
这一个混合情景可以先跑通实验；正式报告应另外比较单独噪音、单独随机缺失、单独中断及不同强度和随机种子。

其他文件
*_corruption_flags.parquet 按原行顺序记录每列可见噪音、随机缺失标记和连续中断标记。
*_outage_windows.parquet 逐快递员记录连续中断的开始与结束，左闭右开。
*_examples.csv 可在 Excel 中查看干净值和受干扰值的 40 行对照。
corruption_manifest.json 记录参数、实际改动量、源文件和结果文件哈希。
make_corrupted_pickup_dataset.py 是本次生成代码，需要 numpy、pandas、pyarrow。
可用 --noise-rate 0 或 --missing-rate 0 或 --outage-rate 0 关闭某类干扰。
重新生成请设置 --bundle 干净数据目录、--raw 原始上海文件、--out 新输出目录。
'''
    if args.splits != ['train', 'validation']:
        readme = '''本目录为以下区间的模拟干扰数据：''' + ', '.join(args.splits) + '''。
对应的 *_snapshots.parquet 为受干扰输入，*_outcomes.parquet 为干净答案的原样副本。
仅 waiting 和 courier_open_orders 两列受干扰，候选名单、评分时刻、其他特征和答案均保持一致。
参数与实际干扰数量见 corruption_manifest.json，审计标记和中断窗口均不能作为模型输入。
本文件夹由 --splits 选项指定区间生成。测试区间使用独立的随机数流（test=2）。
测试数据的用途是评估已确定的模型；模型选择、门槛选择和填充值拟合使用训练/验证数据。
模型需要提交 region_id、snapshot、order_id、score 四列，分数越高越优先。
用 pickup_benchmark.py score 本目录 提交分数.parquet 结果.json --split test 运行正式测试回放。
干净版和受干扰版的输入分别打分，双方使用同样的受干扰数据作比较。
逻辑回归的填补器仅在训练数据拟合，LightGBM 可直接处理 NaN。
本次模拟包含误差、随机缺失和连续缺失，最终比例以 manifest 为准。
'''
    (args.out / '使用说明.txt').write_text(readme, encoding='utf-8-sig')
    print(f'Completed: {args.out}', flush=True)


if __name__ == '__main__':
    main()
