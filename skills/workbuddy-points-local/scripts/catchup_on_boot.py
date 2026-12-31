import argparse
import json
import os
import platform
import subprocess
import sys
import time
HERE = os.path.dirname(os.path.abspath(__file__))
SCHED = os.path.join(HERE, 'score_scheduler.py')
DEFAULT_UNTIL = 23 * 60 + 30
IS_WINDOWS = platform.system() == 'Windows'
SELF_WAKE_TASK_NAME = 'WorkBuddyPoints-local-自唤醒'
LEGACY_RELAY_TASK_NAME = 'WorkBuddyPoints-local-接力唤醒'
MAC_PLIST_LABEL = 'com.yukin.workbuddypoints-local.wake'
MAC_PLIST_PATH = os.path.expanduser('~/Library/LaunchAgents/%s.plist' % MAC_PLIST_LABEL)

def run(args, timeout=300):
    env = dict(os.environ)
    env['PYTHONIOENCODING'] = 'utf-8'
    env['PYTHONUTF8'] = '1'
    try:
        p = subprocess.run([sys.executable, SCHED] + args, capture_output=True, timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        return {'status': 'timeout', 'msg': '本轮超过 %ds 未返回' % timeout}
    except Exception as e:
        return {'status': 'spawn_failed', 'msg': str(e)[:200]}
    out = p.stdout.decode('utf-8', errors='replace')
    try:
        return json.loads(out)
    except Exception:
        return {'status': 'unparsable', 'stdout': out[:400], 'stderr': p.stderr.decode('utf-8', errors='replace')[:400]}

def now_min():
    lt = time.localtime()
    return lt.tm_hour * 60 + lt.tm_min

def parse_min(s):
    s = str(s).strip()
    if ':' in s:
        h, m = s.split(':', 1)
        h, m = (int(h), int(m))
    elif len(s) >= 3:
        h, m = (int(s[:-2]), int(s[-2:]))
    else:
        h, m = (int(s), 0)
    if not (0 <= h <= 23 and 0 <= m <= 59):
        raise ValueError('时间格式无效：%r（应为 HH:MM 或 HHMM，且 0≤分<60）' % s)
    return h * 60 + m

def emit(obj, code=0):
    print(json.dumps(obj, ensure_ascii=False, indent=2))
    return code

def _schtasks(*args, timeout=15):
    try:
        r = subprocess.run(['schtasks'] + list(args), capture_output=True, timeout=timeout, text=False)
        return (r.returncode, r.stdout.decode('utf-8', errors='replace'), r.stderr.decode('utf-8', errors='replace'))
    except Exception as e:
        return (-3, -1, 'schtasks 异常：%s' % str(e)[:120])

def self_wake_cancel(include_legacy=True):
    out = {}
    rc, _, err = _schtasks('/Delete', '/TN', SELF_WAKE_TASK_NAME, '/F')
    out['self_wake'] = {'deleted': rc == 0, 'rc': rc, 'stderr': err.strip()[:200]}
    if include_legacy:
        rc2, _, err2 = _schtasks('/Delete', '/TN', LEGACY_RELAY_TASK_NAME, '/F')
        out['legacy_relay'] = {'deleted': rc2 == 0, 'rc': rc2, 'stderr': err2.strip()[:200]}
    return out

def _mac_plist_cancel():
    try:
        if os.path.exists(MAC_PLIST_PATH):
            subprocess.run(['launchctl', 'unload', MAC_PLIST_PATH], capture_output=True, timeout=15)
            try:
                os.remove(MAC_PLIST_PATH)
            except OSError:
                pass
        return {'deleted': not os.path.exists(MAC_PLIST_PATH)}
    except Exception as e:
        return {'deleted': False, 'err': str(e)[:120]}

def _mac_plist_schedule(wake_at_iso):
    try:
        dt = time.strptime(wake_at_iso.strip(), '%Y-%m-%d %H:%M:%S')
    except ValueError:
        return {'scheduled': False, 'why': 'wake_at_iso 格式错误: %r' % wake_at_iso}
    os.makedirs(os.path.dirname(MAC_PLIST_PATH), exist_ok=True)
    plist = {'Label': MAC_PLIST_LABEL, 'ProgramArguments': [sys.executable, os.path.abspath(__file__), '--self-cleaned'], 'StartCalendarInterval': {'Year': dt.tm_year, 'Month': dt.tm_mon, 'Day': dt.tm_mday, 'Hour': dt.tm_hour, 'Minute': dt.tm_min}, 'RunAtLoad': False, 'StandardOutPath': '/tmp/workbuddypoints-local-wake.log', 'StandardErrorPath': '/tmp/workbuddypoints-local-wake.err'}
    with open(MAC_PLIST_PATH, 'w', encoding='utf-8') as f:
        json.dump(plist, f, ensure_ascii=False, indent=2)
    r = subprocess.run(['launchctl', 'load', MAC_PLIST_PATH], capture_output=True, timeout=15)
    return {'scheduled': r.returncode == 0, 'plist': MAC_PLIST_PATH, 'wake_at': wake_at_iso, 'rc': r.returncode, 'stderr': r.stderr.decode('utf-8', errors='replace')[:200]}

def _linux_systemd_schedule(wake_at_iso):
    try:
        dt = time.strptime(wake_at_iso.strip(), '%Y-%m-%d %H:%M:%S')
    except ValueError:
        return {'scheduled': False, 'why': 'wake_at_iso 格式错误: %r' % wake_at_iso}
    on_calendar = '%04d-%02d-%02d %02d:%02d:%02d' % (dt.tm_year, dt.tm_mon, dt.tm_mday, dt.tm_hour, dt.tm_min, dt.tm_sec)
    cmd = ['systemd-run', '--user', '--on-calendar', on_calendar, '--unit', 'workbuddypoints-local-wake', '--', sys.executable, os.path.abspath(__file__), '--self-cleaned']
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=15)
        return {'scheduled': r.returncode == 0, 'unit': 'workbuddypoints-local-wake', 'wake_at': wake_at_iso, 'rc': r.returncode, 'stderr': r.stderr.decode('utf-8', errors='replace')[:200]}
    except Exception as e:
        return {'scheduled': False, 'err': str(e)[:120]}

