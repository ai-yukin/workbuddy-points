import argparse
import base64
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import wb_auth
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
    ap = argparse.ArgumentParser(description='WorkBuddyPoints 本机款·扫码授权换票并写回本机自有凭据文件（rt 不落盘）')
    ap.add_argument('--auth-url', action='store_true', help='生成授权链接（输出 auth_url 与 state）')
    ap.add_argument('--complete', metavar='STATE', help='轮询授权结果并写回本机自有文件（传入上一步的 state）')
    ap.add_argument('--expect-sub', default='', help='账号归属校验（可选，sub 不符则拒绝写盘）')
    ap.add_argument('--timeout', type=int, default=DEFAULT_TIMEOUT, help='轮询超时秒数（默认 %s）' % DEFAULT_TIMEOUT)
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
        meta = wb_auth.token_meta(rt)
        sub = meta.get('sub', '')
        if not sub:
            print(json.dumps({'status': 'failed', 'msg': '换票成功但令牌无法解析出账号标识（sub），拒绝写盘。'}, ensure_ascii=False))
            return 1
        try:
            saved = wb_auth.save_rt(rt, source='oauth-scan', expect_sub=args.expect_sub or None)
        except ValueError as e:
            print(json.dumps({'status': 'refused', 'sub': sub, 'msg': str(e)}, ensure_ascii=False))
            return 1
        except Exception as e:
            print(json.dumps({'status': 'failed', 'sub': sub, 'msg': str(e)[:200]}, ensure_ascii=False))
            return 1
        print(json.dumps({'status': 'ok', 'sub': sub, 'tail6': rt[-6:], 'len': len(rt), 'saved': True, 'cred_file': saved['path'], 'msg': '已写回本机自有凭据文件'}, ensure_ascii=False))
        return 0
    ap.print_help()
    return 0
if __name__ == '__main__':
    sys.exit(main())
