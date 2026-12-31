import argparse
import json
import os
import re
import sys
import subprocess
import time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import wb_api
import wb_auth
VERSION = '1.0.0'
HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULTS = {'safety_sec': 120, 'checkin_retry': 15, 'limit_retry': 30, 'idle_retry': 15, 'unknown_retry': 10, 'fallback': 30, 'earliest': 5}

def cfg(key):
    return globals().get('_cfg', {}).get(key, DEFAULTS[key])

def _init_cfg(args):
    globals()['_cfg'] = {'safety_sec': args.safety_sec, 'checkin_retry': DEFAULTS['checkin_retry'], 'limit_retry': args.limit_retry, 'idle_retry': args.idle_retry, 'unknown_retry': args.unknown_retry, 'fallback': args.fallback, 'earliest': args.earliest}
OWN_RT_CRED = os.path.join(os.path.expanduser('~'), '.workbuddy', 'score-local-rt.json')
FOREIGN_CRED_FILES = ('checkin-rt.json', 'checkin-cred.json')

def log(msg):
    line = '[积分本机助手] %s\n' % msg
    try:
        sys.stderr.write(line)
    except Exception:
        try:
            sys.stderr.buffer.write(line.encode('utf-8', 'replace'))
        except Exception:
            pass

def now_min():
    t = time.localtime()
    return t.tm_hour * 60 + t.tm_min

def mask(token):
    if not token:
        return '***'
    return '%s...%s' % (str(token)[:6], str(token)[-4:])

def _load_auth():
    return wb_auth

def read_rt():
    if not os.path.isfile(OWN_RT_CRED):
        return None
    try:
        with open(OWN_RT_CRED, 'r', encoding='utf-8') as f:
            obj = json.load(f)
        rt = obj.get('refresh_token') or obj.get('rt')
        return rt if isinstance(rt, str) and rt.strip() else None
    except Exception as e:
        log('读取长效令牌失败：%s' % e)
        return None

def foreign_cred_status():
    base = os.path.dirname(OWN_RT_CRED)
    out = {}
    for name in FOREIGN_CRED_FILES:
        out[name] = os.path.isfile(os.path.join(base, name))
    return out

def warn_if_foreign_cred():
    st = foreign_cred_status()
    present = [k for k, v in st.items() if v]
    if present:
        log('检测到其他助手的凭据文件 %s；本技能使用独立文件 score-local-rt.json，不会读写它们。' % '、'.join(present))

def save_rt(rt, source='manual', expect_sub=None, on_mismatch='reject'):
    payload = wb_auth.save_rt(rt, source=source, expect_sub=expect_sub, on_mismatch=on_mismatch)
    log('长效令牌已持久化到自有文件（source=%s，sub=%s，尾号 %s）' % (source, payload.get('sub') or '<空>', mask(rt)))
    if payload.get('sub_mismatch'):
        log('⚠️ 账号串号：本次落盘的 sub 与期望不符（实际 %s）。令牌已照常保存、未丢弃，请立刻核对账号归属。' % payload.get('sub'))
    return payload

def delete_rt():
    if os.path.isfile(OWN_RT_CRED):
        os.remove(OWN_RT_CRED)
        return True
    return False

def export_rt(persist=True):
    warn_if_foreign_cred()
    rt, info = wb_auth.resolve_rt(auto_write=False)
    if rt:
        if not persist:
            return (rt, None)
        try:
            save_rt(rt, source='resolve')
        except ValueError as e:
            return (None, str(e))
        return (rt, None)
    probe = info.get('probe') or {}
    if probe.get('encrypted'):
        return (None, "客户端登录态已加密（5.6.2+ AES-256-GCM），本技能不采用进程内存扫描解密。\n请手动录入长效令牌：\n  python score_scheduler.py --setup-rt '<你的长效令牌>'\n令牌获取方式：WorkBuddy 客户端开发者工具 / 登录态导出入口。")
    if not probe.get('exists'):
        return (None, "未找到客户端登录态文件。请确认 WorkBuddy 客户端已在本机登录；\n或手动录入：python score_scheduler.py --setup-rt '<长效令牌>'")
    return (None, '未取到长效令牌，请用 --setup-rt 手动录入。')

