import json
import random
import sys
import urllib.error
import urllib.request
VERSION = '1.0.0'
HTTP_TIMEOUT = 10
BILLING_BASE = 'https://www.codebuddy.cn/v2'
STATUS_PATH = '/billing/meter/checkin-activity-status'
CHECKIN_PATH = '/billing/meter/daily-checkin'
TRAVEL_BASE = 'https://www.workbuddy.cn'
TRAVEL_STATUS_PATH = '/activity/growth/buddy/travel/status'
TRAVEL_CONFIG_PATH = '/activity/growth/buddy/travel/config'
TRAVEL_CLAIM_PATH = '/activity/growth/buddy/travel/claim'
TRAVEL_DEPART_PATH = '/activity/growth/buddy/travel/depart'
TRAVEL_STATE_TEXT = {'idle': '空闲（可派遣）', 'traveling': '旅行中', 'arrived': '已到达，待领取'}
CODE_ALREADY_SIGNED = '10001'

def log(msg):
    try:
        sys.stderr.write('[积分本机助手· %s\n' % msg)
    except Exception:
        pass

def api_call(base, path, token, payload=None, method='POST'):
    url = base + path
    if method == 'GET' and payload is None:
        data = None
    else:
        data = json.dumps(payload if payload is not None else {}).encode('utf-8')
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header('Authorization', 'Bearer %s' % token)
    req.add_header('Content-Type', 'application/json')
    req.add_header('Accept', 'application/json')
    req.add_header('User-Agent', 'WorkBuddyPoints-Scheduler/%s' % VERSION)
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
            return (resp.status, _loads(resp.read()))
    except urllib.error.HTTPError as e:
        try:
            return (e.code, _loads(e.read()))
        except Exception:
            return (e.code, {'raw': ''})
        finally:
            try:
                e.close()
            except Exception:
                pass
    except urllib.error.URLError as e:
        try:
            e.close()
        except Exception:
            pass
        return (0, {'msg': '网络不可达：%s' % str(getattr(e, 'reason', e))[:200]})
    except Exception as e:
        return (0, {'msg': str(e)[:200]})
NON_JSON_KEY = '_non_json'

def _loads(raw):
    body = raw.decode('utf-8', 'replace')
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        return {'raw': body, NON_JSON_KEY: True}

def _strip_non_json(body):
    if isinstance(body, dict) and NON_JSON_KEY in body:
        return {k: v for k, v in body.items() if k != NON_JSON_KEY}
    return body

def _first_not_none(*values):
    for v in values:
        if v is not None:
            return v
    return None

def extract_balance(*bodies):
    candidates = ('total_credits', 'total_credit', 'total_credit_balance', 'total_points', 'points_balance', 'credit_balance', 'balance', 'remain_credit', 'remain_credits', 'remain', 'score', 'credits', 'integral', 'totalCredit', 'totalCredits', 'pointsBalance', 'balanceCredit')
    sections = ('', 'data', 'result', 'data.result')
    for body in bodies:
        if not isinstance(body, dict):
            continue
        for sec in sections:
            node = body if sec == '' else None
            if sec:
                cur = body
                for part in sec.split('.'):
                    cur = cur.get(part) if isinstance(cur, dict) else None
                    if not isinstance(cur, dict):
                        break
                node = cur
            if not isinstance(node, dict):
                continue
            for k in candidates:
                v = node.get(k)
                if isinstance(v, (int, float)):
                    return v
    return None
_SIGNED_MSG_PATTERNS = ('已签到', '已领取', '已经签', '重复签到', '重复领取', 'already', 'repeat checkin', 'checked in')

def _is_signed_msg(msg):
    text = str(msg or '').lower()
    return any((p in text for p in _SIGNED_MSG_PATTERNS))

def is_signed(body):
    if not isinstance(body, dict):
        return False
    if body.get('today_checked_in') is True:
        return True
    data = body.get('data')
    if isinstance(data, dict) and data.get('today_checked_in') is True:
        return True
    return str(body.get('code')) == CODE_ALREADY_SIGNED

