"""Command line: python -m jobscout run | scan-once SOURCE | rescore | set-password | stats"""
from __future__ import annotations

import argparse
import getpass
import logging
import sys
import threading

from . import config, db, scanner, web
from .sources import ALL


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="jobscout")
    p.add_argument("--config", help="path to config.json (default /etc/jobscout/config.json)")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("run", help="scanner + website (what the service runs)")
    one = sub.add_parser("scan-once", help="run one source now and print what it found")
    one.add_argument("source", choices=sorted(ALL))
    one.add_argument("--full", action="store_true")
    sub.add_parser("rescore", help="score all stored jobs again (after groups.json changed)")
    sub.add_parser("set-password", help="set the website password")
    sub.add_parser("stats", help="jobs per source")
    a = p.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    cfg = config.load(a.config)
    if a.cmd == "set-password":
        pw = getpass.getpass("New website password: ")
        if len(pw) < 8 or pw != getpass.getpass("Again: "):
            print("Passwords differ or shorter than 8 characters. Nothing changed.")
            return 1
        cfg["password_hash"] = web.hash_password(pw)
        config.save(cfg)
        print("Password saved. Restart: systemctl restart jobscout")
        return 0
    con = db.connect(cfg["data_dir"])
    if a.cmd == "rescore":
        print(f"Rescored {scanner.rescore(cfg, con)} jobs.")
    elif a.cmd == "stats":
        for r in con.execute("SELECT source, COUNT(*), SUM(closed_at IS NULL) FROM jobs GROUP BY source"):
            print(f"{r[0]:10} {r[1]:6} stored, {r[2] or 0:6} open")
    elif a.cmd == "scan-once":
        from .match import load_groups
        from .net import Http
        ctx = scanner.Ctx(cfg, con, Http(cfg.get("request_delay_s", 3.0)), load_groups(cfg["cv_dir"]))
        scanner.run_source(ctx, a.source, a.full)
        print(db.get_run(con, a.source))
    elif a.cmd == "run":
        srv = web.serve(cfg, db.connect(cfg["data_dir"]))   # own connection for the website thread
        stop = threading.Event()
        t = threading.Thread(target=scanner.loop, args=(cfg, con, stop), daemon=True)
        t.start()
        logging.getLogger("jobscout").info("website on http://%s:%s", cfg["listen_host"], cfg["listen_port"])
        try:
            srv.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            stop.set()
            srv.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
