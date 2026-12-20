#!/usr/bin/env python3

import argparse
import contextlib

import flux
from flux.constants import FLUX_MSGTYPE_REQUEST

parser = argparse.ArgumentParser()
parser.add_argument("--create-fail", action="store_true")
parser.add_argument("--setup-fail", action="store_true")
parser.add_argument("--setup-hang", action="store_true")
parser.add_argument("--post-run-fail", action="store_true")
parser.add_argument("--teardown-hang", action="store_true")
parser.add_argument("--exclude", default="")
parser.add_argument("--bad-rpc", action="store_true")
parser.add_argument("--double-resource-update", action="store_true")

args = parser.parse_args()


def log_resource_update_response(fut):
    try:
        fut.get()
    except OSError as exc:
        print(f"resource-update RPC failed: {exc.strerror}")
    else:
        print("resource-update RPC succeeded")


def create_cb(fh, t, msg, arg):
    failure_tolerance = msg.payload["failure_tolerance"]
    payload = {
        "success": not args.create_fail,
    }
    if args.create_fail:
        payload["errstr"] = "create RPC failed for test purposes"
    if not isinstance(failure_tolerance, int) or failure_tolerance < 0:
        payload["success"] = False
        payload["errstr"] = "bad value for fault_tolerance"
    fh.respond(msg, payload)
    print(f"Responded to create request with {payload}")
    if not payload["success"]:
        return
    if args.bad_rpc:
        fh.rpc(
            "job-manager.dws.resource-update",
            payload={"id": msg.payload["jobid"]},
        )
    else:
        for _ in range(2 if args.double_resource_update else 1):
            fh.rpc(
                "job-manager.dws.resource-update",
                payload={
                    "id": msg.payload["jobid"],
                    "resources": msg.payload["resources"],
                    "exclude": {"not": [{"properties": [args.exclude]}]},
                },
            ).then(log_resource_update_response)


def setup_cb(fh, t, msg, arg):
    if args.setup_hang:
        return
    payload = {"success": not args.setup_fail}
    if args.setup_fail:
        payload["errstr"] = "setup RPC failed for test purposes"
    print(f"Responded to setup request with {payload}")
    fh.respond(msg, payload)
    if args.setup_fail:
        return
    fh.rpc(
        "job-manager.dws.prolog-remove",
        payload={"id": msg.payload["jobid"], "variables": {}, "rabbits": {}},
    )


def post_run_cb(fh, t, msg, arg):
    if args.teardown_hang:
        # a separate teardown rpc is coming; do nothing
        return
    payload = {"success": not args.post_run_fail}
    if args.post_run_fail:
        payload["errstr"] = "post_run RPC failed for test purposes"
    fh.respond(msg, payload)
    print(f"Responded to post_run request with {payload}")
    if not args.post_run_fail:
        fh.rpc(
            "job-manager.dws.epilog-remove",
            payload={"id": msg.payload["jobid"]},
        )
    fh.reactor_stop()


def teardown_cb(fh, t, msg, arg):
    fh.rpc(
        "job-manager.dws.epilog-remove",
        payload={"id": msg.payload["jobid"]},
    )
    fh.reactor_stop()


def abort_cb(fh, t, msg, arg):
    print(f"Received dws.abort RPC with msg {msg.payload}")
    fh.reactor_stop()


def register_services(handle):
    """register dws.* services."""
    serv_reg_fut = handle.service_register("dws")
    for service_name, cb in (
        ("create", create_cb),
        ("setup", setup_cb),
        ("post_run", post_run_cb),
        ("teardown", teardown_cb),
        ("abort", abort_cb),
    ):
        yield handle.msg_watcher_create(
            cb,
            FLUX_MSGTYPE_REQUEST,
            f"dws.{service_name}",
        )
    serv_reg_fut.get()


def main():
    fh = flux.Flux()
    with contextlib.ExitStack() as stack:
        for service in register_services(fh):
            stack.enter_context(service)
        print("DWS service registered")
        fh.reactor_run()


if __name__ == "__main__":
    main()