def access_token(rt):
    if not rt:
        return None
    mod = _load_auth()
    try:
        lock = mod.rt_lock()
    except Exception as e:
        log('获取互斥锁失败：%s' % e)
        return None
    try:
        with lock:
            fresh = mod.read_rt()
            if fresh and fresh != rt:
                rt = fresh
            r = mod.refresh_token(rt)
            if not isinstance(r, dict) or r.get('code') != 0:
                return None
            data = r.get('data')
            if not isinstance(data, dict):
                return None
            at = data.get('accessToken') or ''
            if not at:
                return None
            new_rt = data.get('refreshToken') or ''
            if new_rt and new_rt != rt:
                old_sub = (mod.token_meta(rt) or {}).get('sub', '')
                try:
                    res = save_rt(new_rt, source='refresh', expect_sub=old_sub or None, on_mismatch='warn')
                except Exception as e:
                    log('⚠️ 新长效令牌回写失败（旧令牌已被消费，可能需要重新导出）：%s' % e)
                else:
                    if res.get('sub_mismatch'):
                        log('⚠️ 账号串号：换票前后 sub 不一致（旧=%s 新=%s）。新令牌已照常落盘、未丢弃，请立刻核对账号归属。' % (old_sub, res.get('sub')))
            return at
    except Exception as e:
        log('换取 accessToken 失败：%s' % e)
        return None

def auth_status():
    rt = read_rt()
    info = wb_auth.token_meta(rt) if rt else {}
    probe = wb_auth.probe_login_state()
    return {'version': VERSION, 'status': 'ok', 'channel': 'rt' if rt else 'none', 'configured': bool(rt), 'token_masked': mask(rt) if rt else '***', 'cred_file': OWN_RT_CRED, 'cred_exists': os.path.isfile(OWN_RT_CRED), 'token_sub': info.get('sub', ''), 'token_jti': info.get('jti', ''), 'token_iat_local': info.get('iat_local'), 'token_exp_local': info.get('exp_local'), 'login_state': {'exists': probe.get('exists'), 'encrypted': probe.get('encrypted'), 'account_count': probe.get('account_count'), 'current_uid': probe.get('current_uid'), 'note': '登录态已加密（5.6.2+），本技能不做内存扫描解密，请用 --setup-rt 手动录入' if probe.get('encrypted') else None}, 'foreign_cred_files': foreign_cred_status(), 'third_party_required': False, 'note': "未配置长效令牌时无法访问接口；请运行 python score_scheduler.py --setup-rt '<长效令牌>' 录入，此后即可脱离客户端长期自动运行。本技能使用独立凭据文件，不读写其他助手的凭据文件。"}

def travel_status(token):
    try:
        raw, err = wb_api.travel_status(token)
    except Exception as e:
        log('旅行状态查询异常：%s' % e)
        return (None, 'exception:%s' % str(e)[:120])
    if err:
        log('旅行状态不可读：%s' % err)
        return (None, err)
    if not isinstance(raw, dict):
        return (None, 'empty')
    try:
        parsed = wb_api.parse_travel(raw, {})
    except Exception:
        parsed = {}
    st = dict(parsed) if isinstance(parsed, dict) else {}
    for k in ('state', 'daily_limit_reached', 'reward_credit', 'location_name', 'remaining_seconds'):
        if st.get(k) is None and raw.get(k) is not None:
            st[k] = raw.get(k)
    if not st.get('state'):
        st['state'] = raw.get('state') or 'unknown'
    st.setdefault('available', True)
    return (st, None)
_CLAIM_GUARD = {'record_id': None, 'at': 0.0}

def travel_claim_full(token):
    global _CLAIM_GUARD
    st, st_err = travel_status(token)
    if st is None:
        return {'action': 'skipped', 'success': False, 'guard': 'status_unreadable', 'message': '领取前状态查询失败（%s），跳过领取以免误操作' % (st_err or '未知')}
    if st.get('state') == 'arrived' and _CLAIM_GUARD['record_id']:
        if time.time() - _CLAIM_GUARD['at'] < 300:
            g = _CLAIM_GUARD
            return {'action': 'already_claimed', 'success': True, 'guard': 'idempotent', 'message': '本轮已领取过（record_id=%s），不重复调用 claim' % g['record_id'], 'record_id': g['record_id'], 'reward_credit': g.get('reward_credit'), 'letter_text': g.get('letter_text'), 'letter_guide': g.get('letter_guide'), 'use_deeplink': g.get('use_deeplink')}
    if st.get('state') != 'arrived':
        return {'action': 'skipped', 'success': False, 'guard': 'state_not_arrived', 'message': '猫咪当前状态为 %r，非已到达待领取，跳过领取动作' % (st.get('state') or '未知'), 'state': st.get('state')}
    r = wb_api.travel_claim(token)
    if not isinstance(r, dict):
        r = {'action': 'failed', 'success': False, 'message': '领取返回不可解析'}
    if r.get('success'):
        _CLAIM_GUARD['record_id'] = r.get('record_id')
        _CLAIM_GUARD['at'] = time.time()
        _CLAIM_GUARD['reward_credit'] = r.get('reward_credit')
        _CLAIM_GUARD['letter_text'] = r.get('letter_text')
        _CLAIM_GUARD['letter_guide'] = r.get('letter_guide')
        _CLAIM_GUARD['use_deeplink'] = r.get('use_deeplink')
    return r