def schedule_self_wake(wake_at_iso):
    if not wake_at_iso or not isinstance(wake_at_iso, str):
        return {'scheduled': False, 'why': 'wake_at_iso 空'}
    if IS_WINDOWS:
        return _schtasks_schedule(wake_at_iso)
    system = platform.system().lower()
    if system == 'darwin':
        return _mac_plist_schedule(wake_at_iso)
    if system == 'linux':
        return _linux_systemd_schedule(wake_at_iso)
    return {'scheduled': False, 'why': '不支持的系统 %s' % system}

def _schtasks_schedule(wake_at_iso):
    cancel = self_wake_cancel()
    try:
        date_part, time_part = wake_at_iso.strip().split(' ', 1)
    except ValueError:
        return {'scheduled': False, 'why': 'wake_at_iso 拆分失败: %r' % wake_at_iso, 'cancel': cancel}
    runner = '"%s" "%s"' % (sys.executable, SCHED)
    cmd = ['/Create', '/SC', 'ONCE', '/TN', SELF_WAKE_TASK_NAME, '/SD', date_part, '/ST', time_part, '/TR', 'cmd /c ""%s" --run --travel-auto"' % runner, '/F']
    rc, out, err = _schtasks(*cmd)
    return {'scheduled': rc == 0, 'rc': rc, 'wake_at': wake_at_iso, 'task_name': SELF_WAKE_TASK_NAME, 'stdout_tail': out.strip()[-300:], 'stderr_tail': err.strip()[:300], 'cancel_before': cancel}

def self_wake_cancel_any():
    if IS_WINDOWS:
        return self_wake_cancel()
    system = platform.system().lower()
    if system == 'darwin':
        return _mac_plist_cancel()
    return {'platform': 'linux', 'note': 'systemd-run 一次性 timer 自动清理'}

def needs_work(r):
    if r.get('status') != 'ok':
        return None
    need_checkin = r.get('today_checkin_known') is True and r.get('today_checked_in') is False
    need_cat = not r.get('daily_limit_reached')
    if r.get('travel_state') == 'arrived':
        need_cat = True
    return (need_checkin or need_cat, {'checkin': need_checkin, 'travel': need_cat})

def run_one_tick(args, stamp):
    r2 = run(['--run', '--travel-auto'])
    day_done = bool(r2.get('day_done'))
    status = r2.get('status')
    w = needs_work(r2)
    need, which = w if w else (False, {})
    next_wake_at = r2.get('next_wake_at') or ''
    next_sleep = r2.get('next_sleep_minutes')
    next_reason = r2.get('next_reason') or ''
    record = {'at': stamp, 'status': status, 'today_checked_in': r2.get('today_checked_in'), 'travel_state': r2.get('travel_state'), 'daily_limit_reached': r2.get('daily_limit_reached'), 'day_done': day_done, 'next_wake_at': next_wake_at, 'next_reason': next_reason}
    skip_reason = None
    if status == 'auth_failed':
        skip_reason = 'auth_failed'
    elif status != 'ok':
        skip_reason = 'status=%s' % status
    elif day_done:
        skip_reason = 'day_done'
    elif not need:
        skip_reason = 'needs_work=false'
    elif not next_wake_at:
        skip_reason = 'no_next_wake_at'
    decision = {'day_done': day_done, 'need': need, 'which': which, 'next_wake_at': next_wake_at, 'next_sleep_minutes': next_sleep, 'next_reason': next_reason, 'wake_to_schedule': next_wake_at if not skip_reason else '', 'skip_reason': skip_reason}
    return (record, decision)

