#!/usr/bin/env python3
"""
build_ipk.py: Build standalone OpenWrt .ipk package for luci-app-mt571x
"""
import io
import os
import re
import tarfile
import time

PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))
PKG_ROOT = os.path.join(PROJECT_DIR, "luci-app-mt571x", "root")
MAKEFILE_PATH = os.path.join(PROJECT_DIR, "luci-app-mt571x", "Makefile")


def read_pkg_version():
    version = "1.0.1"
    release = "1"
    if os.path.exists(MAKEFILE_PATH):
        with open(MAKEFILE_PATH, "r", encoding="utf-8") as fp:
            text = fp.read()
        m_ver = re.search(r"^PKG_VERSION:=(\S+)", text, re.MULTILINE)
        m_rel = re.search(r"^PKG_RELEASE:=(\S+)", text, re.MULTILINE)
        if m_ver:
            version = m_ver.group(1)
        if m_rel:
            release = m_rel.group(1)
    return f"{version}-{release}"


def create_tar_gz_bytes(entries):
    """
    entries: list of (arcname, data_bytes_or_None, mode, is_dir)
    """
    buf = io.BytesIO()
    now = int(time.time())
    with tarfile.open(fileobj=buf, mode="w:gz", format=tarfile.GNU_FORMAT) as tar:
        for arcname, data, mode, is_dir in entries:
            ti = tarfile.TarInfo(name=arcname)
            ti.mtime = now
            ti.mode = mode
            ti.uid = 0
            ti.gid = 0
            ti.uname = "root"
            ti.gname = "root"
            if is_dir:
                ti.type = tarfile.DIRTYPE
                ti.size = 0
                tar.addfile(ti)
            else:
                ti.type = tarfile.REGTYPE
                ti.size = len(data)
                tar.addfile(ti, io.BytesIO(data))
    return buf.getvalue()


def build_ipk():
    pkg_version = read_pkg_version()
    output_ipk = os.path.join(PROJECT_DIR, f"luci-app-mt571x_{pkg_version}_all.ipk")
    print(f"Building {output_ipk}...")

    # 1. Build data.tar.gz from luci-app-mt571x/root (including all parent directory entries)
    dir_set = {"./"}
    file_entries = []
    total_size = 0

    for root, dirs, files in os.walk(PKG_ROOT):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        rel_dir = os.path.relpath(root, PKG_ROOT)
        if rel_dir != ".":
            parts = rel_dir.split(os.sep)
            for i in range(1, len(parts) + 1):
                dir_set.add("./" + "/".join(parts[:i]) + "/")

        for f in sorted(files):
            if f.startswith(".") or f.endswith("~"):
                continue
            full_path = os.path.join(root, f)
            rel_path = os.path.relpath(full_path, PKG_ROOT).replace(os.sep, "/")
            arcname = "./" + rel_path

            with open(full_path, "rb") as fp:
                content = fp.read()

            total_size += len(content)
            mode = 0o644
            if (
                rel_path.startswith("usr/bin/")
                or rel_path.startswith("etc/init.d/")
                or rel_path.startswith("etc/hotplug.d/")
                or rel_path.startswith("usr/libexec/rpcd/")
            ):
                mode = 0o755

            file_entries.append((arcname, content, mode, False))

    dir_entries = [(d, None, 0o755, True) for d in sorted(dir_set)]
    data_entries = dir_entries + sorted(file_entries, key=lambda x: x[0])
    data_tar_gz = create_tar_gz_bytes(data_entries)

    # 2. Build control.tar.gz
    control_content = f"""Package: luci-app-mt571x
Version: {pkg_version}
Depends: libc, kmod-usb-serial-option, jq
Section: luci
Architecture: all
Maintainer: TD Tech Modem Community
Installed-Size: {total_size}
Description: LuCI web application for TD Tech MT5710/MT5711 5G/4G Band/Cell Lock and AT Console
""".encode("utf-8")

    conffiles_content = b"/etc/config/mt571x\n"

    postinst_content = b"""#!/bin/sh
[ -n "$IPKG_INSTROOT" ] || {
    chmod +x /usr/bin/mt571x-at
    chmod +x /etc/init.d/mt571x
    chmod +x /etc/hotplug.d/usb/10-mt571x
    chmod +x /usr/libexec/rpcd/mt571x
    /etc/init.d/mt571x enable >/dev/null 2>&1 || true
    /etc/init.d/mt571x stop >/dev/null 2>&1 || true
    /etc/init.d/mt571x start >/dev/null 2>&1 || true
    /etc/init.d/rpcd restart >/dev/null 2>&1 || true
    rm -rf /tmp/luci-*
    exit 0
}
"""
    prerm_content = b"""#!/bin/sh
[ -n "$IPKG_INSTROOT" ] || {
    /etc/init.d/mt571x stop >/dev/null 2>&1 || true
    /etc/init.d/mt571x disable >/dev/null 2>&1 || true
    exit 0
}
"""
    postrm_content = b"""#!/bin/sh
[ -n "$IPKG_INSTROOT" ] || {
    rm -rf /tmp/luci-*
    exit 0
}
"""
    control_entries = [
        ("./", None, 0o755, True),
        ("./control", control_content, 0o644, False),
        ("./conffiles", conffiles_content, 0o644, False),
        ("./postinst", postinst_content, 0o755, False),
        ("./prerm", prerm_content, 0o755, False),
        ("./postrm", postrm_content, 0o755, False),
    ]
    control_tar_gz = create_tar_gz_bytes(control_entries)

    # 3. Build debian-binary
    debian_binary = b"2.0\n"

    # 4. Pack into .ipk (outer tar.gz)
    now = int(time.time())
    with tarfile.open(output_ipk, mode="w:gz", format=tarfile.GNU_FORMAT) as tar:
        for name, data in [
            ("./debian-binary", debian_binary),
            ("./data.tar.gz", data_tar_gz),
            ("./control.tar.gz", control_tar_gz),
        ]:
            ti = tarfile.TarInfo(name=name)
            ti.size = len(data)
            ti.mtime = now
            ti.mode = 0o644
            ti.uid = 0
            ti.gid = 0
            ti.uname = "root"
            ti.gname = "root"
            tar.addfile(ti, io.BytesIO(data))

    size = os.path.getsize(output_ipk)
    print(f"Successfully created {output_ipk} ({size} bytes)")


if __name__ == "__main__":
    build_ipk()