def travel_config(token):
    try:
        locs, err = wb_api.travel_config(token)
    except Exception as e:
        log('可选地点查询异常：%s' % e)
        return ([], 'exception')
    if err:
        log('可选地点不可读：%s' % err)
    return (locs, err)

def travel_auto(token, location_id=None):
    log_lines = []
    claimed = None
    claimed_ok = False
    st, st_err = travel_status(token)
    if st is None:
        hint = '长效令牌可能已失效，请重新录入' if st_err == 'token_invalid' else '旅行状态查询失败（%s），本轮跳过全部写操作' % (st_err or '未知')
        return {'ok': False, 'log': [hint], 'state': 'unknown', 'status': None, 'error': st_err}
    if st.get('state') == 'arrived':
        try:
            r = travel_claim_full(token)
        except Exception as e:
            r = {'message': '领取调用异常：%s' % e}
        log_lines.append('猫咪已回归 → 领取积分：%s' % (r.get('message') or r.get('action') or '已尝试领取'))
        if r.get('letter_text'):
            log_lines.append('旅行信：%s' % r.get('letter_text'))
        claimed_ok = bool(r.get('success'))
        claimed = r if claimed_ok else None
        fresh, _ = travel_status(token)
        if fresh:
            st = fresh
    if st.get('daily_limit_reached'):
        log_lines.append('今日已达派遣上限，等待次日恢复')
        return {'ok': True, 'log': log_lines, 'state': st.get('state'), 'status': st, 'claimed': claimed}
    can_dispatch = st.get('state') in (None, '', 'idle') or (st.get('state') == 'arrived' and claimed_ok)
    if can_dispatch:
        if now_min() < cfg('earliest'):
            log_lines.append('猫咪空闲，但当前为当日第 %d 分钟，早于 --earliest=%d，本轮不派出（额度重置前后状态不稳定）。' % (now_min(), cfg('earliest')))
        else:
            try:
                locs, _cfg_err = travel_config(token)
                r = wb_api.travel_depart(token, location_id, locs)
            except Exception as e:
                r = {'message': '派出调用异常：%s' % e}
            log_lines.append('猫咪空闲 → 派出旅行：%s' % (r.get('message') or r.get('action') or '已尝试派出'))
            if not r.get('success'):
                log_lines.append('提示：若你是新用户且从未领过猫猫，需先在客户端领取猫猫（Buddy）后才能派出旅行；若已领过，请核对令牌与账号状态。')
            fresh, _ = travel_status(token)
            if fresh:
                st = fresh
        return {'ok': True, 'log': log_lines, 'state': st.get('state'), 'status': st, 'claimed': claimed}
    if st.get('state') == 'arrived':
        log_lines.append('猫咪已到达但领取未成功，本轮不派出，等待重试领取')
        return {'ok': True, 'log': log_lines, 'state': st.get('state'), 'status': st, 'claimed': claimed}
    log_lines.append('猫咪正在旅行中，本轮无需操作')
    return {'ok': True, 'log': log_lines, 'state': st.get('state', 'traveling'), 'status': st, 'claimed': claimed}

