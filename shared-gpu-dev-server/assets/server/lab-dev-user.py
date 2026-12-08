#!/usr/bin/python3
"""Create and manage one SSH development container per lab account."""

import argparse
import fcntl
import getpass
import ipaddress
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent
ACCOUNTS = ROOT / "accounts"
DOCKER = ["docker", "--context", "default"]
GPU = "nvidia.com/gpu=all"
MEMBER = re.compile(r"[a-z][a-z0-9_]{0,29}")
HOME_UID = 2000


def read_site(path):
    site = json.loads(path.read_text())
    address = ipaddress.IPv4Address(site["bind_address"])
    if address.is_unspecified:
        raise ValueError("Set bind_address to a specific LAN or VPN address.")
    home_pool = Path(site["home_pool"])
    if not home_pool.is_absolute():
        raise ValueError("Set home_pool to an absolute path.")
    for field in ("cpus", "memory_gib", "pids_limit"):
        if type(site[field]) is not int or site[field] < 1:
            raise ValueError(f"{field} must be a positive integer.")
    if type(site["swap_gib"]) is not int or site["swap_gib"] < 0:
        raise ValueError("swap_gib must be a nonnegative integer.")
    return site


def compose(account, *args, **options):
    return subprocess.run(
        [*DOCKER, "compose", "-p", f"lab-dev-{account.name}",
         "-f", str(account / "compose.yaml"), *args],
        **options,
    )


def settings(site, name, port):
    return {
        "services": {"ssh": {
            "image": site["image"],
            "hostname": f"{name}-dev",
            "environment": {"LAB_USER": name},
            "ports": [{"host_ip": site["bind_address"], "published": str(port), "target": 22}],
            "devices": [GPU],
            "init": True,
            "restart": "unless-stopped",
            "cpus": site["cpus"],
            "mem_limit": f'{site["memory_gib"]}g',
            "memswap_limit": f'{site["memory_gib"] + site["swap_gib"]}g',
            "pids_limit": site["pids_limit"],
            "logging": {"driver": "local"},
            "healthcheck": {"test": ["CMD", "/usr/sbin/sshd", "-t"], "interval": "10s",
                            "timeout": "3s", "retries": 3},
            "volumes": [
                {"type": "bind", "source": "./authorized_keys",
                 "target": "/etc/ssh/authorized_keys/member", "read_only": True,
                 "bind": {"create_host_path": False}},
                {"type": "bind", "source": str(Path(site["home_pool"]) / name),
                 "target": "/workspace", "bind": {"create_host_path": False}},
                "ssh_host_keys:/var/lib/dev-ssh",
            ],
        }},
        "volumes": {"ssh_host_keys": {}},
    }


def accounts():
    return sorted(path for path in ACCOUNTS.iterdir()
                  if not path.name.startswith(".") and (path / "compose.yaml").is_file())


def ssh_service(account):
    return json.loads((account / "compose.yaml").read_text())["services"]["ssh"]


def endpoint(account):
    port = ssh_service(account)["ports"][0]
    return port["host_ip"], int(port["published"])


def assert_pool(site):
    mounted = subprocess.run(
        ["findmnt", "-n", "-M", site["home_pool"], "-o", "FSTYPE"],
        capture_output=True, text=True,
    )
    if mounted.returncode != 0 or mounted.stdout.strip() != "fuse.mergerfs":
        raise ValueError(f"Mount the mergerfs pool at {site['home_pool']} before provisioning.")


def assert_new_account_dependencies(site, name):
    addresses = json.loads(subprocess.run(
        ["ip", "-j", "-4", "address", "show"], check=True, capture_output=True, text=True,
    ).stdout)
    if not any(addr.get("local") == site["bind_address"]
               for link in addresses for addr in link.get("addr_info", [])):
        raise ValueError(f"SSH bind address {site['bind_address']} is not on this host.")
    devices = subprocess.run(
        ["nvidia-ctk", "cdi", "list"], check=True, capture_output=True, text=True,
    ).stdout
    if GPU not in devices.splitlines():
        raise ValueError(f"GPU CDI device {GPU} is unavailable.")
    subprocess.run(
        [*DOCKER, "run", "--rm", "--network", "none", "--entrypoint", "/bin/sh",
         site["image"], "-ec",
         '! getent passwd "$1" && ! getent group "$1" && ! getent passwd 2000 && ! getent group 2000',
         "check-account", name], stdout=subprocess.DEVNULL, check=True,
    )


def read_public_key(path):
    key = path.read_text().strip()
    if not re.fullmatch(r"(?:ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp(?:256|384|521)|sk-ssh-ed25519@openssh\.com|sk-ecdsa-sha2-nistp256@openssh\.com) [A-Za-z0-9+/]+={0,2}(?: [^\r\n]*)?", key):
        raise ValueError("Provide a single OpenSSH .pub key.")
    subprocess.run(["ssh-keygen", "-l", "-f", "-"], input=key + "\n", text=True,
                   stdout=subprocess.DEVNULL, check=True)
    return key + "\n"


def read_password(from_stdin):
    if from_stdin:
        password = sys.stdin.readline().rstrip("\r\n")
    else:
        if not sys.stdin.isatty():
            raise ValueError("Use an interactive prompt or feed protected standard input with --stdin.")
        password = getpass.getpass("Container password: ")
        if password != getpass.getpass("Repeat container password: "):
            raise ValueError("Passwords do not match.")
    if not password or any(char in password for char in "\r\n\0"):
        raise ValueError("Use a nonempty, single-line password.")
    return password


def set_password(account, password):
    compose(account, "exec", "-T", "ssh", "/usr/local/sbin/lab-set-password",
            input=password + "\n", text=True, check=True)


