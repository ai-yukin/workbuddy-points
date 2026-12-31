import argparse
import json
import os
import shlex
import subprocess
import sys
HERE = os.path.dirname(os.path.abspath(__file__))
SCHEDULER = os.path.join(HERE, 'score_scheduler.py')
CATCHUP = os.path.join(HERE, 'catchup_on_boot.py')
PLATFORM = 'windows' if sys.platform.startswith('win') else 'macos' if sys.platform == 'darwin' else 'linux'

def find_python():
    sys.path.insert(0, HERE)
    import wb_auth
    return wb_auth.find_python()

def wrap(cmd):
    if PLATFORM == 'windows':
        return 'cmd /c ""%s""' % cmd
    return cmd

def build_cmd(python, script):
    if PLATFORM == 'windows':
        return wrap('"%s" "%s"' % (python, script))
    return '%s %s' % (shlex.quote(python), shlex.quote(script))

def catchup_cmd(python):
    return build_cmd(python, CATCHUP)

def task_name():
    return 'WorkBuddyPoints-local-开机自检'
GUARD_VBS_NAME = 'WorkBuddyPoints-local-guard.vbs'

def windows_startup_dir():
    base = os.environ.get('APPDATA', '')
    return os.path.join(base, 'Microsoft', 'Windows', 'Start Menu', 'Programs', 'Startup')

def guard_vbs(python, catchup):
    tpl = '\' WorkBuddyPoints-local 开机自启（启动文件夹 · 2.0.0 纯A版）\r\n\' 登录时拉起 A 跑一轮（A 自己建当天一次性唤醒任务后退出）\r\n\' 睡到次日 08:00 再拉起 —— 24h 不关机也能跨天续跑，无守护进程\r\nOn Error Resume Next\r\nSet shell = CreateObject("WScript.Shell")\r\nq = Chr(34)\r\nDo\r\n  shell.Run q & "__PYTHON__" & q & " " & q & "__CATCHUP__" & q, 0, True\r\n  t = Now\r\n  nxt = DateAdd("d", 1, DateValue(t)) + TimeValue("08:00:00")\r\n  secs = DateDiff("s", t, nxt)\r\n  If secs < 0 Then secs = 300\r\n  WScript.Sleep secs * 1000\r\nLoop\r\n'
    return tpl.replace('__PYTHON__', python).replace('__CATCHUP__', catchup)

def plan_windows(python):
    startup_dir = windows_startup_dir()
    vbs_path = os.path.join(startup_dir, GUARD_VBS_NAME)
    vbs = guard_vbs(python, CATCHUP)
    return {'platform': 'windows', 'mechanism': '启动文件夹 + VBS 开机自启（登录拉起 A，A 自建当天一次性唤醒任务；VBS 睡到次日 08:00 再拉起兜底跨天）', 'why_not_schtasks_for_autostart': '开机自启用启动文件夹方案：只写/删一个 .vbs 文件，登录自动触发，用户零操作。A 当天的一次性唤醒任务由 A 自己用 schtasks 建/删（2026-10-20 已实测 schtasks /Create /Query /Delete 与 Python subprocess 直调全成功，旧「黑名单」推断已推翻），两者互不冲突。', 'guard_file': vbs_path, 'steps': [{'action': 'write_file', 'what': '写入开机自启脚本（启动文件夹）', 'how': '在目录 %s 创建文件 %s，内容如下（把 __PYTHON__ 与 __CATCHUP__ 替换为实际路径，或直接使用本 JSON 的 guard_vbs 原文）：\n%s' % (startup_dir, GUARD_VBS_NAME, vbs)}, {'action': 'verify_file', 'what': '验证文件已写入', 'how': '确认 %s 存在（Get-Item / Test-Path）' % vbs_path}, {'action': 'smoke_test', 'what': '可选：先干跑验证脚本本身可用', 'how': '运行：%s --dry-run，看到 action 为 dry_run / self_wake_skipped / caught_up / self_wake_scheduled 之一即正常' % wrap('"%s" "%s"' % (python, CATCHUP))}, {'action': 'enable_now', 'what': '立即生效（本次登录就开始）', 'how': '运行：wscript.exe "%s" （静默拉起，无窗口）；或直接执行 %s' % (vbs_path, wrap('"%s" "%s"' % (python, CATCHUP)))}], 'verify': {'how': '检查启动文件夹里 %s 存在；A 运行后任务管理器里不应有常驻 python 守护进程（跑一轮即退出，这是 2.0.0 正常形态）' % GUARD_VBS_NAME, 'expect_json': '文件存在即为已配置；下次登录或 wscript 启动后，运行 %s --auth-status 可查运行依据' % wrap('"%s" "%s"' % (python, SCHEDULER)), 'if_fail': '先手动执行 %s --dry-run 确认脚本本身可用' % wrap('"%s" "%s"' % (python, CATCHUP))}, 'uninstall': '删除启动文件夹文件：%s（Remove-Item）；A 自建的一次性任务 到点自动清理，也可手动运行 %s --probe-only 确认无残留' % (vbs_path, wrap('"%s" "%s"' % (python, CATCHUP)))}