def do_checkin(token, base=BILLING_BASE):
    result = {'status': 'unknown', 'action': None, 'points': None, 'balance': None, 'msg': '', 'detail': {}}
    try:
        st_code, st_body = api_call(base, STATUS_PATH, token)
        result['detail']['status_http'] = st_code
        result['detail']['status_resp'] = _strip_non_json(st_body)
        result['balance'] = extract_balance(st_body)
        if is_signed(st_body):
            result.update(status='ok', action='skip_already_signed', msg='今日已签到，无需重复领取')
            return result
        ck_code, ck_body = api_call(base, CHECKIN_PATH, token)
        result['detail']['checkin_http'] = ck_code
        result['detail']['checkin_resp'] = _strip_non_json(ck_body)
        if not isinstance(ck_body, dict):
            result.update(status='failed', action='failed', msg='签到响应不可解析')
            return result
        code = str(ck_body.get('code', ''))
        msg = ck_body.get('msg') or ck_body.get('message') or ''
        data = ck_body.get('data') if isinstance(ck_body.get('data'), dict) else {}
        if code == CODE_ALREADY_SIGNED or _is_signed_msg(msg):
            result.update(status='ok', action='skip_already_signed', msg='今日已签到（服务端返回 code=%s）' % code)
            new_balance = _first_not_none(extract_balance(ck_body))
            if new_balance is not None:
                result['balance'] = new_balance
            return result
        if 200 <= ck_code < 300 and (not ck_body.get(NON_JSON_KEY)) and (code in ('0', '200')):
            credit = _first_not_none(ck_body.get('credit'), data.get('credit'), data.get('daily_credit'), data.get('today_credit'))
            new_balance = _first_not_none(extract_balance(ck_body))
            result.update(status='ok', action='claimed', points=credit, balance=new_balance if new_balance is not None else result['balance'], msg='签到成功%s' % ('，+%s 积分' % credit if credit is not None else ''))
            return result
        result.update(status='failed', action='failed', msg=msg or 'HTTP %s' % ck_code, code=ck_body.get('code'))
    except Exception as e:
        log('签到调用异常：%s' % e)
        result.update(status='failed', action='failed', msg=str(e)[:200])
    return result

def travel_get(token, path):
    try:
        st, body = api_call(TRAVEL_BASE, path, token, method='GET')
    except Exception as e:
        return (None, 'network:%s' % str(e)[:120])
    if st == 0:
        return (None, 'network')
    if st == 401 or st == 403:
        return (None, 'token_invalid')
    if st != 200:
        return (None, 'http_%s' % st)
    if not isinstance(body, dict) or body.get(NON_JSON_KEY):
        return (None, 'not_json')
    if body.get('code') != 0:
        return (None, 'business_%s' % body.get('code'))
    return (body.get('data'), None)

def travel_status(token):
    return travel_get(token, TRAVEL_STATUS_PATH)

def travel_config(token):
    raw, err = travel_get(token, TRAVEL_CONFIG_PATH)
    if not isinstance(raw, dict):
        return ([], err)
    locs = raw.get('locations')
    return (locs if isinstance(locs, list) else [], err)

def fmt_duration(seconds):
    if seconds is None:
        return None
    seconds = int(seconds)
    hours, rem = divmod(seconds, 3600)
    minutes = rem // 60
    if hours > 0:
        return '%d 小时 %d 分' % (hours, minutes)
    if minutes > 0:
        return '%d 分钟' % minutes
    return '%d 秒' % seconds