def has_password(account):
    return compose(account, "exec", "-T", "ssh",
                   "test", "-s", "/var/lib/dev-ssh/password.hash",
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0


def refresh_apt(account):
    compose(account, "exec", "-T", "ssh", "/bin/sh", "-ec", """
        lists=/var/lib/apt/lists
        stamp=$lists/.lab-index-updated
        pattern="*_binary-$(dpkg --print-architecture)_Packages*"
        if [ -f "$stamp" ] &&
           [ -n "$(find "$stamp" -mmin -1440 -print)" ] &&
           [ -n "$(find "$lists" -maxdepth 1 -type f -name "$pattern" -print -quit)" ] &&
           apt-cache show nano >/dev/null 2>&1; then
            exit 0
        fi
        apt-get -q -o Acquire::Languages=none -o Acquire::Retries=3 -o APT::Update::Error-Mode=any update
        apt-cache show nano >/dev/null
        touch "$stamp"
    """, check=True)


def ensure_home(home, create):
    if home.is_symlink() or (home.exists() and not home.is_dir()):
        raise ValueError(f"Invalid home directory: {home}")
    if not home.exists():
        if not create:
            raise ValueError(f"Registered workspace is missing at {home}. Recover it before starting the account.")
        home.mkdir(mode=0o700)
        try:
            os.chown(home, HOME_UID, HOME_UID)
        except OSError:
            home.rmdir()
            raise


def activate_public_key(account):
    pending = account / ".authorized_keys.pending"
    if pending.exists():
        # Compose mounts the existing file inode, so replace its contents in place.
        (account / "authorized_keys").write_text(pending.read_text())
        pending.unlink()


def add(site, name, port, public_key_file, from_stdin):
    if not MEMBER.fullmatch(name):
        raise ValueError("Use 1–30 lowercase letters, digits or underscores, starting with a letter.")
    if not 1024 <= port <= 65535:
        raise ValueError("Use an SSH port from 1024 to 65535.")
    assert_pool(site)
    account = ACCOUNTS / name
    home = Path(site["home_pool"]) / name
    key = read_public_key(public_key_file) if public_key_file else ""
    password = None
    if account.exists():
        if endpoint(account) != (site["bind_address"], port):
            raise ValueError(f"{name} is registered at a different SSH endpoint.")
        mounts = ssh_service(account)["volumes"]
        if not any(isinstance(mount, dict) and mount.get("type") == "bind"
                   and mount.get("target") == "/workspace" and mount.get("source") == str(home)
                   for mount in mounts):
            raise ValueError(f"{name} uses a different workspace path. Migrate the mount first.")
        pending = account / ".authorized_keys.pending"
        registered_key = pending if pending.exists() else account / "authorized_keys"
        if public_key_file and key != registered_key.read_text():
            raise ValueError(f"{name} already has a different SSH key.")
    else:
        if home.exists() or home.is_symlink():
            raise ValueError(f"An unregistered home exists at {home}. Archive or recover it before reuse.")
        for other in accounts():
            if endpoint(other) == (site["bind_address"], port):
                raise ValueError(f"SSH port {port} is already assigned to {other.name}.")
        assert_new_account_dependencies(site, name)
        password = read_password(from_stdin)
        with tempfile.TemporaryDirectory(prefix=".stage-", dir=ACCOUNTS) as temporary:
            staged = Path(temporary)
            (staged / "authorized_keys").touch()
            if key:
                (staged / ".authorized_keys.pending").write_text(key)
            (staged / "compose.yaml").write_text(json.dumps(settings(site, name, port), indent=2) + "\n")
            (staged / ".home.pending").touch()
            staged.chmod(0o755)
            staged.rename(account)

    pending_home = account / ".home.pending"
    ensure_home(home, create=pending_home.exists())
    pending_home.unlink(missing_ok=True)
    compose(account, "up", "-d", "--no-recreate", "--pull", "never", "--wait",
            "--wait-timeout", "40", check=True)
    refresh_apt(account)
    if password is None and not has_password(account):
        password = read_password(from_stdin)
    if password is not None:
        set_password(account, password)
    activate_public_key(account)
    print(f"ssh -p {port} {name}@{site['bind_address']}")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    subcommands = cli.add_subparsers(dest="command", required=True)
    subcommands.add_parser("list")
    add_parser = subcommands.add_parser("add")
    add_parser.add_argument("name")
    add_parser.add_argument("port", type=int)
    add_parser.add_argument("public_key", type=Path, nargs="?")
    add_parser.add_argument("--stdin", action="store_true")
    passwd_parser = subcommands.add_parser("passwd")
    passwd_parser.add_argument("name")
    passwd_parser.add_argument("--stdin", action="store_true")
    options = cli.parse_args()

    if os.geteuid() != 0:
        cli.error("Run this command on the host with sudo.")
    os.umask(0o022)
    ACCOUNTS.mkdir(mode=0o755, exist_ok=True)
    with (ROOT / "accounts.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if options.command == "list":
            for account in accounts():
                host, port = endpoint(account)
                print(f"{account.name}\t{host}:{port}")
        elif options.command == "passwd":
            target = next((account for account in accounts() if account.name == options.name), None)
            if target is None:
                raise ValueError(f"Unknown account: {options.name}")
            if not has_password(target):
                refresh_apt(target)
            set_password(target, read_password(options.stdin))
            activate_public_key(target)
            print(f"Password updated for {options.name}.")
        else:
            site = read_site(ROOT / "site.json")
            add(site, options.name, options.port, options.public_key, options.stdin)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