def plan_macos(python):
    name = 'com.workbuddy.score.autostart'
    plist_dir = os.path.join(os.path.expanduser('~'), 'Library', 'LaunchAgents')
    plist_path = os.path.join(plist_dir, '%s.plist' % name)
    args = [python, CATCHUP]
    arg_xml = '\n'.join(('      <string>%s</string>' % a for a in args))
    return {'platform': 'macos', 'mechanism': 'LaunchAgent（~/Library/LaunchAgents/）· 用户登录时触发', 'why_login_not_boot': 'macOS 的 LaunchAgent 在用户登录上下文运行，无需 root；LaunchDaemon（开机即跑）需要管理员权限且在本场景无必要。', 'steps': [{'action': 'write_plist', 'what': '写入 LaunchAgent 配置', 'how': '创建文件 %s，内容如下（把下面的 PYTHON / SCRIPT 替换为实际路径）：\n<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n<plist version="1.0"><dict>\n  <key>Label</key><string>%s</string>\n  <key>ProgramArguments</key><array>\n%s\n  </array>\n  <key>RunAtLoad</key><true/>\n  <key>StandardOutPath</key><string>/tmp/workbuddy-points-local-autostart.log</string>\n  <key>StandardErrorPath</key><string>/tmp/workbuddy-points-local-autostart.err</string>\n</dict></plist>' % (plist_path, name, arg_xml)}, {'action': 'load', 'what': '立即生效', 'how': '终端执行：launchctl load -w %s' % shlex.quote(plist_path)}, {'action': 'grant_python', 'what': '给 Python 运行授权', 'how': '若日志提示「未授权」，打开 系统设置 → 隐私与安全性 → 完全磁盘访问权限，把终端/Python 加进去'}], 'verify': {'how': '终端执行：launchctl list | grep %s' % name, 'expect_json': '能列出该 label；或手动执行 %s 看 JSON 输出' % catchup_cmd(python), 'if_fail': '查看 /tmp/workbuddy-points-local-autostart.err'}, 'uninstall': 'launchctl unload -w %s && rm %s' % (shlex.quote(plist_path), shlex.quote(plist_path))}

def plan_linux(python):
    unit_dir = os.path.join(os.path.expanduser('~'), '.config', 'systemd', 'user')
    unit_path = os.path.join(unit_dir, 'workbuddy-points-local-autostart.service')
    return {'platform': 'linux', 'mechanism': 'systemd --user 单元（~/.config/systemd/user/）· 图形会话登录后触发', 'why_login_not_boot': '用 --user 而非系统级 unit：登录后才有的图形/桌面环境，且不需要 sudo。脚本使用本地自有凭据文件、不依赖图形界面。', 'steps': [{'action': 'write_unit', 'what': '写入 user unit', 'how': '创建目录 %s，写入文件 %s，内容：\n[Unit]\nWorkBuddyPoints-local开机自检\n\n[Service]\nType=oneshot\nExecStart=%s %s\nWorkingDirectory=%s\n\n[Install]\nWantedBy=default.target\n' % (unit_dir, unit_path, shlex.quote(python), shlex.quote(CATCHUP), shlex.quote(HERE))}, {'action': 'enable', 'what': '启用', 'how': '终端执行：\n  systemctl --user daemon-reload\n  systemctl --user enable --now workbuddy-points-local-autostart.service'}, {'action': 'linger_optional', 'what': '可选：开机即跑（无需登录）', 'how': '执行 sudo loginctl enable-linger $USER 后，该 unit 会在开机时以你的用户身份直接启动。不执行也能用，只是要等你登录。'}], 'verify': {'how': 'systemctl --user status workbuddy-points-local-autostart.service', 'expect_json': '看到 inactive (dead) 且上次运行 success 即正常（oneshot 跑完即终态，这是 2.0.0 形态）', 'if_fail': 'journalctl --user -u workbuddy-points-local-autostart.service -n 50'}, 'uninstall': 'systemctl --user disable --now workbuddy-points-local-autostart.service && rm %s' % shlex.quote(unit_path)}

def check_installed():
    name = task_name()
    if PLATFORM == 'windows':
        p = os.path.join(windows_startup_dir(), GUARD_VBS_NAME)
        return {'platform': 'windows', 'vbs_path': p, 'installed': os.path.isfile(p), 'hint': '已配置 = 启动文件夹里存在 %s；未配置则文件不存在' % GUARD_VBS_NAME}
    if PLATFORM == 'macos':
        p = os.path.join(os.path.expanduser('~'), 'Library', 'LaunchAgents', 'com.workbuddy.score.autostart.plist')
        return {'platform': 'macos', 'plist_path': p, 'installed': os.path.isfile(p)}
    p = os.path.join(os.path.expanduser('~'), '.config', 'systemd', 'user', 'workbuddy-points-local-autostart.service')
    return {'platform': 'linux', 'unit_path': p, 'installed': os.path.isfile(p)}

def main():
    ap = argparse.ArgumentParser(description='开机自检一键配置器（说明书生成器）')
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument('--plan', action='store_true', help='生成配置计划（交给 WorkBuddy 执行）')
    g.add_argument('--check', action='store_true', help='检查是否已配置')
    g.add_argument('--uninstall', action='store_true', help='生成卸载计划')
    args = ap.parse_args()
    python = find_python()
    pr = {'windows': plan_windows, 'macos': plan_macos, 'linux': plan_linux}[PLATFORM](python)
    if args.check:
        out = check_installed()
    elif args.uninstall:
        out = {'platform': PLATFORM, 'uninstall': pr['uninstall']}
    else:
        out = {'action': 'plan', 'platform': PLATFORM, 'python': python, 'scheduler': SCHEDULER, 'catchup': CATCHUP, 'guard_vbs': guard_vbs(python, CATCHUP) if PLATFORM == 'windows' else None, 'plan': pr, 'note': '本脚本不改任何系统设置。请WorkBuddy 读取本 JSON 后，使用自身的系统操作能力执行 plan.steps。'}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0
if __name__ == '__main__':
    sys.exit(main())
