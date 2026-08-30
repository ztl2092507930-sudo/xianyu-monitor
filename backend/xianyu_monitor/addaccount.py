"""闲鱼账号池管理 CLI（多账号轮流扛请求，降低风控压力）。

用法：
    # 添加账号（用 xianyu login --qrcode 登录到指定目录的 storage-state）
    # --storage-state 指向该账号的 storage-state.json
    python -m xianyu_monitor.addaccount "小号1" --storage-state "C:\\xianyu\\acc1\\storage-state.json"

    # 列出所有账号
    python -m xianyu_monitor.addaccount --list

    # 禁用/启用账号
    python -m xianyu_monitor.addaccount --disable "小号1"
    python -m xianyu_monitor.addaccount --enable  "小号1"

    # 删除账号（按名字或 --id 按 id）
    python -m xianyu_monitor.addaccount --delete "小号1"

    # 列出所有账号（含健康状态提示）
    python -m xianyu_monitor.addaccount --list

典型流程（新增一个闲鱼小号）：
    1) 先为小号单独准备 cookie 文件：
       mkdir C:\\xianyu\\accounts\\acc2
       xianyu --config C:\\xianyu\\accounts\\acc2 login --qrcode
       （扫码登录后，storage-state.json 会出现在上面目录的 config 子目录）
    2) 找到生成的 storage-state.json 完整路径，添加到账号池：
       python -m xianyu_monitor.addaccount "小号2" ^
           --storage-state "C:\\xianyu\\accounts\\acc2\\.config\\xianyu-cli\\storage-state.json"
    3) --list 确认已录入，重启后端即自动加载该账号。
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from xianyu_monitor.store import get_connection, AccountsRepo, Account


EXIT_OK = 0
EXIT_BAD_INPUT = 3


def _fmt_time(t: float | None) -> str:
    if not t:
        return "-"
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t))


def _print_table(accounts: list[Account]) -> None:
    if not accounts:
        print("（账号池为空，继续使用默认单账号登录态；先 `python -m xianyu_monitor.addaccount NAME --storage-state PATH` 再加）")
        return
    hdr_id = "ID"
    hdr_name = "NAME"
    hdr_type = "TYPE"
    hdr_en = "ENABLED"
    hdr_path = "STORAGE_STATE"
    hdr_created = "CREATED_AT"

    w_id = max(len(hdr_id), max(len(str(a.id or 0)) for a in accounts))
    w_name = max(len(hdr_name), max(len(a.name) for a in accounts))
    w_type = max(len(hdr_type), max(len(a.source_type or "") for a in accounts))
    w_en = len(hdr_en)
    sep = "  "
    header = (
        f"{hdr_id:<{w_id}}{sep}"
        f"{hdr_name:<{w_name}}{sep}"
        f"{hdr_type:<{w_type}}{sep}"
        f"{hdr_en:<{w_en}}{sep}"
        f"{hdr_created}{sep}"
        f"{hdr_path}"
    )
    print(header)
    print("-" * (
        w_id + w_name + w_type + w_en + len(hdr_created) + 30 + len(sep) * 5
    ))
    for a in accounts:
        print(
            f"{str(a.id or 0):<{w_id}}{sep}"
            f"{a.name:<{w_name}}{sep}"
            f"{a.source_type:<{w_type}}{sep}"
            f"{'Y' if a.enabled else 'N':<{w_en}}{sep}"
            f"{_fmt_time(a.created_at)}{sep}"
            f"{a.storage_state}"
        )


def _resolve(accounts: AccountsRepo, name_or_id: str):
    """按名字或 id 字符串找账号。"""
    try:
        acc_id = int(name_or_id)
    except ValueError:
        acc = accounts.get_by_name(name_or_id)
        if acc is None:
            raise KeyError(f"账号 {name_or_id!r} 不存在")
        return acc
    acc = accounts.get(acc_id)
    if acc is None:
        raise KeyError(f"账号 id={acc_id} 不存在")
    return acc


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    p = argparse.ArgumentParser(
        prog="xianyu_monitor.addaccount",
        description="闲鱼账号池管理（多账号轮询扫描，降低风控概率）",
    )
    p.add_argument("--db", default="xianyu.db", help="SQLite 数据库路径（默认 xianyu.db）")
    p.add_argument("--list", action="store_true", help="列出所有账号")
    p.add_argument("--storage-state", help="storage-state.json 路径（xianyu-cli 登录后产生）")
    p.add_argument("--source-type", default="mtop-http", choices=["mtop-http", "xianyu-cli"],
                   help="数据源类型（默认 mtop-http，推荐）")
    p.add_argument("--enable", action="append", default=[],
                   metavar="NAME_OR_ID", help="启用指定账号，可重复传")
    p.add_argument("--disable", action="append", default=[],
                   metavar="NAME_OR_ID", help="禁用指定账号（暂停使用该号扫描），可重复传")
    p.add_argument("--delete", action="append", default=[],
                   metavar="NAME_OR_ID", help="删除账号，可重复传")
    p.add_argument("names", nargs="*", help="要添加的账号名称（可多个，需同时带 --storage-state）")
    args = p.parse_args(argv)

    conn = get_connection(args.db)
    accounts = AccountsRepo(conn)

    changed = False
    exit_code = EXIT_OK

    # ── 启用 ──
    for n in args.enable:
        try:
            a = _resolve(accounts, n)
            accounts.set_enabled(a.id, True)
            print(f"✅ 已启用账号 '{a.name}'")
            changed = True
        except KeyError as e:
            print(f"❌ {e}")
            return EXIT_BAD_INPUT

    # ── 禁用 ──
    for n in args.disable:
        try:
            a = _resolve(accounts, n)
            accounts.set_enabled(a.id, False)
            print(f"✅ 已禁用账号 '{a.name}'（仍保留配置，随时可 --enable 恢复）")
            changed = True
        except KeyError as e:
            print(f"❌ {e}")
            return EXIT_BAD_INPUT

    # ── 删除 ──
    for n in args.delete:
        try:
            a = _resolve(accounts, n)
            if a.id is None:
                raise KeyError(n)
            ok = accounts.delete(a.id)
            if ok:
                print(f"✅ 已删除账号 '{a.name}'")
                changed = True
            else:
                print(f"⚠️  删除失败")
        except KeyError as e:
            print(f"❌ 删除失败：{e}")
            return EXIT_BAD_INPUT

    # ── 添加 ──
    if args.names:
        if not args.storage_state:
            print("❌ 添加账号时必须带 --storage-state 指向 storage-state.json")
            return EXIT_BAD_INPUT
        path = Path(args.storage_state)
        if not path.is_file():
            print(f"❌ storage-state 不存在：{path}（先 `xianyu login --qrcode` 登录生成）")
            return EXIT_BAD_INPUT
        for name in args.names:
            try:
                created = accounts.add(
                    name=name,
                    storage_state=str(path.resolve()),
                    source_type=args.source_type,
                )
                print(
                    f"✅ 已添加账号 id={created.id}  name='{created.name}'  "
                    f"type={created.source_type}  storage={created.storage_state}"
                )
                changed = True
            except ValueError as e:
                print(f"❌ 添加失败：{e}")
                return EXIT_BAD_INPUT

    # ── 列出（--list 或无操作时）──
    if args.list or not changed:
        all_acc = accounts.list()
        _print_table(all_acc)

    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
