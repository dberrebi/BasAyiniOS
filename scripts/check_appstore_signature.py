#!/usr/bin/env python3
"""Report how an iOS app bundle is signed, without printing secrets.

The team id is compared to the expected value and is not printed. With
--require-app-store, the bundle must be an App Store distribution build.
"""

from __future__ import annotations

import argparse
import plistlib
import subprocess
import sys
from pathlib import Path


def identity_kind(authority: str) -> str:
    if authority.startswith(("Apple Distribution:", "iPhone Distribution:")):
        return "distribution"
    if authority.startswith(("Apple Development:", "iPhone Developer:")):
        return "development"
    if not authority:
        return "unsigned"
    return "other"


def profile_kind(profile: dict) -> tuple[str, bool]:
    entitlements = profile.get("Entitlements") or {}
    get_task = bool(entitlements.get("get-task-allow"))
    if profile.get("ProvisionedDevices"):
        kind = "development" if get_task else "ad-hoc"
    elif profile.get("ProvisionsAllDevices"):
        kind = "enterprise"
    else:
        kind = "app-store"
    return kind, get_task


def codesign_fields(app: Path) -> tuple[str, str, str]:
    result = subprocess.run(
        ["codesign", "-dv", "--verbose=4", str(app)],
        capture_output=True,
        text=True,
    )
    identifier = team = authority = ""
    for line in (result.stderr or "").splitlines():
        if line.startswith("Identifier="):
            identifier = line.split("=", 1)[1]
        elif line.startswith("TeamIdentifier="):
            team = line.split("=", 1)[1]
        elif line.startswith("Authority=") and not authority:
            authority = line.split("=", 1)[1]
    if result.returncode != 0 and not authority:
        return identifier, team, ""
    return identifier, team, authority


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--app", type=Path, required=True)
    parser.add_argument("--bundle-id", required=True)
    parser.add_argument("--team-id", required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--require-app-store", action="store_true")
    args = parser.parse_args()

    problems: list[str] = []
    if not args.app.is_dir():
        problems.append(f"{args.label} bundle is missing")
        identifier, team, authority = "", "", ""
        kind, get_task = "missing", False
    else:
        if args.require_app_store:
            verify = subprocess.run(
                ["codesign", "--verify", "--deep", "--strict", str(args.app)],
                capture_output=True,
                text=True,
            )
            if verify.returncode != 0:
                problems.append("codesign --verify failed")
        identifier, team, authority = codesign_fields(args.app)
        kind, get_task = "missing", False
        profile_path = args.app / "embedded.mobileprovision"
        if profile_path.is_file():
            try:
                raw = subprocess.check_output(["security", "cms", "-D", "-i", str(profile_path)])
                profile = plistlib.loads(raw)
            except (subprocess.CalledProcessError, plistlib.InvalidFileException):
                problems.append("provisioning profile could not be read")
                profile = None
            if profile is not None:
                kind, get_task = profile_kind(profile)
                entitlements = profile.get("Entitlements") or {}
                app_id = entitlements.get("application-identifier", "")
                teams = profile.get("TeamIdentifier") or []
                if not teams or app_id != f"{teams[0]}.{identifier}":
                    problems.append("profile application-identifier does not match the signed bundle")
        elif args.require_app_store:
            problems.append("embedded provisioning profile is missing")

    signed_kind = identity_kind(authority)
    print(f"{args.label} bundle identifier: {identifier or 'missing'}")
    print(f"{args.label} identity: {signed_kind}")
    print(f"{args.label} provisioning profile kind: {kind}")
    print(f"{args.label} get-task-allow: {get_task}")
    if team == args.team_id and team:
        print(f"{args.label} TeamIdentifier matches the expected team.")
    else:
        problems.append("TeamIdentifier does not match the expected team")

    if identifier != args.bundle_id:
        problems.append(f"bundle identifier is not {args.bundle_id}")
    if args.require_app_store:
        if signed_kind != "distribution":
            problems.append(f"leaf identity is {signed_kind}")
        if kind != "app-store":
            problems.append(f"profile is {kind}, not an App Store profile")
        if get_task:
            problems.append("get-task-allow is true")

    if args.require_app_store and problems:
        print(f"{args.label} signing check failed: " + "; ".join(problems))
        return 1
    if problems and not args.require_app_store:
        print(f"{args.label} note: " + "; ".join(problems))
    elif args.require_app_store:
        print(f"{args.label} is App Store distribution signed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
