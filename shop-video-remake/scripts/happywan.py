#!/usr/bin/env python3
"""ViralTok HappyWan: quote, bounded submission and query-only recovery."""
import argparse
import hashlib
import json
import math
import os
import subprocess
import time
from decimal import Decimal
from pathlib import Path

from viraltok_client import Client

MODEL = 'happywan'
TIER = 'happywan-720p'
FAILED = {'failed', 'cancelled', 'canceled', 'error'}


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def save(path, data):
    tmp = path.with_suffix('.tmp')
    with tmp.open('w', encoding='utf-8') as out:
        json.dump(data, out, ensure_ascii=False, indent=2)
        out.flush()
        os.fsync(out.fileno())
    tmp.replace(path)


def money(value):
    amount = Decimal(str(value))
    if not amount.is_finite() or amount < 0:
        raise ValueError('金额无效')
    return amount


def rate(catalog):
    for model in catalog:
        if model.get('model_name') == MODEL:
            for item in model['billings']:
                if item['model_name'] == TIER and item['price_mode'] == 'per_second':
                    price = money(item['unit_price'])
                    if price > 0:
                        return price
    raise ValueError('未找到 HappyWan 720p 按秒价格，停止提交')


def checked_path(root, file, extensions):
    path = (root / file).resolve()
    if Path(file).is_absolute() or not path.is_relative_to(root) or path.suffix.lower() not in extensions or not path.is_file():
        raise ValueError('参考素材须为本项目内有效的本地媒体文件')
    return path


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def signing(job, root):
    photos = {f: checked_path(root, f, {'.png', '.jpg', '.jpeg', '.webp'})
              for s in job['segments'] for f in s['images']}
    assets = {name: digest(path) for name, path in photos.items()}
    payload = json.dumps([TIER, job, assets], sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode()).hexdigest(), photos, assets


def audio_sample(root, args):
    if args.voice_file:
        return checked_path(root, args.voice_file, {'.mp3', '.wav', '.m4a'})
    if not args.voice_from:
        return None
    start, duration = args.voice_from
    if not (math.isfinite(start) and start >= 0 and math.isfinite(duration) and duration > 0):
        raise ValueError('音色取样起点和时长无效')
    from workflow import binpath, probe
    binary = binpath('ffmpeg')
    source = probe(root / 'clips/s1.mp4')
    if not source['audio'] or start + duration > source['duration'] + 0.05:
        raise ValueError('首段无可用音轨或取样超出首段')
    path = root / 'happywan/voice.mp3'
    subprocess.run([str(binary), '-nostdin', '-v', 'error', '-y', '-ss', str(start),
                    '-i', str(root / 'clips/s1.mp4'), '-vn', '-t', str(duration), '-ac', '1',
                    '-ar', '44100', '-c:a', 'libmp3lame', '-b:a', '160k', str(path)], check=True)
    if path.stat().st_size < 1000:
        raise ValueError('没有截到音色样本')
    return path


def collect(client, state, path, timeout):
    deadline = time.monotonic() + timeout
    for r in state['orders']:
        if r.get('clip') != f"clips/s{int(r['id'])}.mp4":
            raise ValueError('订单目录不匹配')
    pending = [r for r in state['orders'] if r.get('task_id')
               and r['status'] not in FAILED and not r.get('sha256')]
    for r in state['orders']:
        if r.get('sha256') and not (path.parent.parent / r['clip']).exists():
            del r['sha256']
            pending.append(r)
    while pending:
        for row in pending.copy():
            result = client.query(row['task_id'])
            status = result['status']
            previous = row['status']
            row['status'] = status
            if 'cost' in result and result['cost'] is not None:
                row['cost'] = str(money(result['cost']))
            row['progress'] = result.get('progress')
            if previous != status:
                print(f"s{row['id']} {status}", flush=True)
            if status == 'completed':
                target = path.parent.parent / row['clip']
                client.download(result['result']['video_url'], target)
                row['sha256'] = digest(target)
                pending.remove(row)
            if status in FAILED:
                pending.remove(row)
            save(path, state)
        if pending and time.monotonic() >= deadline:
            raise ValueError('仍在生成，请用 resume 继续查询')
        if pending:
            time.sleep(10)
    for r in state['orders']:
        if not r.get('task_id'):
            raise ValueError(f"s{r['id']} 提交结果未知，先核对控制台，不重发")
        if r['status'] in FAILED:
            raise ValueError(f"s{r['id']} 生成失败，不会自动返工")
        if digest(path.parent.parent / r['clip']) != r['sha256']:
            raise ValueError(f"s{r['id']} 文件已变更，请核对原片")
    print('已取回', len(state['orders']), '段，记录费用',
          sum(money(r.get('cost', r['reserved'])) for r in state['orders']), 'JimiCoin', flush=True)