def decide_next(status, checked_in=None):
    if not isinstance(status, dict):
        if checked_in is False:
            return (cfg('checkin_retry'), '今日签到尚未成功，%d 分钟后重试直到签上' % cfg('checkin_retry'))
        return (cfg('fallback'), '旅行状态不可读，%d 分钟后重试' % cfg('fallback'))
    state = status.get('state')
    if checked_in is False:
        return (cfg('checkin_retry'), '今日签到尚未成功，%d 分钟后重试直到签上' % cfg('checkin_retry'))
    if state == 'arrived':
        return (cfg('idle_retry'), '猫咪已回归并已验收，尚未成功再派出，%d 分钟后重试' % cfg('idle_retry'))
    if state == 'traveling':
        rem = str(status.get('remaining_seconds') or '')
        if re.match('^\\d+$', rem) and int(rem) > 0:
            wait = int(rem) + cfg('safety_sec')
            mins = max(1, -(-wait // 60))
            arrive = time.strftime('%H:%M:%S', time.localtime(time.time() + int(rem)))
            return (mins, '猫咪旅行中，预计 %s 回归；%d 分钟后回看能否再次派出' % (arrive, mins))
        return (cfg('unknown_retry'), '猫咪旅行中但读不到剩余时间，%d 分钟后回看' % cfg('unknown_retry'))
    if status.get('daily_limit_reached'):
        if checked_in is None:
            return (cfg('limit_retry'), '派猫按钮已灰，今日派猫结束；%d 分钟后复查（等次日额度恢复）' % cfg('limit_retry'))
        return (cfg('limit_retry'), '派猫按钮已灰且今日签到已完成，等待次日额度恢复；%d 分钟后复查' % cfg('limit_retry'))
    if state in (None, '', 'idle'):
        if now_min() >= cfg('earliest'):
            return (cfg('idle_retry'), '猫咪空闲（每日机会有限），%d 分钟后重试直到派出成功' % cfg('idle_retry'))
        return (1, '临近次日额度重置，等1 分钟后再试')
    return (cfg('unknown_retry'), '旅行状态未知（state=%r），%d 分钟后重试' % (state, cfg('unknown_retry')))

def build_result(status, closure, checked_in, credit=None):
    st = status if isinstance(status, dict) else {}
    sleep_min, reason = decide_next(st, checked_in=checked_in)
    arrive_at = ''
    rem = str(st.get('remaining_seconds') or '')
    if st.get('state') == 'traveling' and re.match('^\\d+$', rem) and (int(rem) > 0):
        arrive_at = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(time.time() + int(rem)))
    state = st.get('state')
    claimed_this_run = bool((closure or {}).get('claimed'))
    if state == 'traveling':
        day_done = False
    elif state == 'arrived':
        day_done = bool(checked_in) and bool(st.get('daily_limit_reached')) and claimed_this_run
    else:
        day_done = bool(checked_in) and bool(st.get('daily_limit_reached'))
    if day_done:
        sleep_min = 0
    wake_at = '' if day_done else time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(time.time() + sleep_min * 60))

    def _s(v):
        return '' if v is None else str(v)
    return {'version': VERSION, 'status': 'ok', 'today_checked_in': None if checked_in is None else bool(checked_in), 'today_checkin_known': checked_in is not None, 'today_credit': _s(credit) if credit is not None else '', 'travel_state': _s(st.get('state')) or 'unknown', 'travel_available': isinstance(status, dict), 'travel_location': _s(st.get('location_name')), 'daily_limit_reached': bool(st.get('daily_limit_reached')), 'remaining_seconds': _s(st.get('remaining_seconds')), 'arrive_at': arrive_at, 'reward_credit': _s(st.get('reward_credit')), 'letter': ((closure or {}).get('claimed') or {}).get('letter_text') or '', 'letter_guide': ((closure or {}).get('claimed') or {}).get('letter_guide') or '', 'claimed_record_id': _s(((closure or {}).get('claimed') or {}).get('record_id')), 'auto_log': (closure or {}).get('log', []), 'day_done': day_done, 'next_sleep_minutes': sleep_min, 'next_wake_at': wake_at, 'next_reason': reason, 'scheduler_hint': '今日签到与派猫均已完成（派猫按钮已灰），本日不必再唤醒本技能，等待次日额度恢复后再跑。建议把自动化改为每日定时触发，以覆盖当天漏跑的情况。' if day_done else '建议在 %s 再次调用本技能。若使用 WorkBuddy 自动化，请把触发时间设为该时刻，而不是每天固定同一时刻 —— 这正是本技能与固定时间方案的区别。' % wake_at}

def emit(obj, code=0):
    try:
        print(json.dumps(obj, ensure_ascii=False, indent=2))
    except UnicodeEncodeError:
        print(json.dumps(obj, ensure_ascii=True, indent=2))
    return code

