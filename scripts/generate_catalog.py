#!/usr/bin/env python3
"""Generate apps.json and export icons from a Flatpak OSTree repo's AppStream data."""

from __future__ import annotations

import argparse
import gzip
import json
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

CATEGORY_LABELS = {
    "AudioVideo": "Media",
    "Audio": "Audio",
    "Video": "Video",
    "Development": "Developer",
    "Education": "Education",
    "Game": "Games",
    "Graphics": "Graphics",
    "Photography": "Photography",
    "Network": "Network",
    "Office": "Office",
    "Science": "Science",
    "Settings": "Settings",
    "System": "System",
    "Utility": "Utilities",
}


def text_of(elem: ET.Element | None) -> str:
    if elem is None:
        return ""
    return " ".join("".join(elem.itertext()).split())


def parse_description(desc_elem: ET.Element | None) -> list[str]:
    if desc_elem is None:
        return []
    paragraphs = [text_of(p) for p in desc_elem.findall("p")]
    paragraphs = [p for p in paragraphs if p]
    if not paragraphs:
        fallback = text_of(desc_elem)
        if fallback:
            paragraphs.append(fallback)
    return paragraphs


def parse_release(releases_elem: ET.Element | None) -> tuple[str, str, list[str]]:
    if releases_elem is None:
        return "", "", []
    rel = releases_elem.find("release")
    if rel is None:
        return "", "", []
    version = rel.attrib.get("version", "").strip()
    date = rel.attrib.get("date", "").strip()
    notes: list[str] = []
    desc = rel.find("description")
    if desc is not None:
        for li in desc.findall(".//li"):
            t = text_of(li)
            if t:
                notes.append(t)
        if not notes:
            for p in desc.findall("p"):
                t = text_of(p)
                if t:
                    notes.append(t)
    return version, date, notes


def pick_category(comp: ET.Element) -> str:
    cats = [text_of(c) for c in comp.findall("./categories/category")]
    cats = [c for c in cats if c]
    if "Photography" in cats:
        return "Photography"
    for cat in cats:
        if cat in CATEGORY_LABELS:
            return CATEGORY_LABELS[cat]
    return cats[0] if cats else "Apps"


def resolve_icon(
    comp: ET.Element, app_id: str, arch_dir: Path, out_icons_dir: Path
) -> str:
    cached_names = [
        text_of(icon)
        for icon in comp.findall("icon")
        if icon.attrib.get("type") == "cached" and text_of(icon)
    ]
    for size in ("128x128", "64x64"):
        for name in cached_names:
            candidate = arch_dir / "icons" / size / name
            if candidate.is_file():
                out_icons_dir.mkdir(parents=True, exist_ok=True)
                ext = candidate.suffix or ".png"
                dest = out_icons_dir / f"{app_id}{ext}"
                shutil.copy2(candidate, dest)
                return f"icons/{app_id}{ext}"

    for icon in comp.findall("icon"):
        if icon.attrib.get("type") == "remote" and text_of(icon):
            return text_of(icon)
    return ""


def load_appstream_xml(arch_dir: Path) -> ET.Element | None:
    gz_path = arch_dir / "appstream.xml.gz"
    xml_path = arch_dir / "appstream.xml"
    try:
        if gz_path.is_file():
            with gzip.open(gz_path, "rb") as fh:
                return ET.fromstring(fh.read())
        if xml_path.is_file():
            return ET.fromstring(xml_path.read_bytes())
    except (OSError, ET.ParseError) as exc:
        print(f"warning: failed to parse AppStream in {arch_dir}: {exc}", file=sys.stderr)
    return None