def execute(args, client):
    root = args.job.resolve().parent
    path = root / 'happywan/state.json'
    if args.action == 'resume':
        if not path.is_file():
            raise ValueError('当前目录没有已有订单')
        return collect(client, read(path), path, args.timeout)

    job = read(args.job)
    parts = job['segments']
    if not parts or any(type(s['seconds']) is not int or not 4 <= s['seconds'] <= 45 for s in parts):
        raise ValueError('HappyWan 仅接受 4–45 秒整数段')
    from workflow import validate
    if args.action == 'quote':
        validate(job, root, ready=False)
        price = rate(read(args.catalog)['data']['list'] if args.catalog else client.catalog())
        seconds = sum(s['seconds'] for s in parts)
        print(json.dumps(dict(model=TIER, seconds=seconds, rate=str(price), unit='JimiCoin',
                              total=str(price * seconds), opening=str(price * parts[0]['seconds']),
                              offline=bool(args.catalog)), ensure_ascii=False))
        return

    validate(job, root, ready=True)
    for i, part in enumerate(parts, 1):
        if part['id'] != i or part['mode'] not in ('first_frame', 'reference'):
            raise ValueError('请检查分段顺序和输入模式')
        if not 1 <= len(part['images']) <= (1 if part['mode'] == 'first_frame' else 50):
            raise ValueError('首帧模式仅用一图，参考图模式需要 1–50 张图')
        if not 1 <= len(part['prompt'].strip()) <= 20000:
            raise ValueError('提示词长度无效')
    signed, photos, hashes = signing(job, root)
    state = read(path) if path.exists() else {'signature': signed, 'orders': []}
    if state['signature'] != signed:
        raise ValueError('素材或计划与已有订单不符，请用原项目 resume，变更版另建项目')
    cap = money(args.approve_cost)
    orders = state['orders']
    if orders:
        collect(client, state, path, args.timeout)
    if args.opening_only:
        parts = parts[:1]
    if len(orders) >= len(parts):
        return
    clips = root / 'clips'
    clips.mkdir(exist_ok=True)
    if any((clips / f"s{s['id']}.mp4").exists() for s in parts[len(orders):]):
        raise ValueError('已有未登记的片段，请核对项目，避免重复下单')

    def budget():
        price = rate(client.catalog())
        spent = sum(max(money(r['reserved']), money(r.get('cost', 0))) for r in orders)
        remaining = price * sum(s['seconds'] for s in parts[len(orders):])
        if cap < spent + remaining or money(client.balance()) < remaining:
            raise ValueError('预算或可用余额不足，请核对已完成订单和剩余报价')
        return price

    price = budget()
    uploads = {}
    voice = None
    for part in parts[len(orders):]:
        i = part['id']
        if i == 2:
            price = budget()
        if i > 1 and part['mode'] == 'reference' and voice is None:
            sample = audio_sample(root, args)
            sample_id = digest(sample) if sample else None
            if state.get('voice', sample_id) != sample_id:
                raise ValueError('续跑的音色样本与已提交版本不符')
            state['voice'] = sample_id
            voice = client.upload(sample) if sample else False
        prompt = part['prompt']
        params = dict(model=MODEL, resolution='720p', aspect_ratio='9:16', duration=part['seconds'],
                      generate_audio=True, watermark=False)
        refs = []
        for name in part['images']:
            if digest(photos[name]) != hashes[name]:
                raise ValueError('提交前参考图发生变化')
            if name not in uploads:
                uploads[name] = client.upload(photos[name])
            refs.append(uploads[name])
        if part['mode'] == 'first_frame':
            params['first_frame_url'] = refs[0]
        else:
            params.update(images=refs, omni_reference_task_type='reference')
            if i > 1 and voice:
                params['audios'] = [voice]
                prompt += '\n@音频1 只参考音色和口音，忽略样本原词，仅用目标语言说本段指定台词。'
        if len(prompt) > 20000:
            raise ValueError('附加音色说明后提示词过长')
        params['prompt'] = prompt
        # Save before each paid request. An interrupted or ambiguous POST cannot be retried.
        row = dict(id=i, seconds=part['seconds'], status='unknown', clip=f'clips/s{i}.mp4',
                   reserved=str(price * part['seconds']), budget=str(cap))
        orders.append(row)
        save(path, state)
        result = client.create(params)
        if not result.get('task_id'):
            raise ValueError('未收到任务号，请在控制台核实，不可重新提交')
        row.update(task_id=result['task_id'], status=result.get('status', 'queued'))
        save(path, state)
        row['cost'] = str(money(result.get('cost', row['reserved'])))
        save(path, state)
        print(f"s{i} {row['status']} {row['cost']} JimiCoin", flush=True)
        if row['status'] in FAILED:
            raise ValueError(f's{i} 生成失败，请先用 resume 查询其它已受理任务')
        if i == 1:
            collect(client, state, path, args.timeout)
        elif i < len(parts) and money(row['cost']) > money(row['reserved']):
            price = budget()
    if len(parts) > 1:
        collect(client, state, path, args.timeout)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('job', type=Path)
    cmd = p.add_subparsers(dest='action', required=True)
    cmd.add_parser('quote').add_argument('--catalog', type=Path)
    submit = cmd.add_parser('submit')
    submit.add_argument('--approve-cost', required=True, type=str)
    submit.add_argument('--opening-only', action='store_true')
    voice = submit.add_mutually_exclusive_group()
    voice.add_argument('--voice-from', type=float, nargs=2, metavar=('START', 'DURATION'))
    voice.add_argument('--voice-file', type=Path)
    for sp in (submit, cmd.add_parser('resume')):
        sp.add_argument('--timeout', type=int, default=2400)
    args = p.parse_args()
    if args.action == 'quote':
        return execute(args, Client())
    folder = args.job.resolve().parent / 'happywan'
    folder.mkdir(exist_ok=True)
    with (folder / 'lock').open('a+b') as lock:
        if os.name == 'nt':
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        execute(args, Client())


if __name__ == '__main__':
    try:
        main()
    except ValueError as exc:
        raise SystemExit(str(exc))
    except Exception as exc:
        raise SystemExit(f'{type(exc).__name__}，请核对输入和订单记录，已有订单可用 resume 查回')