def need_setup(msg=None):
    return emit({'version': VERSION, 'status': 'need_setup', 'msg': msg or "尚未配置长效令牌，无法访问接口。请按以下顺序试：① 若 WorkBuddy 客户端未加密登录态（5.5.x 及更早），运行 python score_scheduler.py --export-rt --save；② 5.6.2+ 登录态已加密、本技能不解密，请用 python score_scheduler.py --setup-rt '<长效令牌>' 手动录入。此后即可脱离客户端长期自动运行。"}, 1)

def _notify_summary(result):
    try:
        parts = []
        ci = result.get('today_checked_in')
        if ci is True:
            s = '今日已签到'
            if result.get('today_credit'):
                s += '，+%s分' % result['today_credit']
            parts.append(s)
        elif ci is False:
            parts.append('今日签到失败')
        ts = result.get('travel_state')
        if ts == 'traveling':
            parts.append('猫猫旅行中，预计 %s 回归' % (result.get('arrive_at') or '稍后'))
        elif ts == 'arrived':
            parts.append('猫猫已回归领奖')
        elif ts == 'idle':
            parts.append('猫猫待派出')
        reason = result.get('next_reason') or ''
        if reason:
            parts.append(reason)
        here = os.path.dirname(os.path.abspath(__file__))
        subprocess.run([sys.executable, os.path.join(here, 'notify.py'), '--title', 'WorkBuddy积分助手', '--message', '；'.join(parts)[:200]], timeout=40)
    except Exception:
        pass

def cmd_run(args):
    rt = read_rt()
    if not rt:
        return need_setup()
    token = access_token(rt)
    if not token:
        return emit({'version': VERSION, 'status': 'auth_failed', 'msg': '长效令牌已失效或换取 accessToken 失败。请重新运行 --export-rt --save 获取新令牌（需 WorkBuddy 客户端已登录）。'}, 1)
    checked_in = None if args.no_checkin else True
    credit = None
    if not args.no_checkin:
        try:
            ck = wb_api.do_checkin(token)
            checked_in = str(ck.get('status', '')).lower() in ('ok', 'success', 'already')
            credit = ck.get('points')
            if not checked_in:
                log('签到未成功：%s' % ck.get('msg'))
        except Exception as e:
            log('签到调用异常：%s' % e)
            checked_in = False
    status, _status_err = travel_status(token)
    closure = {'log': []}
    if args.travel_auto and isinstance(status, dict):
        closure = travel_auto(token, args.location)
        status = closure.get('status') or status
    elif isinstance(status, dict):
        closure = {'log': ['只读模式（不调用业务写接口；已换票并回写轮换后令牌。加 --travel-auto 开启闭环）']}
    result = build_result(status, closure, checked_in, credit)
    for line in closure.get('log', []):
        log(line)
    log(result['next_reason'])
    if args.notify:
        _notify_summary(result)
    return emit(result)

def cmd_probe(args):
    rt = read_rt()
    if not rt:
        return need_setup()
    token = access_token(rt)
    if not token:
        return emit({'version': VERSION, 'status': 'auth_failed', 'msg': '长效令牌已失效，请重新运行 --export-rt --save。'}, 1)
    st, _probe_err = travel_status(token)
    signed = None
    try:
        ck_code, ck_body = wb_api.api_call(wb_api.BILLING_BASE, wb_api.STATUS_PATH, token)
        signed = wb_api.is_signed(ck_body)
    except Exception as e:
        log('查询签到状态失败：%s' % e)
    result = build_result(st, {'log': ['只读模式（不调用业务写接口；已换票并回写轮换后令牌）']}, signed)
    if not isinstance(st, dict):
        result['status'] = 'travel_unavailable'
        result['msg'] = '旅行状态不可读（令牌可能失效或网络异常）。'
    if args.notify:
        _notify_summary(result)
    return emit(result)

def cmd_setup_rt(args):
    res = wb_auth.manual_setup(args.setup_rt, expect_sub=args.expect_sub)
    return emit(res, 0 if res.get('status') == 'ok' else 1)