def iter_appstream_sources(repo_dir: Path, tmp_root: Path) -> list[tuple[str, Path]]:
    """Return (arch, dir) pairs from extracted repo/appstream/ or OSTree branches."""
    sources: list[tuple[str, Path]] = []
    appstream_root = repo_dir / "appstream"
    if appstream_root.is_dir():
        for arch_dir in sorted(p for p in appstream_root.iterdir() if p.is_dir()):
            sources.append((arch_dir.name, arch_dir))
        if sources:
            return sources

    if not (repo_dir / "config").is_file() or shutil.which("ostree") is None:
        return sources

    try:
        res = subprocess.run(
            ["ostree", "refs", f"--repo={repo_dir}"],
            check=True,
            capture_output=True,
            text=True,
        )
    except subprocess.CalledProcessError as exc:
        print(f"warning: failed to list OSTree refs: {exc}", file=sys.stderr)
        return sources

    refs_by_arch: dict[str, str] = {}
    for line in res.stdout.splitlines():
        ref = line.strip()
        if ref.startswith("appstream2/"):
            arch = ref.split("/", 1)[1]
            refs_by_arch[arch] = ref  # prefer appstream2
        elif ref.startswith("appstream/"):
            arch = ref.split("/", 1)[1]
            refs_by_arch.setdefault(arch, ref)

    for arch in sorted(refs_by_arch):
        ref = refs_by_arch[arch]
        dest = tmp_root / arch
        try:
            subprocess.run(
                ["ostree", "checkout", f"--repo={repo_dir}", "--user-mode", ref, str(dest)],
                check=True,
                capture_output=True,
                text=True,
            )
            sources.append((arch, dest))
        except subprocess.CalledProcessError as exc:
            print(f"warning: failed to checkout {ref}: {exc}", file=sys.stderr)
    return sources


def generate_catalog(repo_dir: Path, out_dir: Path) -> dict:
    out_icons_dir = out_dir / "icons"
    apps_by_id: dict[str, dict] = {}

    with tempfile.TemporaryDirectory(prefix="flatpak-appstream-") as tmp:
        for arch, arch_dir in iter_appstream_sources(repo_dir, Path(tmp)):
            root = load_appstream_xml(arch_dir)
            if root is None:
                continue

            for comp in root.findall("component"):
                comp_type = comp.attrib.get("type", "")
                if comp_type not in ("desktop-application", "desktop"):
                    continue

                raw_id = text_of(comp.find("id"))
                if not raw_id:
                    continue
                app_id = raw_id.removesuffix(".desktop")

                if app_id in apps_by_id:
                    if arch not in apps_by_id[app_id]["arches"]:
                        apps_by_id[app_id]["arches"].append(arch)
                    if not apps_by_id[app_id]["icon"]:
                        apps_by_id[app_id]["icon"] = resolve_icon(
                            comp, app_id, arch_dir, out_icons_dir
                        )
                    continue

                version, updated, release_notes = parse_release(comp.find("releases"))
                homepage = ""
                issues = ""
                for url in comp.findall("url"):
                    utype = url.attrib.get("type", "")
                    uval = text_of(url)
                    if utype == "homepage" and not homepage:
                        homepage = uval
                    elif utype == "bugtracker" and not issues:
                        issues = uval

                screenshot = ""
                for img in comp.findall("./screenshots/screenshot/image"):
                    uval = text_of(img)
                    if uval:
                        screenshot = uval
                        break

                developer = text_of(comp.find("./developer/name")) or text_of(
                    comp.find("developer_name")
                )

                apps_by_id[app_id] = {
                    "id": app_id,
                    "name": text_of(comp.find("name")) or app_id,
                    "summary": text_of(comp.find("summary")),
                    "category": pick_category(comp),
                    "version": version,
                    "updated": updated,
                    "license": text_of(comp.find("project_license")),
                    "arches": [arch],
                    "developer": developer or "Ranjandas",
                    "icon": resolve_icon(comp, app_id, arch_dir, out_icons_dir),
                    "screenshot": screenshot,
                    "homepage": homepage,
                    "issues": issues,
                    "description": parse_description(comp.find("description")),
                    "releaseNotes": release_notes,
                }

    apps = sorted(apps_by_id.values(), key=lambda a: a["name"].lower())
    for app in apps:
        app["arches"].sort()

    catalog = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "repo_title": "Ranjandas",
        "repo_name": "ranjandas",
        "remote_url": "https://flatpak.ranjandas.me/ranjandas.flatpakrepo",
        "gpg_key_id": "8FFC3712598D0967",
        "apps": apps,
    }

    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / "apps.json"
    out_file.write_text(json.dumps(catalog, indent=2) + "\n", encoding="utf-8")
    return catalog


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path("repo"), help="OSTree repo directory")
    parser.add_argument("--out", type=Path, default=Path("site"), help="Output directory for apps.json and icons/")
    args = parser.parse_args()

    catalog = generate_catalog(args.repo, args.out)
    print(f"Generated {args.out / 'apps.json'} with {len(catalog['apps'])} app(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
