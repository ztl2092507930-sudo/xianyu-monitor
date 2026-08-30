"""用户管理 CLI（支持角色 admin/user、最后管理员保护）。

用法：
    # 添加普通用户
    python -m xianyu_monitor.adduser alice
    python -m xianyu_monitor.adduser bob carol       # 一次多个

    # 添加管理员
    python -m xianyu_monitor.adduser --as-admin admin

    # 提升/降级角色（按用户名）
    python -m xianyu_monitor.adduser --promote bob
    python -m xianyu_monitor.adduser --demote carol

    # 删除用户（按用户名；--rm 为按 id 删除的废弃别名）
    python -m xianyu_monitor.adduser --delete bob

    # 列出所有用户（带 ROLE / TASKS 列）
    python -m xianyu_monitor.adduser --list

    # 指定 db 路径（默认 xianyu.db）
    python -m xianyu_monitor.adduser --db /tmp/x.db --list

退出码：
    0  成功
    2  LastAdminError（试图降级/删除最后一个管理员）
    3  输入错误（未知用户、无效参数等）
"""

from __future__ import annotations

import argparse
import sys
import time

from xianyu_monitor.store import (
    get_connection, UsersRepo, LastAdminError,
)


EXIT_OK = 0
EXIT_LAST_ADMIN = 2
EXIT_BAD_INPUT = 3


def _fmt_time(t: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t))


def _print_users_table(users) -> None:
    if not users:
        print("（用户表为空，先运行 `python -m xianyu_monitor.adduser <你的用户名>` 再加）")
        return
    # header
    hdr_id = "ID"
    hdr_user = "USERNAME"
    hdr_role = "ROLE"
    hdr_tasks = "TASKS"
    hdr_created = "CREATED_AT"
    # compute widths
    w_id = max(len(hdr_id), max(len(str(u.id or 0)) for u in users))
    w_user = max(len(hdr_user), max(len(u.username) for u in users))
    w_role = max(len(hdr_role), max(len(u.role) for u in users))
    w_tasks = max(len(hdr_tasks),
                  max(len(str(u.task_count if u.task_count is not None else 0))
                      for u in users))
    sep = "  "
    print(
        f"{hdr_id:<{w_id}}{sep}"
        f"{hdr_user:<{w_user}}{sep}"
        f"{hdr_role:<{w_role}}{sep}"
        f"{hdr_tasks:<{w_tasks}}{sep}"
        f"{hdr_created}"
    )
    print("-" * (w_id + w_user + w_role + w_tasks + len(hdr_created) + len(sep) * 4))
    for u in users:
        tc = u.task_count if u.task_count is not None else 0
        print(
            f"{str(u.id or 0):<{w_id}}{sep}"
            f"{u.username:<{w_user}}{sep}"
            f"{u.role:<{w_role}}{sep}"
            f"{str(tc):<{w_tasks}}{sep}"
            f"{_fmt_time(u.created_at)}"
        )


def _resolve_user(users: UsersRepo, username: str):
    u = users.get_by_username(username)
    if u is None:
        raise KeyError(f"username {username!r} not found")
    return u


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    p = argparse.ArgumentParser(
        prog="xianyu_monitor.adduser",
        description="管理用户（admin/user 角色，最后管理员保护）",
    )
    p.add_argument("--db", default="xianyu.db", help="SQLite 数据库路径（默认 xianyu.db）")
    p.add_argument("--list", action="store_true", help="列出所有用户（含 ROLE/TASKS 列）")
    p.add_argument("--as-admin", action="store_true",
                   help="本次添加的用户创建为 admin 角色（默认 user）")
    p.add_argument("--promote", action="append", default=[],
                   metavar="USERNAME", help="将指定用户提升为 admin，可重复传")
    p.add_argument("--demote", action="append", default=[],
                   metavar="USERNAME", help="将指定用户降级为 user，可重复传")
    p.add_argument("--delete", action="append", default=[],
                   metavar="USERNAME", help="按用户名删除用户，可重复传")
    p.add_argument("--rm", type=int, action="append", default=[], dest="rm_ids",
                   metavar="USER_ID", help="（废弃）按 id 删除用户，建议改用 --delete NAME")
    p.add_argument("usernames", nargs="*", help="要添加的用户名（可多个）")
    args = p.parse_args(argv)

    conn = get_connection(args.db)
    users = UsersRepo(conn)

    changed = False
    exit_code = EXIT_OK

    # ── Promote ──
    for name in args.promote:
        try:
            u = _resolve_user(users, name)
            if u.id is None:
                raise KeyError(name)
            users.set_role(u.id, "admin")
            print(f"✅ 已提升 {name} → admin")
            changed = True
        except KeyError as e:
            print(f"❌ 提升失败：{e}")
            return EXIT_BAD_INPUT
        except ValueError as e:
            print(f"❌ 输入错误：{e}")
            return EXIT_BAD_INPUT
        except LastAdminError as e:
            print(f"❌ 操作被拒绝：{e}")
            return EXIT_LAST_ADMIN

    # ── Demote ──
    for name in args.demote:
        try:
            u = _resolve_user(users, name)
            if u.id is None:
                raise KeyError(name)
            users.set_role(u.id, "user")
            print(f"✅ 已降级 {name} → user")
            changed = True
        except KeyError as e:
            print(f"❌ 降级失败：{e}")
            return EXIT_BAD_INPUT
        except ValueError as e:
            print(f"❌ 输入错误：{e}")
            return EXIT_BAD_INPUT
        except LastAdminError as e:
            print(f"❌ 操作被拒绝：{e}")
            return EXIT_LAST_ADMIN

    # ── Delete by username (--delete) ──
    for name in args.delete:
        try:
            u = _resolve_user(users, name)
            if u.id is None:
                raise KeyError(name)
            ok = users.delete(u.id)
            if ok:
                print(f"✅ 已删除用户 '{name}'")
                changed = True
            else:
                print(f"⚠️  删除失败，用户 '{name}' 不存在")
        except KeyError as e:
            print(f"❌ 删除失败：{e}")
            return EXIT_BAD_INPUT
        except ValueError as e:
            print(f"❌ 输入错误：{e}")
            return EXIT_BAD_INPUT
        except LastAdminError as e:
            print(f"❌ 操作被拒绝：{e}")
            return EXIT_LAST_ADMIN

    # ── Delete by id (--rm, deprecated alias) ──
    for uid in args.rm_ids:
        try:
            ok = users.delete(uid)
            if ok:
                print(f"✅ 已删除用户 id={uid}（--rm 已废弃，建议改用 --delete NAME）")
                changed = True
            else:
                print(f"⚠️  id={uid} 不存在，没删除")
        except LastAdminError as e:
            print(f"❌ 操作被拒绝：{e}")
            return EXIT_LAST_ADMIN

    # ── Add users ──
    default_role = "admin" if args.as_admin else "user"
    for name in args.usernames:
        try:
            existing = users.get_by_username(name)
            if existing is not None:
                # 如果 --as-admin 但用户已存在且非 admin，静默不升级；避免歧义
                print(f"⚠️  用户名 '{name}' 已存在（role={existing.role}），跳过添加")
                continue
            created = users.add(name, role=default_role)
            print(f"✅ 已添加用户 id={created.id}  username='{created.username}'  role={created.role}")
            changed = True
        except ValueError as e:
            print(f"❌ 添加失败：{e}")
            return EXIT_BAD_INPUT

    # ── List (or list if no op ran) ──
    if args.list or not changed:
        all_u = users.list(task_count=True)
        _print_users_table(all_u)

    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