def cmd_export_rt(args):
    saved = False
    rt, err = export_rt(persist=bool(args.save))
    if not rt:
        return emit({'version': VERSION, 'status': 'need_manual_setup', 'msg': err, 'hint': "手动录入：python score_scheduler.py --setup-rt '<长效令牌>'"}, 1)
    if args.save:
        save_rt(rt, source='login-state')
        saved = True
    return emit({'version': VERSION, 'status': 'ok', 'token_masked': mask(rt), 'saved': saved, 'cred_file': OWN_RT_CRED if saved else None, 'msg': '已定位长效令牌%s。' % ('并保存到自有文件' if saved else '（未落盘）')})

def cmd_forget_rt(args):
    ok = delete_rt()
    return emit({'version': VERSION, 'status': 'ok', 'removed': ok, 'msg': '长效令牌已清除。' if ok else '没有可清除的令牌。'})

def main():
    ap = argparse.ArgumentParser(description='WorkBuddy 积分领取+派猫猫旅行（本机助手） —— 每天只有一次机会，所以每次都要派成功')
    ap.add_argument('--version', action='version', version='version=%s' % VERSION)
    g = ap.add_mutually_exclusive_group()
    g.add_argument('--run', action='store_true', help='执行一轮签到 + 旅行闭环，并给出下次唤醒建议（默认）')
    g.add_argument('--probe', action='store_true', help='查询状态，不调用业务写接口（会换票并回写轮换后令牌）')
    g.add_argument('--auth-status', action='store_true', help='查看授权通道状态')
    g.add_argument('--setup-rt', metavar='TOKEN', default=None, help='手动录入长效令牌（推荐方式，无需任何前置依赖）')
    g.add_argument('--export-rt', action='store_true', help='尝试从本机登录态定位令牌并落盘（5.6.2+ 加密态不解密，会提示改用 --setup-rt）')
    g.add_argument('--forget-rt', action='store_true', help='清除已存长效令牌')
    ap.add_argument('--expect-sub', metavar='UUID', default=None, help='配合 --setup-rt：校验令牌归属的账号，不符则拒绝写入（防串号）')
    ap.add_argument('--save', action='store_true', help='配合 --export-rt 落盘')
    ap.add_argument('--travel-auto', action='store_true', help='配合 --run：额外执行旅行写操作（领取 + 派出）')
    ap.add_argument('--no-checkin', action='store_true', help='跳过签到')
    ap.add_argument('--notify', action='store_true', help='配合 --run/--probe：结束后弹桌面通知播报结果摘要')
    ap.add_argument('--location', type=int, default=None, help='指定旅行地点 ID（不传则由服务端随机）')
    sp = ap.add_argument_group('调度参数（全部可自定义，默认值适合多数用户）')
    sp.add_argument('--safety-sec', type=int, default=DEFAULTS['safety_sec'], metavar='N', help='猫预计回归后再等多少秒才去检查（默认 %(default)s）')
    sp.add_argument('--idle-retry', type=int, default=DEFAULTS['idle_retry'], metavar='MIN', help='猫空闲但没派出成功时，多少分钟后再试（默认 %(default)s）')
    sp.add_argument('--limit-retry', type=int, default=DEFAULTS['limit_retry'], metavar='MIN', help='按钮已灰（今日派猫结束）后多少分钟复查（默认 %(default)s）')
    sp.add_argument('--unknown-retry', type=int, default=DEFAULTS['unknown_retry'], metavar='MIN', help='状态读不到时多少分钟后重试（默认 %(default)s）')
    sp.add_argument('--fallback', type=int, default=DEFAULTS['fallback'], metavar='MIN', help='兜底等待分钟数（默认 %(default)s）')
    sp.add_argument('--earliest', type=int, default=DEFAULTS['earliest'], metavar='MIN', help='当日分钟数低于此值不派出，避开次日额度重置；设 0 表示不设下限（默认 %(default)s，即 00:05）')
    args = ap.parse_args()
    for key in ('safety_sec', 'idle_retry', 'limit_retry', 'unknown_retry', 'fallback'):
        if getattr(args, key) < 0:
            ap.error('--%s 不能为负数' % key.replace('_', '-'))
    if not 0 <= args.earliest <= 1439:
        ap.error('--earliest 需在 0~1439 之间（当日分钟数）')
    _init_cfg(args)
    if args.auth_status:
        return emit(auth_status())
    if args.forget_rt:
        return cmd_forget_rt(args)
    if args.export_rt:
        return cmd_export_rt(args)
    if args.setup_rt:
        return cmd_setup_rt(args)
    if args.probe:
        return cmd_probe(args)
    return cmd_run(args)
if __name__ == '__main__':
    sys.exit(main())
