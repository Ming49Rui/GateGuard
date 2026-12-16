"""Local administrator initialization and offline rehearsal."""
import argparse
import getpass
from pathlib import Path

from .accounts import bootstrap_admin
from .app import create_app, DIST


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init-admin")
    init.add_argument("--username", required=True)
    offline = commands.add_parser("offline")
    offline.add_argument("--port", type=int, default=5010)
    offline.add_argument("--dist", type=Path, default=DIST)
    for sub in (init, offline):
        sub.add_argument("--state", type=Path, default=Path(".gateguard"))
    args = parser.parse_args()
    if args.command == "init-admin":
        password = getpass.getpass("管理员密码（10–128 位）: ")
        if password != getpass.getpass("再次输入: "):
            parser.error("两次密码不一致")
        try:
            bootstrap_admin(args.state / "platform.sqlite3", args.username, password)
        except ValueError as exc:
            parser.error(str(exc))
        print("管理员已创建")
    else:
        if not (args.dist / "index.html").is_file():
            parser.error("请先在 frontend 中执行 npm ci 和 npm run build")
        create_app(args.state, dist=args.dist).run(host="127.0.0.1", port=args.port, threaded=True, debug=False)


if __name__ == "__main__":
    main()
