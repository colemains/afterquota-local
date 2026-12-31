"""Generate a per-user startup file. Never starts a process or replaces an existing file."""
import argparse
import os
import plistlib
import sys
from pathlib import Path

LABEL = "local.afterquota.scheduler"


def render(platform,home,python,root,workers=2):
    if type(workers) is not int or not 1 <= workers <= 16:
        raise ValueError("Choose 1 to 16 workers.")
    args = [str(python),"-m","afterquota","--no-open"]
    if workers != 2:
        args.extend(["--workers",str(workers)])
    if platform=="darwin":
        path = home/"Library"/"LaunchAgents"/(LABEL+".plist")
        data = plistlib.dumps(dict(Label=LABEL,WorkingDirectory=str(root),ProgramArguments=args,
                                   RunAtLoad=True,KeepAlive={"SuccessfulExit":False},ThrottleInterval=15))
    elif platform=="linux":
        path = home/".config"/"systemd"/"user"/"afterquota-local.service"
        def escape(s):
            if any(ord(c)<32 for c in s):
                raise ValueError("Use a path without control characters.")
            return s.replace("%","%%")
        cwd = escape(str(root))
        if cwd.endswith((" ","\\")):
            raise ValueError("Choose a directory without a trailing space or backslash.")
        executable = escape(str(python)).replace("\\","\\\\").replace('"','\\"')
        data = (f"""[Unit]
Description=AfterQuota Local scheduler

[Service]
WorkingDirectory={cwd}
ExecStart="{executable}" {" ".join(args[1:])}
Restart=on-failure
RestartSec=15
UMask=0077

[Install]
WantedBy=default.target
""").encode()
    else:
        raise ValueError("Use scripts/start-at-login.ps1 on Windows.")
    return path,data


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save",action="store_true",help="Write only if the file is absent.")
    parser.add_argument("--workers",type=int,choices=range(1,17),default=2)
    options = parser.parse_args()
    if sys.version_info<(3,11):
        parser.error("Use Python 3.11 or newer.")
    try:
        path,data = render(sys.platform,Path.home(),sys.executable,Path(__file__).resolve().parents[1],options.workers)
        if options.save:
            os.umask(0o077)
            path.parent.mkdir(parents=True,exist_ok=True)
            with path.open("xb") as f:
                f.write(data)
            print("Created",path)
            print("Follow docs/operations.md to activate the service.")
        else:
            print("Preview only",path)
            print(data.decode())
    except (ValueError,OSError) as exc:
        parser.error(str(exc))
