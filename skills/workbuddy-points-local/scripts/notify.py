import argparse
import base64
import json
import subprocess
import sys

def _fire(title, message):
    if sys.platform.startswith('win'):
        script = 'Add-Type -AssemblyName System.Windows.Forms;[System.Windows.Forms.MessageBox]::Show(%s,%s)' % (json.dumps(message), json.dumps(title))
        enc = base64.b64encode(script.encode('utf-16-le')).decode('ascii')
        try:
            r = subprocess.run(['powershell', '-NoProfile', '-STA', '-EncodedCommand', enc], timeout=30)
            return ('windows', 'msgbox', r.returncode == 0)
        except Exception:
            return ('windows', 'msgbox', False)
    if sys.platform == 'darwin':
        s = 'display notification %s with title %s' % (json.dumps(message), json.dumps(title))
        try:
            r = subprocess.run(['osascript', '-e', s], timeout=15)
            return ('macos', 'notification', r.returncode == 0)
        except Exception:
            return ('macos', 'notification', False)
    try:
        r = subprocess.run(['notify-send', '--app-name=WorkBuddyPoints', title, message], timeout=15)
        return ('linux', 'notify-send', r.returncode == 0)
    except Exception:
        return ('linux', 'notify-send', False)

def main():
    ap = argparse.ArgumentParser(description='WorkBuddyPoints 本机助手·桌面弹窗播报')
    ap.add_argument('--title', required=True, help='弹窗标题')
    ap.add_argument('--message', required=True, help='弹窗内容')
    args = ap.parse_args()
    platform, method, ok = _fire(args.title, args.message)
    print(json.dumps({'status': 'ok' if ok else 'failed', 'platform': platform, 'method': method, 'title': args.title, 'message': args.message}, ensure_ascii=False))
    return 0 if ok else 1
if __name__ == '__main__':
    sys.exit(main())
