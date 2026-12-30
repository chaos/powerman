#!/usr/bin/env python3
###############################################################
# Copyright (C) 2026 The Regents of the University of California.
# (c.f. DISCLAIMER, COPYING)
#
# This file is part of PowerMan, a remote power management program.
# For details, see https://github.com/chaos/powerman.
#
# SPDX-License-Identifier: GPL-2.0-or-later
###############################################################

"""pmsim - power device simulators for the powerman test suite

Usage: pmsim.py MODEL [OPTIONS]

Each model simulates the command line interface of one kind of power
device.  The simulator reads commands from stdin and writes responses to
stdout, so powermand can run it as a coprocess ("pmsim.py MODEL |&").
With --port, it instead listens on a TCP port, accepts one connection,
and talks over that.

To add a model, subclass Device, decorate the subclass with @model(NAME),
or @model(NAME, NAME, ...) for variants that share one class,
and decorate a method with @command(REGEX) for each command the device
accepts.  The method is called with the match groups as arguments.  The
first command whose regex matches the whole input line wins.

This program must run on python 3.6.
"""

import argparse
import re
import selectors
import signal
import socket
import sys
import time

MODELS = {}


def model(*names):
    """Class decorator that registers a Device subclass as model NAME.

    A class may register several names for variants of one device.
    The instance's "model" attribute is the name it was invoked as.
    """

    def register(cls):
        for name in names:
            MODELS[name] = cls
        return cls

    return register


def command(pattern):
    """Method decorator that binds a command regex to a handler."""

    def bind(func):
        func.pattern = re.compile(pattern)
        return func

    return bind


def expand_range(s):
    """Expand a plug list like "3", "[0-3,7]", or "1,4-5" to integers.

    Raise ValueError if the list is malformed.
    """
    if s.startswith("[") and s.endswith("]"):
        s = s[1:-1]
    result = []
    for item in s.split(","):
        m = re.fullmatch(r"(\d+)(?:-(\d+))?", item)
        if not m:
            raise ValueError("bad range: " + s)
        lo = int(m.group(1))
        hi = int(m.group(2)) if m.group(2) is not None else lo
        if hi < lo:
            raise ValueError("bad range: " + s)
        result.extend(range(lo, hi + 1))
    return result


class Device:
    """Base class for a simulated device.

    Subclasses provide @command methods, and may override prompt(),
    banner(), unknown(), and add_arguments().
    """

    def __init__(self, args, infile, outfile):
        self.args = args
        self.model = args.model
        self.infile = infile
        self.outfile = outfile
        self.running = True
        self.commands = []
        for attr in dir(type(self)):
            func = getattr(type(self), attr)
            if callable(func) and hasattr(func, "pattern"):
                self.commands.append((func.pattern, getattr(self, attr)))
        self.commands.sort(key=lambda c: c[1].__func__.__code__.co_firstlineno)

    @classmethod
    def add_arguments(cls, parser):
        """Add model-specific command line options."""

    def write(self, s):
        self.outfile.write(s)
        self.outfile.flush()

    def printf(self, fmt, *args):
        self.write(fmt % args + "\n")

    def banner(self):
        """Text written once before the first prompt."""
        return ""

    def prompt(self):
        """Text written before each command is read."""
        return ""

    def unknown(self, line):
        """Handle a line that matches no command."""

    def readline(self):
        self.write(self.prompt())
        line = self.infile.readline()
        if line == "":
            return None
        return line.rstrip()

    def dispatch(self, line):
        for pattern, handler in self.commands:
            m = pattern.fullmatch(line)
            if m:
                handler(*m.groups())
                return
        self.unknown(line)

    def run(self):
        self.write(self.banner())
        while self.running:
            line = self.readline()
            if line is None:
                break
            self.dispatch(line)


