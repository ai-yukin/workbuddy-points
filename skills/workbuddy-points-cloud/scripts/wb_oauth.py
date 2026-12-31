import argparse
import base64
import json
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
VERSION = '1.0.0'
HTTP_TIMEOUT = 20
AUTH_STATE_URL = 'https://www.codebuddy.cn/v2/plugin/auth/state'
AUTH_TOKEN_URL = 'https://www.codebuddy.cn/v2/plugin/auth/token'
POLL_INTERVAL = 3
DEFAULT_TIMEOUT = 240

def _http_json(req):
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
            return json.loads(resp.read().decode('utf-8', 'replace'))
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read().decode('utf-8', 'replace'))
        except Exception:
            return {'code': -1, 'msg': 'HTTP %s' % e.code}
    except Exception as e:
        return {'code': -1, 'msg': str(e)[:200]}

def jwt_payload(token):
    if not isinstance(token, str):
        return {}
    parts = token.split('.')
    if len(parts) < 2:
        return {}
    seg = parts[1] + '=' * (-len(parts[1]) % 4)
    try:
        return json.loads(base64.urlsafe_b64decode(seg.encode()).decode())
    except Exception:
        return {}

def copy_clipboard(text):
    data = text.encode('utf-8')
    try:
        if sys.platform.startswith('win'):
            proc = subprocess.run(['clip'], input=data, timeout=10)
            return proc.returncode == 0
        if sys.platform == 'darwin':
            proc = subprocess.run(['pbcopy'], input=data, timeout=10)
            return proc.returncode == 0
        for tool in ('xclip', 'xsel'):
            try:
                proc = subprocess.run([tool], input=data, timeout=10)
                if proc.returncode == 0:
                    return True
            except Exception:
                continue
        return False
    except Exception:
        return False

def create_auth_url():
    req = urllib.request.Request(AUTH_STATE_URL + '?platform=workbuddy', data=b'{}', method='POST')
    req.add_header('Content-Type', 'application/json')
    r = _http_json(req)
    if r.get('code') != 0:
        raise RuntimeError('auth/state 失败：%s' % (r.get('msg') or r))
    data = r.get('data') or {}
    state = data.get('state')
    auth_url = data.get('authUrl')
    if not state or not auth_url:
        raise RuntimeError('auth/state 返回缺少 state/authUrl')
    return {'auth_url': auth_url, 'state': state}

def poll_token(state, timeout):
    deadline = time.time() + timeout
    while True:
        r = _http_json(urllib.request.Request(AUTH_TOKEN_URL + '?state=%s' % urllib.parse.quote(state)))
        if r.get('code') == 0:
            data = r.get('data') or {}
            rt = data.get('refreshToken')
            if isinstance(rt, str) and rt.strip():
                return rt
        if time.time() >= deadline:
            raise TimeoutError('等待授权超时（%s 秒）。请确认用户已完成扫码/登录确认后重试。' % timeout)
        time.sleep(POLL_INTERVAL)

def main():
    ap = argparse.ArgumentParser(description='WorkBuddyPoints 云助手·扫码授权换票并复制到剪贴板（rt 不打印不落盘）')
    ap.add_argument('--auth-url', action='store_true', help='生成授权链接（输出 auth_url 与 state）')
    ap.add_argument('--complete', metavar='STATE', help='轮询授权结果并复制到剪贴板（传入上一步的 state）')
    ap.add_argument('--expect-sub', default='', help='账号归属校验（可选，sub 不符则拒绝复制）')
    ap.add_argument('--timeout', type=int, default=DEFAULT_TIMEOUT, help='轮询超时秒数（默认 %s）' % DEFAULT_TIMEOUT)
    ap.add_argument('--print-rt', action='store_true', help='剪贴板不可用时，显式打印完整令牌（兜底，非默认）')
    args = ap.parse_args()
    if args.auth_url:
        try:
            r = create_auth_url()
        except Exception as e:
            print(json.dumps({'status': 'failed', 'msg': str(e)[:200]}, ensure_ascii=False))
            return 1
        print(json.dumps({'status': 'ok', 'auth_url': r['auth_url'], 'state': r['state'], 'tip': '把授权链接发给用户，扫码/登录确认后执行 --complete'}, ensure_ascii=False))
        return 0
    if args.complete:
        try:
            rt = poll_token(args.complete, args.timeout)
        except TimeoutError as e:
            print(json.dumps({'status': 'timeout', 'msg': str(e)[:200]}, ensure_ascii=False))
            return 2
        except Exception as e:
            print(json.dumps({'status': 'failed', 'msg': str(e)[:200]}, ensure_ascii=False))
            return 1
        meta = jwt_payload(rt)
        sub = meta.get('sub', '')
        if not sub:
            print(json.dumps({'status': 'failed', 'msg': '换票成功但令牌无法解析出账号标识（sub），拒绝复制。'}, ensure_ascii=False))
            return 1
        if args.expect_sub and sub.lower() != str(args.expect_sub).lower():
            print(json.dumps({'status': 'refused', 'msg': '账号归属不符：期望 %s，实际 %s。拒绝复制。' % (args.expect_sub, sub)}, ensure_ascii=False))
            return 1
        copied = copy_clipboard(rt)
        if copied:
            print(json.dumps({'status': 'ok', 'sub': sub, 'tail6': rt[-6:], 'len': len(rt), 'clipboard': 'copied', 'msg': '令牌已复制到剪贴板，请引导用户粘贴到飞书表格「轮换后rt」单元格'}, ensure_ascii=False))
            return 0
        if args.print_rt:
            print(json.dumps({'status': 'ok', 'sub': sub, 'tail6': rt[-6:], 'len': len(rt), 'clipboard': 'unavailable', 'print_rt': True, 'rt': rt}, ensure_ascii=False))
            return 0
        print(json.dumps({'status': 'clip_unavailable', 'sub': sub, 'tail6': rt[-6:], 'len': len(rt), 'msg': '剪贴板不可用（未找到 clip/pbcopy/xclip）。可显式加 --print-rt 获取令牌（仅极端环境）'}, ensure_ascii=False))
        return 1
    ap.print_help()
    return 0
if __name__ == '__main__':
    sys.exit(main())