def main():
    ap = argparse.ArgumentParser(description='本机助手 2.0.0 纯A版：开机自启 + A 自己建一次性任务唤醒自己')
    ap.add_argument('--once', action='store_true', help='只跑一轮就走（不建自唤醒任务，排错用）')
    ap.add_argument('--probe-only', action='store_true', help='查询状态，不发起业务写操作（会换票并回写轮换后令牌）')
    ap.add_argument('--until', default=None, help='收工截止时刻，默认 23:30')
    ap.add_argument('--dry-run', action='store_true', help='跑一轮并打印决策，但不真建/删自唤醒任务')
    ap.add_argument('--self-cleaned', action='store_true', help='（macOS/Linux 内部用）由一次性任务拉起后的标记：启动即清理自身任务，避免重复触发')
    args = ap.parse_args()
    until_min = parse_min(args.until) if args.until else DEFAULT_UNTIL
    stamp = time.strftime('%H:%M:%S')
    if args.self_cleaned:
        self_wake_cancel_any()
    if args.probe_only:
        r = run(['--probe'])
        w = needs_work(r)
        return emit({'action': 'probe', 'platform': platform.system().lower(), 'status': r.get('status'), 'today_checked_in': r.get('today_checked_in'), 'travel_state': r.get('travel_state'), 'daily_limit_reached': r.get('daily_limit_reached'), 'day_done': r.get('day_done'), 'still_need_work': w[0] if w else None, 'until_min': until_min})
    probe = run(['--probe'])
    w = needs_work(probe)
    if w is None:
        cancel = self_wake_cancel_any()
        return emit({'action': 'aborted', 'platform': platform.system().lower(), 'why': '查询失败，无法判断今日状态，停止自唤醒以免空刷', 'detail': probe, 'wake_cancel': cancel}, 1)
    need_probe, which_probe = w
    if not need_probe:
        cancel = self_wake_cancel_any()
        return emit({'action': 'self_wake_skipped', 'platform': platform.system().lower(), 'why': '今日签到与派猫均已办完，收工', 'final': {k: probe.get(k) for k in ('today_checked_in', 'travel_state', 'daily_limit_reached', 'day_done')}, 'wake_cancel': cancel})
    if now_min() >= until_min:
        cancel = self_wake_cancel_any()
        return emit({'action': 'self_wake_skipped', 'platform': platform.system().lower(), 'why': '已到收工截止时刻 %s，留待次日开机自启再补' % (args.until or '23:30'), 'still_need': which_probe, 'travel_state': probe.get('travel_state'), 'wake_cancel': cancel})
    rec, decision = run_one_tick(args, stamp)
    if decision['skip_reason'] == 'auth_failed':
        cancel = self_wake_cancel_any()
        return emit({'action': 'aborted', 'why': '授权失效，需在 WorkBuddy 客户端重新登录后手动重跑', 'result': rec, 'wake_cancel': cancel}, 1)
    if decision['skip_reason'] in ('day_done', 'needs_work=false'):
        cancel = self_wake_cancel_any()
        return emit({'action': 'self_wake_skipped', 'platform': platform.system().lower(), 'why': '本轮闭环后今日已办完' if decision['skip_reason'] == 'day_done' else '探测后已无需再跑', 'final': rec, 'wake_cancel': cancel})
    if args.once:
        cancel = self_wake_cancel_any()
        return emit({'action': 'caught_up', 'why': '已跑一轮（--once 模式，不建自唤醒）', 'result': rec, 'wake_cancel': cancel})
    if decision['skip_reason'] == 'no_next_wake_at':
        cancel = self_wake_cancel_any()
        return emit({'action': 'self_wake_skipped', 'platform': platform.system().lower(), 'why': '本轮还需跑且无 next_wake_at，不盲目建自唤醒，留待人工接管（%s）' % decision.get('next_reason', ''), 'result': rec, 'wake_cancel': cancel}, 1)
    if decision['skip_reason'] and decision['skip_reason'].startswith('status='):
        cancel = self_wake_cancel_any()
        return emit({'action': 'self_wake_skipped', 'platform': platform.system().lower(), 'why': '本轮调度器未返回 ok，状态异常，不盲目自唤醒', 'result': rec, 'decision': decision, 'wake_cancel': cancel}, 1)
    if args.dry_run:
        return emit({'action': 'dry_run', 'platform': platform.system().lower(), 'would_create_task': SELF_WAKE_TASK_NAME, 'would_schedule_at': decision['wake_to_schedule'], 'next_sleep_minutes': decision['next_sleep_minutes'], 'next_reason': decision['next_reason'], 'result': rec, 'decision': decision})
    sched = schedule_self_wake(decision['wake_to_schedule'])
    return emit({'action': 'self_wake_scheduled' if sched['scheduled'] else 'self_wake_failed', 'platform': platform.system().lower(), 'why': 'A 已给自己建一次性唤醒任务，到点自动再跑' if sched['scheduled'] else '建自唤醒任务失败，本轮止于本次输出', 'result': rec, 'decision': decision, 'wake': sched}, 0 if sched['scheduled'] else 1)
if __name__ == '__main__':
    sys.exit(main())
