import base64
import json
import os
import sys
import tempfile
import time
import urllib.error
import urllib.request
try:
    import fcntl
except ImportError:
    fcntl = None
try:
    import msvcrt
except ImportError:
    msvcrt = None
VERSION = '1.0.0'
HTTP_TIMEOUT = 15
PLUGIN_API = 'https://copilot.tencent.com'
REFRESH_PATH = '/v2/plugin/auth/token/refresh'
OWN_RT_CRED = os.path.join(os.path.expanduser('~'), '.workbuddy', 'score-local-rt.json')
LOCK_FILE = OWN_RT_CRED + '.lock'
LOCK_WAIT_SEC = 30

def _version_key(name):
    parts = str(name).strip().split('.')
    if not parts or not all((p.isdigit() for p in parts)):
        return None
    return tuple((int(p) for p in parts))

def find_python():
    base = os.path.join(os.path.expanduser('~'), '.workbuddy', 'binaries', 'python', 'versions')
    cands = []
    if os.path.isdir(base):
        for name in os.listdir(base):
            key = _version_key(name)
            if key is None:
                continue
            for rel in ('python.exe', os.path.join('bin', 'python3'), os.path.join('bin', 'python')):
                exe = os.path.join(base, name, rel)
                if os.path.isfile(exe):
                    cands.append((key, exe))
                    break
    if cands:
        cands.sort(key=lambda x: x[0], reverse=True)
        return cands[0][1]
    return sys.executable or ('python' if os.name == 'nt' else 'python3')

class rt_lock:

    def __init__(self, timeout=LOCK_WAIT_SEC):
        self.timeout = timeout
        self.fh = None

    def __enter__(self):
        os.makedirs(os.path.dirname(LOCK_FILE), exist_ok=True)
        self.fh = open(LOCK_FILE, 'a+')
        deadline = time.time() + self.timeout
        while True:
            try:
                if fcntl is not None:
                    fcntl.flock(self.fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                elif msvcrt is not None:
                    self.fh.seek(0)
                    msvcrt.locking(self.fh.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    break
                return self
            except (OSError, IOError):
                if time.time() >= deadline:
                    self.fh.close()
                    self.fh = None
                    raise RuntimeError('另一个 WorkBuddyPoints 实例正在换票，为避免长效令牌被并发消费，本次已放弃（请稍后重试）')
                time.sleep(0.5)

    def __exit__(self, *exc):
        if not self.fh:
            return False
        try:
            if fcntl is not None:
                fcntl.flock(self.fh.fileno(), fcntl.LOCK_UN)
            elif msvcrt is not None:
                self.fh.seek(0)
                msvcrt.locking(self.fh.fileno(), msvcrt.LK_UNLCK, 1)
        except (OSError, IOError):
            pass
        try:
            self.fh.close()
        except (OSError, IOError):
            pass
        self.fh = None
        return False

def log(msg):
    try:
        sys.stderr.write('[积分本机助手· %s\n' % msg)
    except Exception:
        pass

def mask(token):
    if not token:
        return '***'
    return '%s...%s' % (str(token)[:6], str(token)[-4:])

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

def token_meta(token):
    if not isinstance(token, str):
        token = ''
    p = jwt_payload(token)
    iat, exp = (p.get('iat', 0), p.get('exp', 0))
    return {'sub': p.get('sub', ''), 'jti': p.get('jti', ''), 'iat': iat, 'iat_local': time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(iat)) if iat else None, 'exp': exp, 'exp_local': time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(exp)) if exp else None, 'tail6': token[-6:], 'len': len(token), 'decodable': bool(p.get('sub'))}

def refresh_token(rt):
    if not rt:
        return {'code': -1, 'msg': '空令牌'}
    req = urllib.request.Request(PLUGIN_API + REFRESH_PATH, data=b'{}', method='POST')
    req.add_header('Content-Type', 'application/json')
    req.add_header('X-Refresh-Token', rt)
    req.add_header('X-Auth-Refresh-Source', 'plugin')
    req.add_header('X-Domain', 'copilot.tencent.com')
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

def read_cred():
    if not os.path.isfile(OWN_RT_CRED):
        return None
    try:
        with open(OWN_RT_CRED, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception as e:
        log('读取凭据失败：%s' % e)
        return None

def read_rt():
    cred = read_cred()
    if not cred:
        return None
    rt = cred.get('refresh_token') or cred.get('rt')
    return rt if isinstance(rt, str) and rt.strip() else None

def save_rt(rt, source='manual', expect_sub=None, on_mismatch='reject'):
    meta = token_meta(rt)
    sub = meta['sub']
    mismatch = False
    if expect_sub and sub.lower() != str(expect_sub).lower():
        if on_mismatch == 'warn':
            mismatch = True
        else:
            raise ValueError('账号归属不符：期望 %s，实际 %s。已拒绝写入。' % (expect_sub, sub or '<解析不出>'))
    payload = {'version': VERSION, 'source': source, 'saved_at': time.strftime('%Y-%m-%d %H:%M:%S'), 'saved_at_ts': int(time.time()), 'sub': sub, 'tail6': meta['tail6'], 'jti': meta['jti'], 'iat': meta['iat'], 'exp': meta['exp'], 'refresh_token': rt}
    os.makedirs(os.path.dirname(OWN_RT_CRED), exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix='score-local-rt-', suffix='.tmp', dir=os.path.dirname(OWN_RT_CRED))
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, OWN_RT_CRED)
    finally:
        if os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass
    try:
        os.chmod(OWN_RT_CRED, 384)
    except Exception:
        pass
    return {'saved': True, 'path': OWN_RT_CRED, 'sub': sub, 'tail6': meta['tail6'], 'sub_mismatch': mismatch}