@model("virtual")
class Virtual(Device):
    """A fictional device for testing powerman features.

    It has 16 plugs numbered from 0, with power, beacon, and temperature
    state.  It requires a login, and numbers each prompt and response with
    a sequence number.  Plugs named with --bad-plug report ERROR.
    The "spew" command writes N lines of noise.
    """

    NUM_PLUGS = 16
    SPEW = (
        "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789!@#$%^&*()-_=+[]"
    )

    def __init__(self, args, infile, outfile):
        super().__init__(args, infile, outfile)
        self.seq = -1
        self.logged_in = False
        self.plug = [False] * self.NUM_PLUGS
        self.beacon = [False] * self.NUM_PLUGS
        self.temp = [83 + i for i in range(self.NUM_PLUGS)]
        self.bad = set(args.bad_plug)

    @classmethod
    def add_arguments(cls, parser):
        parser.add_argument(
            "-b",
            "--bad-plug",
            type=int,
            action="append",
            default=[],
            metavar="N",
            help="plug N reports ERROR (may be repeated)",
        )

    def prompt(self):
        self.seq += 1
        return "%d vpc> " % self.seq

    def ok(self):
        self.printf("%d OK", self.seq)

    def badval(self, val):
        self.printf("%d BADVAL: %s", self.seq, val)

    def unknown(self, line):
        self.printf("%d UNKNOWN: %s", self.seq, line)

    def dispatch(self, line):
        if line == "" or line in ("login", "logoff") or self.logged_in:
            super().dispatch(line)
        else:
            self.printf("%d Please login", self.seq)

    def plugs(self, arg):
        """Convert a plug argument to a list of plugs, or None if invalid.

        "*" means all plugs.  A single out-of-range plug is BADVAL.
        """
        if arg == "*":
            return list(range(self.NUM_PLUGS))
        try:
            plugs = expand_range(arg)
        except ValueError:
            self.badval(arg)
            return None
        for n in plugs:
            if n >= self.NUM_PLUGS:
                self.badval(n)
                return None
        return plugs

    def show(self, plugs, func):
        for n in plugs:
            self.printf("plug %d: %s", n, "ERROR" if n in self.bad else func(n))

    def onoff(self, plugs, state):
        for n in plugs:
            self.plug[n] = state
            self.printf("%d: %s", n, "ERROR" if n in self.bad else "OK")

    @command(r"")
    def empty(self):
        pass

    @command(r"login")
    def login(self):
        self.logged_in = True
        self.ok()

    @command(r"logoff")
    def logoff(self):
        self.ok()
        self.running = False

    # Ignore trailing words, as vpcd's sscanf("stat %d") did.
    @command(r"stat (\S+)(?: .*)?")
    def stat(self, arg):
        plugs = self.plugs(arg)
        if plugs is not None:
            self.show(plugs, lambda n: "ON" if self.plug[n] else "OFF")
            self.ok()

    @command(r"beacon (\S+)")
    def beacon_stat(self, arg):
        plugs = self.plugs(arg)
        if plugs is not None:
            self.show(plugs, lambda n: "ON" if self.beacon[n] else "OFF")
            self.ok()

    @command(r"temp (\S+)")
    def temp_stat(self, arg):
        plugs = self.plugs(arg)
        if plugs is not None:
            self.show(plugs, lambda n: str(self.temp[n]))
            self.ok()

    @command(r"on (\S+)")
    def on(self, arg):
        plugs = self.plugs(arg)
        if plugs is not None:
            self.onoff(plugs, True)
            self.ok()

    @command(r"off (\S+)")
    def off(self, arg):
        plugs = self.plugs(arg)
        if plugs is not None:
            self.onoff(plugs, False)
            self.ok()

    @command(r"(flash|unflash) (\S+)")
    def flash(self, cmd, arg):
        plugs = self.plugs(arg)
        if plugs is not None:
            for n in plugs:
                if n in self.bad:
                    self.printf("%d: ERROR", n)
                else:
                    self.beacon[n] = cmd == "flash"
            self.ok()

    @command(r"reset (\S+)")
    def reset(self, arg):
        if self.plugs(arg) is not None:
            time.sleep(1)
            self.ok()

    @command(r"spew (-?\d+)")
    def spew(self, arg):
        count = int(arg)
        if count <= 0:
            self.badval(count)
            return
        n = len(self.SPEW)
        for i in range(count):
            i %= n
            self.write(self.SPEW[i:] + self.SPEW[:i] + "\n")
        self.ok()


@model("swpdu")
class Swpdu(Device):
    """Appro SWPDU with 48 plugs.

    This was written from etc/devices/swpdu.dev, not from the real device,
    so it may not match the device in every detail.  The device writes no
    prompt until it receives the first command.  Any error ends the session.
    """

    NUM_PLUGS = 48

    def __init__(self, args, infile, outfile):
        super().__init__(args, infile, outfile)
        self.plug = [False] * self.NUM_PLUGS
        self.started = False

    def prompt(self):
        if not self.started:
            self.started = True
            return ""
        return "swpdu> "

    def unknown(self, line):
        self.write("Error, exiting")
        sys.exit(1)

    def index(self, arg):
        """Convert a 1-based plug number to an index, or end the session."""
        n = int(arg) - 1
        if n < 0 or n >= self.NUM_PLUGS:
            self.unknown(arg)
        return n

    def show(self, n):
        self.printf("port%d: %s", n + 1, "on" if self.plug[n] else "off")

    @command(r"|exprange on|exprange off")
    def noop(self):
        pass

    @command(r"status")
    def status_all(self):
        for n in range(self.NUM_PLUGS):
            self.show(n)

    @command(r"status (\d+)")
    def status(self, arg):
        self.show(self.index(arg))

    @command(r"(on|off) (\d+)")
    def onoff(self, cmd, arg):
        self.plug[self.index(arg)] = cmd == "on"

    @command(r"cycle (\d+)")
    def cycle(self, arg):
        n = self.index(arg)
        self.plug[n] = False
        time.sleep(2)
        self.plug[n] = True


