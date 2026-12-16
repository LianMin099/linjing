"""One-time HTTPS administration, run on the owner's PC only."""
from getpass import getpass
import json
import sys
from urllib.error import HTTPError

from hosted_key import seal
from review_operator import ORIGIN, Session


def configure(session, action, packet=''):
    return json.loads(session.send(ORIGIN + '/review-key', dict(action=action, packet=packet)))


def main():
    if not sys.stdin.isatty():
        raise ValueError()
    choice = input('1 安装或更换比赛专用 Key   2 查看剩余次数   3 移除 Key   4 仅检查托管环境（无需 Key）\n请选择：').strip()
    if choice not in ('1', '2', '3', '4'):
        return
    link = getpass('隔离站完整分享链接（隐藏）：').strip()
    password = getpass('隔离站管理员口令（隐藏）：')
    if password.startswith('sk-'):
        raise ValueError()
    session = Session()
    session.login(link, password)
    try:
        if choice in ('1', '4'):
            report = configure(session, 'diagnostics')
            print('托管端自检', json.dumps(report, ensure_ascii=False))
            if choice == '4':
                return
            if not (report['hosted_enabled'] and report['aes_gcm'] and report['models_http'] in (200, 401)):
                print('尚未启用托管配置或连通性未通过，请勿输入 Key。')
                return
        status = configure(session, 'status')
        if choice == '1':
            print('仅给隔离站使用。托管应用可解密调用，安装后最多发起 100 次请求，费用由该账户承担。')
            packet = seal(password, getpass('请粘贴比赛专用 DeepSeek Key（隐藏）：').strip())
            status = configure(session, 'install', packet)
        elif choice == '3':
            if input('确认移除隔离站密钥？输入 YES：').strip() != 'YES':
                return
            status = configure(session, 'remove')
        print('已配置' if status['configured'] else '未配置', '剩余请求次数', status['remaining'])
        print('安装后请用未登录浏览器验证真实查询。现在可以关闭此窗口。')
    finally:
        session.send(ORIGIN + '/logout', dict(radius=3000))


if __name__ == '__main__':
    try:
        main()
    except HTTPError as error:
        print('操作未完成，HTTP', error.code, '。请检查版本、开关和登录。409 表示正在解析，请稍后重试。')
    except (Exception, KeyboardInterrupt):
        print('操作已取消或失败，请核对输入、网络及加密依赖。可用选项 2 查看当前状态。')