def auth_candidates():
    home = os.path.expanduser('~')
    name = os.path.join('CodeBuddyExtension', 'Data', 'Public', 'auth', 'workbuddy-desktop.info')
    cands = []
    if sys.platform.startswith('win'):
        for env in ('LOCALAPPDATA', 'APPDATA'):
            base = os.environ.get(env, '')
            if base:
                cands.append(os.path.join(base, name))
    elif sys.platform == 'darwin':
        cands.append(os.path.join(home, 'Library', 'Application Support', name))
    else:
        cands.append(os.path.join(home, '.config', name))
    cands.append(os.path.join(home, '.workbuddy', 'auth', 'workbuddy-desktop.info'))
    return cands

def probe_login_state():
    out = {'path': None, 'exists': False, 'encrypted': None, 'account_count': None, 'uids': [], 'current_uid': None}
    for p in auth_candidates():
        if not os.path.isfile(p):
            continue
        out['path'] = p
        out['exists'] = True
        try:
            with open(p, 'r', encoding='utf-8') as f:
                d = json.load(f)
        except Exception as e:
            out['error'] = str(e)[:160]
            return out
        auth = d.get('auth') or {}
        raw = auth.get('refreshToken')
        out['encrypted'] = isinstance(raw, dict) and raw.get('$wbEncrypted') == 1
        accts = d.get('accounts') or d.get('allAccounts') or []
        out['account_count'] = len(accts)
        out['uids'] = [a.get('uid') for a in accts if isinstance(a, dict)]
        out['current_uid'] = (d.get('account') or {}).get('uid')
        return out
    return out

def resolve_rt(auto_write=True):
    hints = []
    cred = read_cred()
    if cred:
        rt = cred.get('refresh_token') or cred.get('rt')
        if isinstance(rt, str) and rt.strip():
            info = token_meta(rt)
            info['level'] = 'L1-own-cred'
            info['cred_sub'] = cred.get('sub', '')
            info['hints'] = hints
            return (rt, info)
        hints.append('自有凭据文件存在但内容为空')
    else:
        hints.append('自有凭据文件不存在（%s）' % OWN_RT_CRED)
    probe = probe_login_state()
    if probe.get('exists') and probe.get('encrypted') is False:
        for p in auth_candidates():
            if not os.path.isfile(p):
                continue
            try:
                with open(p, 'r', encoding='utf-8') as f:
                    auth = json.load(f).get('auth') or {}
                raw = auth.get('refreshToken')
                if isinstance(raw, str) and raw.strip():
                    if auto_write:
                        try:
                            save_rt(raw, source='login-state-plain')
                        except Exception as e:
                            log('回写自有凭据失败：%s' % e)
                    info = token_meta(raw)
                    info['level'] = 'L2-login-state-plain'
                    info['hints'] = hints
                    return (raw, info)
            except Exception:
                continue
    if probe.get('exists') and probe.get('encrypted'):
        hints.append('客户端登录态已加密（5.6.2+ AES-256-GCM），本技能不采用进程内存扫描解密，请手动录入长效令牌')
    elif not probe.get('exists'):
        hints.append('未找到客户端登录态文件，请确认 WorkBuddy 已登录')
    info = {'level': 'none', 'hints': hints, 'probe': probe, 'cred_file': OWN_RT_CRED}
    return (None, info)

def manual_setup(rt_value, expect_sub=None):
    if not isinstance(rt_value, str) or len(rt_value.split('.')) < 2:
        return {'status': 'failed', 'msg': '内容不像有效长效令牌（应为一整段含两个点号的长串）'}
    rt_clean = rt_value.strip()
    meta = token_meta(rt_clean)
    if not meta.get('decodable'):
        return {'status': 'failed', 'msg': '令牌无法解析出账号标识（sub），请确认粘贴的是完整长效令牌。'}
    try:
        saved = save_rt(rt_clean, source='manual', expect_sub=expect_sub)
    except ValueError as e:
        return {'status': 'refused', 'msg': str(e)}
    return {'status': 'ok', 'sub': saved['sub'], 'jti': meta['jti'], 'tail6': saved['tail6'], 'cred_file': OWN_RT_CRED}
if __name__ == '__main__':
    print(json.dumps({'module': 'wb_auth', 'version': VERSION, 'cred_file': OWN_RT_CRED, 'cred_exists': os.path.isfile(OWN_RT_CRED), 'login_state': probe_login_state(), 'no_memory_scan': True}, ensure_ascii=False, indent=2))
