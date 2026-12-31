"""Root-only management endpoint for the Joker-Blue entry. No listener."""
import asyncio
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import sys
import subprocess
import tempfile
import urllib.request
from datetime import datetime, timezone

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import chain
import full_transport
import iran_routes

CONFIG = Path("/etc/linkfusion-chain/joker-blue.json")
SOURCE = "iran-ipv4.txt"


def parse(lines):
    result = set()
    for i, line in enumerate(lines, 1):
        text = line.partition("#")[0].strip()
        if not text:
            continue
        try:
            net = ipaddress.IPv4Network(text)
            if not net.prefixlen:
                raise ValueError()
        except ValueError:
            raise ValueError(f"Line {i}: invalid IPv4 or CIDR (default route forbidden)") from None
        result.add(net)
    if any(not net.prefixlen for net in ipaddress.collapse_addresses(result)):
        raise ValueError("Combined default route forbidden")
    return [str(n) for n in sorted(result)]


def replace(path, data):
    old = path.stat()
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        name = Path(tmp.name)
        try:
            tmp.write(data)
            tmp.flush()
            if hasattr(os, "fchown"):
                os.fchown(tmp.fileno(), old.st_uid, old.st_gid)
            os.chmod(name, old.st_mode & 0o777)
            os.fsync(tmp.fileno())
            tmp.close()
            os.replace(name, path)
        finally:
            name.unlink(missing_ok=True)


async def preview(host, rules, excluded):
    host = host.strip()
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        if len(host) > 253 or not re.fullmatch(r"[a-zA-Z0-9.-]+", host) or not any(c.isalpha() for c in host):
            raise ValueError("Enter a domain or public IP without a port or URL") from None
        try:
            answers = await asyncio.wait_for(asyncio.get_running_loop().getaddrinfo(
                host, 443, family=socket.AF_INET, type=socket.SOCK_STREAM), 2)
        except (OSError, asyncio.TimeoutError):
            return "Blue DNS fallback · Joker lookup failed, reachability unknown"
        addresses = list(dict.fromkeys(a[4][0] for a in answers))
        for value in addresses:
            if full_transport.public(value, excluded) and rules(ipaddress.ip_address(value)):
                return f"TCP via Joker directly · {value}   |   UDP domain via Blue"
        return "Via Blue · no eligible direct IPv4 match on Joker"
    if "%" in host or not full_transport.public(str(ip), excluded):
        return "Blocked destination"
    return ("Direct via Joker" if rules(ip) else "Via Blue") + f" · {ip}"


def handle(request, config=CONFIG):
    action = request["action"]
    raw = config.read_bytes()
    settings = json.loads(raw)
    if settings.get("direct_routes_file") != SOURCE or settings.get("profile") != "blue":
        raise ValueError("Expected Joker-Blue with the dedicated Iran list")
    source = config.with_name(SOURCE)
    rules = chain.DirectRoutes(config)
    rules.refresh()
    version = hashlib.sha256(raw).hexdigest()
    manual = parse(settings.get("direct_routes", []))
    iran = parse(source.read_text(encoding="utf-8-sig").splitlines())
    result = ""
    if action == "save":
        if request.get("version") != version:
            raise ValueError("Configuration changed. Refresh first.")
        manual = parse(request["text"].splitlines())
        parse(manual + iran)
        settings["direct_routes"] = manual
        updated = (json.dumps(settings, indent=2) + "\n").encode()
        if len(updated) > 512 * 1024:
            raise ValueError("Route configuration exceeds 512 KiB")
        if config.read_bytes() != raw:
            raise ValueError("Configuration changed. Refresh first.")
        replace(config, updated)
        version = hashlib.sha256(updated).hexdigest()
        result = "Saved for new connections. Existing streams stay connected."
    elif action == "update":
        with urllib.request.urlopen(iran_routes.URL, timeout=20) as response:
            data = iran_routes.generate(response.read(4 * 1024 * 1024))
        fresh = parse(data.splitlines())
        parse(manual + fresh)
        def coverage(items):
            return sum(ipaddress.ip_network(x).num_addresses for x in items)
        if not 0.9 * coverage(iran) <= coverage(fresh) <= 1.1 * coverage(iran):
            raise ValueError("Iran coverage changed by over 10%. Review manually.")
        if data != source.read_text():
            replace(source, data.encode("ascii"))
        iran = fresh
        result = "Iran ranges checked against RIPEstat."
    elif action == "test":
        result = asyncio.run(preview(request["host"], rules, full_transport.local_addresses()))
    elif action != "list":
        raise ValueError("Invalid routing action")
    rules.refresh()
    def stamp(path):
        return datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    return dict(version=version, manual=manual, iran=iran, effective=len(rules.starts),
                updated=stamp(source), saved=stamp(config), result=result)


def main():
    import fcntl
    if os.getuid() != 0:
        raise PermissionError("Management account required")
    request = ({"action": "update"} if sys.argv[1:] == ["--update"]
               else json.loads(sys.stdin.buffer.read(1024 * 1024 + 1)))
    with open("/run/linkfusion-routes.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        reply = handle(request)
    if "--update" not in sys.argv:
        timer = subprocess.run(["systemctl", "is-active", "--quiet", "linkfusion-iran.timer"], timeout=4)
        reply["daily"] = timer.returncode == 0
    return reply


if __name__ == "__main__":
    try:
        reply = main()
        print(reply["result"] if "--update" in sys.argv else json.dumps(reply))
    except (OSError, KeyError, TypeError, ValueError, IndexError, AttributeError) as exc:
        print(json.dumps(dict(error=str(exc)[:180] or "Request timed out")))
        sys.exit(1)
