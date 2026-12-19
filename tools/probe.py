#!/usr/bin/env python3
"""Standalone probe for the 352Life cloud.

This script does not need Home Assistant.  Use it to verify an account, inspect
the thing model of a water purifier, and test raw property writes.

Examples::

    export WATER352_ACCOUNT='13800138000'
    export WATER352_PASSWORD='...'
    python tools/probe.py --include-tsl

    python tools/probe.py --device <iotId> --set ChildLockSwitch=1
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import json
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    import aiohttp
except ImportError:  # pragma: no cover - user-facing hint
    print("缺少 aiohttp，请先运行：pip install aiohttp", file=sys.stderr)
    raise SystemExit(1) from None

from custom_components.water_352.api import (  # noqa: E402
    Device,
    Water352ApiError,
    Water352Error,
    Water352AuthError,
    Water352Client,
    Water352ConnectionError,
)
from custom_components.water_352.features import parse_model, resolve
from custom_components.water_352.properties import (  # noqa: E402
    coerce_service_value,
    extract_tsl_properties,
    mask_identifier,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Probe the 352Life cloud without Home Assistant."
    )
    parser.add_argument(
        "--account",
        default=os.environ.get("WATER352_ACCOUNT", ""),
        help="352Life account (default: $WATER352_ACCOUNT)",
    )
    parser.add_argument(
        "--password",
        default=os.environ.get("WATER352_PASSWORD", ""),
        help="352Life password (default: $WATER352_PASSWORD)",
    )
    parser.add_argument(
        "--device",
        help="Only use this iotId (required for --set when several devices exist)",
    )
    parser.add_argument(
        "--include-tsl",
        action="store_true",
        help="Also fetch and print the /thing/info/get TSL property list",
    )
    parser.add_argument(
        "--set",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="Write a property, e.g. --set ChildLockSwitch=1 (repeatable)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print machine-readable JSON",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=20,
        help="HTTP timeout in seconds (default: 20)",
    )
    return parser


async def _run(args: argparse.Namespace) -> int:
    account = args.account.strip()
    password = args.password
    if not account:
        print("缺少账号：--account 或 WATER352_ACCOUNT", file=sys.stderr)
        return 2
    if not password:
        if not sys.stdin.isatty():
            print("缺少密码：--password 或 WATER352_PASSWORD", file=sys.stderr)
            return 2
        password = getpass.getpass("352Life password: ")
    if not password:
        print("密码为空", file=sys.stderr)
        return 2

    print(
        "警告：这是非官方云端接口，凭证和接口可能随 352Life 更新失效。",
        file=sys.stderr,
    )

    async with aiohttp.ClientSession() as session:
        client = Water352Client(
            session, account, password, timeout=args.timeout
        )
        try:
            devices = await client.async_list_devices()
        except Water352AuthError as err:
            print(f"认证失败：{err}", file=sys.stderr)
            return 3
        except Water352ConnectionError as err:
            print(f"连接失败：{err}", file=sys.stderr)
            return 4
        except Water352ApiError as err:
            print(f"接口错误：{err}", file=sys.stderr)
            return 5

        if not devices:
            print("账号下没有设备。请先在 352Life App 中绑定。", file=sys.stderr)
            return 6

        if args.device:
            devices = [d for d in devices if d.iot_id == args.device]
            if not devices:
                print("找不到指定的设备 iotId。", file=sys.stderr)
                return 7

        if args.set and len(devices) != 1:
            print(
                "使用 --set 时请同时用 --device 指定唯一设备。",
                file=sys.stderr,
            )
            return 8

        records: list[dict[str, Any]] = []
        for device in devices:
            try:
                properties = await client.async_get_properties(device.iot_id)
            except Water352ApiError as err:
                properties = {"__error__": str(err)}
            except Water352ConnectionError as err:
                properties = {"__error__": str(err)}

            tsl_properties: set[str] = set()
            capabilities = {}
            if args.include_tsl:
                info = await client.async_get_thing_info(device.iot_id)
                tsl_properties = extract_tsl_properties(info)
                props,actions = parse_model(info)
                try:
                    template = await client.async_get_tsl(device.iot_id)
                except Water352Error:
                    print("无法读取 TSL 模板，保留已上报字段。",file=sys.stderr)
                else:
                    definitions,services = parse_model(template)
                    props.update(definitions)
                    actions.update(services)
                tsl_properties.update(props)
                capabilities = {k:dict(field=v.field, access=v.access, options=list(v.codes),unit=v.unit,
                                       service=v.service, bounds=v.bounds)
                                for k,v in resolve(props,actions,properties).items()}

            if args.set:
                items: dict[str, Any] = {}
                for assignment in args.set:
                    key, separator, raw = assignment.partition("=")
                    if not separator or not key.strip():
                        print(
                            f"无效的 --set 参数：{assignment}（应为 KEY=VALUE）",
                            file=sys.stderr,
                        )
                        return 8
                    items[key.strip()] = coerce_service_value(raw)
                try:
                    await client.async_set_properties(device.iot_id, items)
                except (Water352ApiError, Water352ConnectionError) as err:
                    print(f"写入失败：{err}", file=sys.stderr)
                    return 9
                await asyncio.sleep(2)
                properties = await client.async_get_properties(device.iot_id)

            records.append(
                {
                    "device": _device_dict(device),
                    "properties": properties,
                    "tsl_properties": sorted(tsl_properties),
                    "features":capabilities,
                }
            )

        if args.json:
            print(
                json.dumps(
                    {"devices": records},
                    ensure_ascii=False,
                    indent=2,
                    default=str,
                )
            )
        else:
            for record in records:
                _print_device(record)
        return 0


def _device_dict(device: Device) -> dict[str, Any]:
    return {
        "iot_id": device.iot_id,
        "name": device.name,
        "model": device.model,
        "category": device.category,
        "product_key": device.product_key,
        "device_name": device.device_name,
        "online": device.online,
        "firmware_version": device.firmware_version,
    }


def _print_device(record: dict[str, Any]) -> None:
    device = record["device"]
    print()
    print(f"=== {device['name']} ===")
    print(f"  iotId       : {mask_identifier(device['iot_id'])}")
    print(f"  model       : {device['model']}")
    print(f"  category    : {device['category']}")
    print(f"  productKey  : {device['product_key']}")
    print(f"  deviceName  : {device['device_name']}")
    print(f"  online      : {device['online']}")
    if device["firmware_version"]:
        print(f"  firmware    : {device['firmware_version']}")

    tsl = record.get("tsl_properties") or []
    if tsl:
        print(f"  TSL props   : {', '.join(tsl)}")

    if record.get("features"):
        print(json.dumps(record["features"],ensure_ascii=False,indent=2))
    print("  properties  :")
    properties = record["properties"]
    if not properties:
        print("    (none)")
        return
    for key in sorted(properties):
        value = properties[key]
        try:
            rendered = json.dumps(value, ensure_ascii=False)
        except (TypeError, ValueError):
            rendered = repr(value)
        print(f"    {key:<32} {rendered}")


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    try:
        return asyncio.run(_run(args))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