def parse_travel(status, config=None):
    if not isinstance(status, dict):
        return {'available': False, 'state': None, 'state_text': None, 'location_name': None, 'reward_credit': None, 'remaining_seconds': None, 'remaining_text': None, 'daily_limit_reached': None, 'locations': []}
    locations = []
    if isinstance(config, dict) and isinstance(config.get('locations'), list):
        for loc in config['locations']:
            if isinstance(loc, dict):
                locations.append({'id': loc.get('id'), 'name': loc.get('name') or '未命名地点'})
    state = status.get('state')
    remaining = None
    if state == 'traveling':
        arrive, now = (status.get('arrive_at'), status.get('server_now'))
        if isinstance(arrive, int) and isinstance(now, int):
            remaining = max(0, arrive - now)
        elif isinstance(status.get('remaining_seconds'), int):
            remaining = max(0, status['remaining_seconds'])
    loc = status.get('location')
    return {'available': True, 'state': state, 'state_text': TRAVEL_STATE_TEXT.get(state, state), 'location_name': loc.get('name') if isinstance(loc, dict) else None, 'reward_credit': status.get('reward_credit'), 'remaining_seconds': remaining, 'remaining_text': fmt_duration(remaining) if remaining is not None else None, 'daily_limit_reached': status.get('daily_limit_reached'), 'locations': locations}

def travel_claim(token):
    try:
        st, body = api_call(TRAVEL_BASE, TRAVEL_CLAIM_PATH, token, payload={})
    except Exception as e:
        return {'action': 'failed', 'success': False, 'message': '领取调用异常：%s' % e}
    if st == 200 and isinstance(body, dict) and (body.get('code') == 0):
        data = body.get('data') or {}
        credit = data.get('reward_credit')
        letter = data.get('letter')
        letter = letter if isinstance(letter, dict) else None
        return {'action': 'claimed', 'success': True, 'reward_credit': credit, 'record_id': data.get('record_id'), 'letter': letter, 'letter_text': letter.get('text') if letter else None, 'letter_guide': letter.get('guide_text') if letter else None, 'use_deeplink': data.get('use_deeplink'), 'message': '已领取旅行奖励 +%s 积分%s' % (credit if credit is not None else '?', '（附旅行信一封）' if letter else '')}
    return {'action': 'failed', 'success': False, 'message': (body.get('msg') if isinstance(body, dict) else None) or 'HTTP %s' % st, 'code': body.get('code') if isinstance(body, dict) else None}

def travel_depart(token, location_id=None, locations=None):
    chosen = location_id
    if chosen is None:
        ids = [loc.get('id') for loc in locations or [] if loc.get('id') is not None]
        if not ids:
            return {'action': 'failed', 'success': False, 'message': '未能获取可选地点列表，已跳过派遣'}
        chosen = random.choice(ids)
    try:
        st, body = api_call(TRAVEL_BASE, TRAVEL_DEPART_PATH, token, payload={'location_id': chosen})
    except Exception as e:
        return {'action': 'failed', 'success': False, 'location_id': chosen, 'message': str(e)[:200]}
    if st == 200 and isinstance(body, dict) and (body.get('code') == 0):
        data = body.get('data') or {}
        loc = data.get('location') or {}
        name = loc.get('name') or '地点 %s' % chosen
        return {'action': 'departed', 'success': True, 'location_id': chosen, 'location_name': loc.get('name'), 'arrive_at': data.get('arrive_at'), 'message': '已派出 Buddy 前往【%s】' % name}
    return {'action': 'failed', 'success': False, 'location_id': chosen, 'message': (body.get('msg') if isinstance(body, dict) else None) or 'HTTP %s' % st, 'code': body.get('code') if isinstance(body, dict) else None}
if __name__ == '__main__':
    print(json.dumps({'module': 'wb_api', 'version': VERSION, 'endpoints_ok': all([BILLING_BASE.startswith('https://'), STATUS_PATH.startswith('/billing'), TRAVEL_BASE.startswith('https://'), TRAVEL_STATUS_PATH.startswith('/activity/growth/buddy/travel/')]), 'no_third_party_import': True}, ensure_ascii=False, indent=2))