@model("icebox-v2", "icebox-v3", "icebox-v4")
class Icebox(Device):
    """Linux Networx ICE box, firmware v2, v3, or v4.

    It has 10 power plugs numbered from 1, and 12 beacons and temperature
    sensors.  v2 reports temperature with "ts *" and has no beacons.
    v3 and v4 differ only in the banner.
    """

    NUM_PLUGS = 10
    NUM_PLUGS_EXT = 12
    BANNER = {"icebox-v2": "V2.1", "icebox-v3": "V3.0", "icebox-v4": "V4.0"}

    def __init__(self, args, infile, outfile):
        super().__init__(args, infile, outfile)
        self.v2 = self.model == "icebox-v2"
        self.logged_in = False
        self.plug = [0] * self.NUM_PLUGS
        self.beacon = ["OFF"] * self.NUM_PLUGS_EXT
        self.temp = [73 + i for i in range(self.NUM_PLUGS_EXT)]

    def reply(self, s):
        self.write(s + "\r\n")

    def banner(self):
        return self.BANNER[self.model] + "\r\n"

    def ok(self):
        self.reply("OK")

    def unknown(self, line):
        self.reply("ERROR 0")

    def dispatch(self, line):
        if self.logged_in:
            super().dispatch(line)
        elif line == "auth icebox":
            self.logged_in = True
            self.ok()
        else:
            self.reply("ERROR 4")

    def index(self, arg, count):
        """Convert a 1-based plug number to an index, or None if invalid."""
        n = int(arg) - 1
        return n if 0 <= n < count else None

    def fields(self, fmt, values):
        self.reply(" ".join(fmt % (i + 1, v) for i, v in enumerate(values)))

    @command(r"q")
    def quit(self):
        self.running = False

    @command(r"[pn]s \*")
    def power_status(self):
        self.fields("N%d:%d", self.plug)
        self.ok()

    @command(r"be \*")
    def beacon_status(self):
        if self.v2:
            return self.unknown("")
        self.fields("N%d:%s", self.beacon)
        self.ok()

    @command(r"is \*")
    def temp_status_v3(self):
        if self.v2:
            return self.unknown("")
        self.fields("N%d:%d:", self.temp)
        self.ok()

    @command(r"ts \*")
    def temp_status_v2(self):
        if not self.v2:
            return self.unknown("")
        self.fields("N%d:%d,0,0,0", self.temp)
        self.ok()

    @command(r"(ph|pl|rp) (\*|\d+)")
    def power(self, cmd, arg):
        if arg == "*":
            plugs = range(self.NUM_PLUGS)
        else:
            n = self.index(arg, self.NUM_PLUGS)
            if n is None:
                return self.unknown("")
            plugs = [n]
        if cmd != "rp":
            for n in plugs:
                self.plug[n] = 1 if cmd == "ph" else 0
        self.ok()

    @command(r"be (\d+) (on|off)")
    def beacon_set(self, arg, state):
        n = self.index(arg, self.NUM_PLUGS_EXT)
        if self.v2 or n is None:
            return self.unknown("")
        self.beacon[n] = state.upper()
        self.ok()


def accept_one(port):
    """Listen on all addresses for PORT and return one accepted socket."""
    listeners = []
    error = None
    for family, socktype, proto, _, addr in socket.getaddrinfo(
        None, port, socket.AF_UNSPEC, socket.SOCK_STREAM, 0, socket.AI_PASSIVE
    ):
        try:
            s = socket.socket(family, socktype, proto)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if family == socket.AF_INET6:
                s.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
            s.bind(addr)
            s.listen(5)
            listeners.append(s)
        except OSError as e:
            error = e
    if not listeners:
        sys.exit("pmsim: %s" % error)
    sel = selectors.DefaultSelector()
    for s in listeners:
        sel.register(s, selectors.EVENT_READ)
    key, _ = sel.select()[0]
    conn, _ = key.fileobj.accept()
    for s in listeners:
        s.close()
    return conn


def main():
    parser = argparse.ArgumentParser(
        prog="pmsim", description="Simulate a power device."
    )
    sub = parser.add_subparsers(dest="model", metavar="MODEL")
    sub.required = True
    for name in sorted(MODELS):
        cls = MODELS[name]
        p = sub.add_parser(name, help=(cls.__doc__ or "").split("\n")[0])
        p.add_argument(
            "-p",
            "--port",
            metavar="PORT",
            help="accept one TCP connection on PORT instead of using stdio",
        )
        cls.add_arguments(p)
    args = parser.parse_args()

    # Restore the default so a closed pipe ends the simulator, like the
    # end of input does, instead of raising an exception.
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)

    if args.port:
        conn = accept_one(args.port)
        infile = conn.makefile("r", encoding="ascii", newline="")
        outfile = conn.makefile("w", encoding="ascii", newline="")
    else:
        infile, outfile = sys.stdin, sys.stdout

    MODELS[args.model](args, infile, outfile).run()


if __name__ == "__main__":
    main()

# vi:tabstop=4 shiftwidth=4 expandtab
