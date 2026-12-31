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
first command whose regex matches the whole input line wins.  A device
with menus can set self.state and give each command the state it is
valid in.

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


def command(pattern, state=None):
    """Method decorator that binds a command regex to a handler.

    If STATE is set, the command is only accepted while the device's
    "state" attribute equals it, e.g. while a particular menu is active.
    """

    def bind(func):
        func.pattern = re.compile(pattern)
        func.state = state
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


def expand_hostlist(s):
    """Expand a hostlist like "t[0-3,7]" or "a1,b[01-02]" to host names.

    Only one bracketed range per host is supported.  Zero padding in a
    range, as in "[01-02]", is kept.  Raise ValueError if malformed.
    """
    hosts = []
    for item in re.split(r",(?![^\[]*\])", s):
        m = re.fullmatch(r"([^\[\]]*)\[([^\]]*)\]([^\[\]]*)", item)
        if not m:
            if "[" in item or "]" in item:
                raise ValueError("bad hostlist: " + s)
            hosts.append(item)
            continue
        prefix, ranges, suffix = m.groups()
        for r in ranges.split(","):
            lo, _, hi = r.partition("-")
            if not lo.isdigit() or (hi and not hi.isdigit()):
                raise ValueError("bad hostlist: " + s)
            width = len(lo) if lo.startswith("0") else 0
            for n in range(int(lo), int(hi or lo) + 1):
                hosts.append("%s%0*d%s" % (prefix, width, n, suffix))
    return hosts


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
        self.state = None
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
            state = handler.__func__.state
            if state is not None and state != self.state:
                continue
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


@model("baytech-rpc3-nc", "baytech-rpc3-de", "baytech-rpc28-nc")
class BaytechNC(Device):
    """BayTech RPC3-NC, RPC-3/4(A)DE, or RPC-28-NC.

    These have a command line interface with no login.  Plugs are numbered
    from 1, and plug 0 means all plugs.  The RPC-28 alternates between two
    prompts, which the device script must handle.  Only the commands that
    the device scripts use are simulated.
    """

    CONFIG = {
        "baytech-rpc3-nc": {
            "plugs": 8,
            "prompts": ["RPC3-NC>"],
            "banner": "\r\n\r\nRPC3-NC Series\r\n(C) 2002 by BayTech\r\nF4.00\r\n"
            "\r\nOption(s) Installed:\r\nTrue RMS Current\r\n"
            "Internal Temperature\r\nTrue RMS Voltage\r\n\r\n",
            "header": "\r\n\r\n   Average Power:     338 Watts\r\n"
            "True RMS Voltage:   120.9 Volts\r\n"
            "True RMS Current:     2.9 Amps\r\n"
            "Maximum Detected:     4.3 Amps\r\n"
            " Circuit Breaker:       Good\r\n\r\n"
            "Internal Temperature:  40.0 C\r\n\r\n\r\n",
            "outlet": ["%2d)...Outlet %2d       : %s          \r\n"],
            "footer": '\r\nType "Help" for a list of commands\r\n\r\n',
        },
        "baytech-rpc3-de": {
            "plugs": 8,
            "prompts": ["RPC-4>"],
            "banner": "\r\n\r\nRPC-3/4(A)DE Series\r\n(C) 2004 BayTech\r\nF1.08\r\n"
            "\r\nOption(s) Installed:\r\nTrue RMS Voltage\r\n"
            "True RMS Current\r\nInternal Temperature\r\n\r\n",
            "header": "\r\n\r\n" + "-" * 79 + "\r\n"
            "|    Outlet      | True RMS  | Peak RMS  |  True RMS   |"
            "   Average  |  Volt-  |\r\n"
            "|    Group       |  Current  |  Current  |   Voltage   |"
            "    Power   |  Amps   |\r\n" + "-" * 79 + "\r\n"
            "|  Outlet  1-4   |  1.8 Amps |  2.3 Amps | 122.5 Volts |"
            "  216 Watts |  220 VA |\r\n"
            "|  Outlet  5-8   |  2.4 Amps |  5.0 Amps | 122.1 Volts |"
            "  269 Watts |  277 VA |\r\n" + "-" * 79 + "\r\n"
            "\r\nInternal Temperature:  78.8 F\r\n\r\n"
            "Switch 1: Open 2: Open\r\n\r\n",
            "outlet": ["%2d)...Outlet %2d       : %s           \r\n"],
            "footer": "\r\n\r\nType Help for a list of commands\r\n\r\n",
        },
        "baytech-rpc28-nc": {
            "plugs": 20,
            "prompts": ["RPC-28A>", "RPC-28>"],
            "banner": "RPC-28 Series\n(C) 2000 by BayTech\nF3.01\n\n"
            "Option(s) Installed:\nTrue RMS Current\nInternal Temperature\n"
            "True RMS Voltage\n\n",
            "header": "\r\n                    Outlet  1-10         Outlet 11-21 \r\n"
            "   Average Power:     619 Watts     :        5 Watts \r\n"
            "True RMS Voltage:   117.9 Volts     :    118.8 Volts \r\n"
            "True RMS Current:     5.4 Amps      :      0.1 Amps\r\n"
            "Maximum Detected:     6.9 Amps      :      2.8 Amps\r\n"
            " Circuit Breaker:       Good        :        Good  \r\n\r\n"
            "Internal Temperature:  30.0 C\r\n\r\n\r\n",
            "outlet": [
                "%2d)...Outlet %2d       : %s          ",
                "%2d)...Outlet %2d       : %s          \r\n",
            ],
            "footer": '\r\nType "Help" for a list of commands\r\n\r\n',
        },
    }

    def __init__(self, args, infile, outfile):
        super().__init__(args, infile, outfile)
        self.config = self.CONFIG[self.model]
        self.plug = ["Off"] * self.config["plugs"]
        self.seq = 0

    def banner(self):
        return self.config["banner"]

    def prompt(self):
        prompts = self.config["prompts"]
        self.seq += 1
        return prompts[(self.seq - 1) % len(prompts)]

    def unknown(self, line):
        self.write("Input error\r\n\r\n")

    def outlets(self):
        """Return the outlet status lines."""
        fmts = self.config["outlet"]
        return "".join(
            fmts[i % len(fmts)] % (i + 1, i + 1, state)
            for i, state in enumerate(self.plug)
        )

    @command(r"")
    def empty(self):
        pass

    @command(r"logoff|logout|exit")
    def logoff(self):
        self.running = False

    @command(r"status")
    def status(self):
        c = self.config
        self.write(c["header"] + self.outlets() + c["footer"])

    @command(r"(on|off) (\d+)")
    def onoff(self, cmd, arg):
        n = int(arg)
        state = "On " if cmd == "on" else "Off"
        if n == 0:
            self.plug = [state] * len(self.plug)
        elif n <= len(self.plug):
            self.plug[n - 1] = state
        else:
            self.unknown(arg)


@model("baytech-rpc3")
class BaytechRPC3(Device):
    """BayTech RPC-3, which has a password and a menu system.

    After the password "baytech", select 1 from the main menu to reach
    outlet control, where the outlet status is shown before each prompt.
    Only the commands that the device script uses are simulated.
    """

    NUM_PLUGS = 8
    WELCOME = (
        "\r\n\r\n\r\n        RPC-3 Telnet Host\r\n"
        "    Revision F 5.01, (C) 2001 \r\n"
        "    Bay Technical Associates\r\n"
        "    Unit ID: BT RPC3-20\r\n"
    )
    LOGIN = "\r\n    Enter password>"
    BANNER = (
        "  Option(s) installed:\r\n  True RMS Current\r\n"
        "  Internal Temperature\r\n\r\n\r\n"
    )
    MENU = (
        "\r\n  RPC-3 Menu:\r\n\r\n"
        "    1)...Outlet Control\r\n"
        "    2)...Manage Users\r\n"
        "    3)...Configuration\r\n"
        "    4)...Unit Status\r\n"
        "    5)...Reset Unit\r\n"
        "    6)...Logout\r\n\r\n"
        "  Enter Selection>"
    )
    OUTLET_HEADER = (
        "  True RMS current:  1.7 Amps\r\n"
        "  Maximum Detected:  2.5 Amps\r\n\r\n"
        "  Internal Temperature: 32.0 C\r\n\r\n"
        "  Circuit Breaker: On \r\n\r\n"
        "  Selection   Outlet    Outlet   Power\r\n"
        "    Number     Name     Number   Status\r\n"
    )
    OUTLET = "      %d       Outlet %d    %d       %s \r\n"
    OUTLET_FOOTER = '\r\n  Type "Help" for a list of commands\r\n\r\n'
    PROMPT = "  RPC-3>"

    def __init__(self, args, infile, outfile):
        super().__init__(args, infile, outfile)
        self.plug = ["Off"] * self.NUM_PLUGS
        self.state = "login"

    def banner(self):
        return self.WELCOME

    def prompt(self):
        if self.state == "login":
            return self.LOGIN
        if self.state == "menu":
            return self.MENU
        outlets = "".join(
            self.OUTLET % (i + 1, i + 1, i + 1, state)
            for i, state in enumerate(self.plug)
        )
        return self.OUTLET_HEADER + outlets + self.OUTLET_FOOTER + self.PROMPT

    def unknown(self, line):
        if self.state == "login":
            self.write("    Invalid password.\r\n\r\n")
        else:
            self.write("\r\n  Input error.\r\n\r\n")

    @command(r"baytech", state="login")
    def login(self):
        self.write(self.BANNER)
        self.state = "menu"

    @command(r"1", state="menu")
    def outlet_control(self):
        self.state = "outlet"

    @command(r"6", state="menu")
    def menu_logout(self):
        self.running = False

    @command(r"menu", state="outlet")
    def menu(self):
        self.state = "menu"

    @command(r"logout", state="outlet")
    def logout(self):
        self.running = False

    @command(r"status", state="outlet")
    def status(self):
        pass

    @command(r"(on|off) (\d+)", state="outlet")
    def onoff(self, cmd, arg):
        n = int(arg)
        state = "On " if cmd == "on" else "Off"
        if n == 0:
            self.plug = [state] * self.NUM_PLUGS
        elif n <= self.NUM_PLUGS:
            self.plug[n - 1] = state
        else:
            self.unknown(arg)


@model("apc-aos6")
class ApcAos6(Device):
    """APC Switched Rack PDU, Network Management Card firmware AOS v6.

    This was written from the Switched Rack PDU AP89XX User Guide
    (990-5569M-001), not from the real device.  After logging in as apc/apc, commands such as "olOn 3" are
    given at the "apc>" prompt.  Outlets may be given as "all", or as a
    number, range, or list like "1,3-5".  The --outlet-name option gives
    every outlet a name, as with olName, which shows up in olStatus.
    """

    NUM_PLUGS = 24
    BANNER = (
        "\r\n\r\nAmerican Power Conversion               "
        "Network Management Card AOS      v6.7.2\r\n"
        "(c)Copyright 2019 All Rights Reserved    "
        "RPDU 2g v6.7.2\r\n\r\n"
    )

    def __init__(self, args, infile, outfile):
        super().__init__(args, infile, outfile)
        self.plug = [False] * self.NUM_PLUGS
        self.state = "user"

    @classmethod
    def add_arguments(cls, parser):
        parser.add_argument(
            "--outlet-name",
            metavar="NAME",
            help='name every outlet NAME rather than "Outlet N"',
        )

    def banner(self):
        return self.BANNER

    def prompt(self):
        if self.state == "user":
            return "User Name : "
        if self.state == "password":
            return "Password  : "
        return "apc>"

    def unknown(self, line):
        if self.state == "user":
            self.state = "password"
        elif self.state == "password":
            self.state = "user"
            self.write("\r\n")
        else:
            self.write("E101: Command Not Found\r\n")

    def outlets(self, arg):
        """Convert an outlet argument to a list of indices, or None."""
        if arg == "all":
            return list(range(self.NUM_PLUGS))
        try:
            plugs = [n - 1 for n in expand_range(arg)]
        except ValueError:
            plugs = []
        if not plugs or any(n < 0 or n >= self.NUM_PLUGS for n in plugs):
            self.write("E102: Parameter Error\r\n")
            return None
        return plugs

    def name(self, n):
        return self.args.outlet_name or "Outlet %d" % (n + 1)

    @command(r"apc", state="user")
    def user(self):
        self.state = "password"

    @command(r"apc", state="password")
    def password(self):
        self.state = "cli"

    @command(r"", state="cli")
    def empty(self):
        pass

    @command(r"quit", state="cli")
    def quit(self):
        self.write("Bye.\r\n")
        self.running = False

    @command(r"olStatus (\S+)", state="cli")
    def status(self, arg):
        plugs = self.outlets(arg)
        if plugs is not None:
            self.write("E000: Success\r\n")
            for n in plugs:
                state = "On" if self.plug[n] else "Off"
                self.write("%d: %s: %s\r\n" % (n + 1, self.name(n), state))

    @command(r"ol(On|Off) (\S+)", state="cli")
    def onoff(self, cmd, arg):
        plugs = self.outlets(arg)
        if plugs is not None:
            for n in plugs:
                self.plug[n] = cmd == "On"
            self.write("E000: Success\r\n")


@model("dli")
class DLI(Device):
    """Digital Loggers LPC, as driven through httppower.

    This simulates httppower talking to the device's web interface, so
    "get" and "post" return the HTML pages the device serves.  Plugs are
    numbered from 1.  Credentials are admin:admin.
    """

    NUM_PLUGS = 8
    POST = """\
<HTML><HEAD>

<META HTTP-EQUIV="refresh" content="0; URL=/index.htm">

</HEAD><BODY></BODY>
"""
    GET = """\
<html>
<head>

<META HTTP-EQUIV="Refresh" CONTENT="300">
<title>Outlet Control  - Lite Power Controller</title></head>

<body alink="#0000FF" vlink="#0000FF">
<FONT FACE="Arial, Helvetica, Sans-Serif">
<table width="100%%" cellspacing=0 cellpadding=0>
<tr>
<td valign=top width="17%%" height="100%%">

    <!-- menu -->
    <table width="100%%" height="100%%" align=center border=0 cellspacing=1 cellpadding=0>
    <tr><td valign=top bgcolor="#F4F4F4">
    <table width="100%%" cellpadding=1 cellspacing=5>

    <tr><td align=center>
    <table><tr><td><a href="http://www.webpowerswitch.com/"><img src=logo.gif width=195 height=65 border=0></a></td>
    <td><b><font size=-1>Ethernet Power Controller</font></b></td></tr></table>
    <hr>
    </td></tr>



<tr><td nowrap><b><a href="/index.htm">Outlet Control</a></b></td></tr>
<tr><td nowrap><b><a href="/admin.htm">Setup</a></b></td></tr>



<tr><td nowrap><b><a href="/ap.htm">AutoPing</a></b></td></tr>
<tr><td nowrap><b><a href="/logout">Logout</a></b></td></tr>
<tr><td nowrap><b><a href="http://www.digital-loggers.com/lpchelp.html">Help</a></b></td></tr>

<tr><td><hr></td></tr>


<tr><td><b><a href="http://www.digital-loggers.com">Link 1</a></b></td></tr>

<tr><td><b><a href="http://www.digital-loggers.com">Link 2</a></b></td></tr>

<tr><td><b><a href="http://www.digital-loggers.com">Link 3</a></b></td></tr>

<tr><td><b><a href="http://www.digital-loggers.com">Link 4</a></b></td></tr>


    </table>
    </td></tr>


    <tr><td valign=bottom height="100%%" bgcolor="#F4F4F4">
    <small>Version 1.2.1 (Aug 23 2007 / 20:14:33) 1555A5A1-D43E3FC2</small>
    </td></tr>
    <tr><td valign=bottom height="100%%" bgcolor="#F4F4F4">
    <small>S/N:0000130175</small>
    </td></tr>

    </table>
    <!-- /menu -->

</td>
<td valign=top width="83%%">

    <!-- heading table -->
    <table width="100%%" align=center border=0 cellspacing=1 cellpadding=3>

        <tr>
        <th bgcolor="#DDDDFF" align=left>
        Controller: Lite Power Controller
        </th>
        </tr>

        <tr bgcolor="#FFFFFF" align=left>
        <td>
        Uptime:     0:35:01 <!-- 2101s up -->
        </td>
        </tr>

    </table>
    <!-- /heading table -->

    <br>

    <!-- individual control table -->
    <table width="100%%" align=center border=0 cellspacing=1 cellpadding=3>

        <tr>
        <th bgcolor="#DDDDFF" colspan=5 align=left>
        Individual Control
        </th>
        </tr>

        <!-- heading rows -->
        <tr bgcolor="#DDDDDD">
        <th>#</th>
        <th align=left>Name</th>
        <th align=left>State</th>
        <th align=left colspan=2>Action</th>
        </tr>
        <!-- /heading rows -->




<tr bgcolor="#F4F4F4"><td align=center>1</td>
<td>Outlet 1</td><td>
<b><font color=red>%s</font></b></td><td>
<a href=outlet?1=ON>Switch ON</a>
</td><td>
<!-- <a href=outlet?1=CCL>Cycle</a> -->
</td></tr>


<tr bgcolor="#F4F4F4"><td align=center>2</td>
<td>Outlet 2</td><td>
<b><font color=red>%s</font></b></td><td>
<a href=outlet?2=ON>Switch ON</a>
</td><td>
<!-- <a href=outlet?2=CCL>Cycle</a> -->
</td></tr>


<tr bgcolor="#F4F4F4"><td align=center>3</td>
<td>Outlet 3</td><td>
<b><font color=red>%s</font></b></td><td>
<a href=outlet?3=ON>Switch ON</a>
</td><td>
<!-- <a href=outlet?3=CCL>Cycle</a> -->
</td></tr>


<tr bgcolor="#F4F4F4"><td align=center>4</td>
<td>Outlet 4</td><td>
<b><font color=red>%s</font></b></td><td>
<a href=outlet?4=ON>Switch ON</a>
</td><td>
<!-- <a href=outlet?4=CCL>Cycle</a> -->
</td></tr>


<tr bgcolor="#F4F4F4"><td align=center>5</td>
<td>Outlet 5</td><td>
<b><font color=red>%s</font></b></td><td>
<a href=outlet?5=ON>Switch ON</a>
</td><td>
<!-- <a href=outlet?5=CCL>Cycle</a> -->
</td></tr>


<tr bgcolor="#F4F4F4"><td align=center>6</td>
<td>Outlet 6</td><td>
<b><font color=red>%s</font></b></td><td>
<a href=outlet?6=ON>Switch ON</a>
</td><td>
<!-- <a href=outlet?6=CCL>Cycle</a> -->
</td></tr>


<tr bgcolor="#F4F4F4"><td align=center>7</td>
<td>Outlet 7</td><td>
<b><font color=red>%s</font></b></td><td>
<a href=outlet?7=ON>Switch ON</a>
</td><td>
<!-- <a href=outlet?7=CCL>Cycle</a> -->
</td></tr>


<tr bgcolor="#F4F4F4"><td align=center>8</td>
<td>Outlet 8</td><td>
<b><font color=red>%s</font></b></td><td>
<a href=outlet?8=ON>Switch ON</a>
</td><td>
<!-- <a href=outlet?8=CCL>Cycle</a> -->
</td></tr>


    </table>
    <!-- /individual control table -->

    <br>

<table width="100%%" align=center border=0 cellspacing=1 cellpadding=3>
<tr><th bgcolor="#DDDDFF" align=left>Master Control</th></tr>
<tr><td bgcolor="#F4F4F4" align=left><a href=outlet?a=OFF>All outlets OFF</a></td></tr>
<tr><td bgcolor="#F4F4F4" align=left><a href=outlet?a=ON>All outlets ON</a></td></tr>
<tr><td bgcolor="#F4F4F4" align=left><a href=outlet?a=CCL>Cycle all outlets</a></td></tr>

<tr><td align=center>Sequence delay: 1 sec.</td></tr>

</table>


</td>
</tr>
</table>

</body>
</html>
"""

    def __init__(self, args, infile, outfile):
        super().__init__(args, infile, outfile)
        self.plug = ["OFF"] * self.NUM_PLUGS
        self.authenticated = False

    def prompt(self):
        return "httppower> "

    def unknown(self, line):
        self.write("Error\n")

    @command(r"help")
    def help(self):
        self.write(
            "Commands are:\n auth admin:admin\n get\n post outlet [1-8]=ON|OFF\n"
        )

    @command(r"auth admin:admin")
    def auth(self):
        self.authenticated = True

    @command(r"get")
    def get(self):
        if not self.authenticated:
            return self.unknown("")
        self.write(self.GET % tuple(self.plug))

    @command(r"post outlet (\d+)=(ON|OFF)")
    def post(self, arg, state):
        n = int(arg) - 1
        if not self.authenticated or not 0 <= n < self.NUM_PLUGS:
            return self.unknown("")
        self.plug[n] = state
        self.write(self.POST)


@model("cyclades-pm8", "cyclades-pm10", "cyclades-pm20", "cyclades-pm42")
class Cyclades(Device):
    """Cyclades AlterPath PM8, PM10, PM20, or PM42.

    Log in as admin with password pm8.  Plugs are numbered from 1, and
    "1-N" names all N plugs.  "exit" pauses for a second and returns to
    the login prompt.  Only the commands the device scripts use are
    simulated.
    """

    PLUGS = {
        "cyclades-pm8": 8,
        "cyclades-pm10": 10,
        "cyclades-pm20": 20,
        "cyclades-pm42": 42,
    }
    BANNER = (
        "AlterPath PM\n"
        "Copyright (c) 2002-2003 Cyclades Corporation\n"
        "V 1.0.9a Jun 26, 2003\n\n"
    )
    BANNER_PM42 = (
        "AlterPath PM\n"
        "Copyright (c) 2007 Avocent Corporation\n"
        "V 1.9.1 May 2, 2007\n"
        "[PM]: IPDU: 1\n"
        "[PM]: OUT: 42\n"
    )

    def __init__(self, args, infile, outfile):
        super().__init__(args, infile, outfile)
        self.pm42 = self.model == "cyclades-pm42"
        self.num_plugs = self.PLUGS[self.model]
        self.plug = ["OFF"] * self.num_plugs
        self.all = "1-%d" % self.num_plugs
        self.state = "user"
        self.user = None

    def banner(self):
        return self.BANNER_PM42 if self.pm42 else self.BANNER

    def prompt(self):
        return {"user": "Username: ", "password": "Password: "}.get(self.state, "pm>")

    def unknown(self, line):
        self.write("Input error\r\n\r\n")

    def dispatch(self, line):
        if self.state == "user":
            self.user = line
            self.state = "password"
        elif self.state == "password":
            ok = self.user == "admin" and line == "pm8"
            self.state = "command" if ok else "user"
        else:
            super().dispatch(line)

    def plugs(self, arg):
        """Convert "N" or the all-plugs range to indices, or None."""
        if arg == self.all:
            return list(range(self.num_plugs))
        if arg.isdigit() and 1 <= int(arg) <= self.num_plugs:
            return [int(arg) - 1]
        return None

    @command(r"")
    def empty(self):
        pass

    @command(r"exit")
    def exit(self):
        time.sleep(1)
        self.state = "user"
        self.write(self.banner())

    @command(r"status (\S+)")
    def status(self, arg):
        if arg != self.all:
            return self.unknown(arg)
        # Outlets 1-10 are right aligned and 11 and up are left aligned,
        # as on the PM20 and PM42.
        if self.pm42:
            self.write(
                " Outlet Name" + " " * 20 + "Status          Interval (s)    Users\n"
            )
            suffix = "    0.0"
        else:
            self.write(" Outlet         Name            Status          Users\n")
            suffix = ""
        for i, state in enumerate(self.plug):
            n = i + 1
            if self.pm42 or n > 10:
                col = " %-31d" % n
            else:
                col = "%2d%30s" % (n, "")
            self.write("%sUnlocked %s%s\n" % (col, state, suffix))

    @command(r"(on|off) (\S+)")
    def onoff(self, cmd, arg):
        plugs = self.plugs(arg)
        if plugs is None:
            return self.unknown(arg)
        if cmd == "on":
            state = "ON " if self.pm42 else "ON"
        else:
            state = "OFF"
        for n in plugs:
            self.plug[n] = state
            self.write("%d: Outlet turned %s.\n" % (n + 1, cmd))


@model("ipmipower")
class Ipmipower(Device):
    """FreeIPMI ipmipower in interactive mode, controlling a set of hosts.

    Only the commands that ipmipower.dev uses are simulated.  With
    --auth-failure, the first status reply is an authentication error
    (issue #14).
    """

    def __init__(self, args, infile, outfile):
        super().__init__(args, infile, outfile)
        self.auth_failure = args.auth_failure
        self.power = {host: "off" for host in expand_hostlist(args.hostname)}

    @classmethod
    def add_arguments(cls, parser):
        parser.add_argument(
            "-h",
            "--hostname",
            required=True,
            metavar="HOSTLIST",
            help="hosts to control",
        )
        parser.add_argument(
            "-A",
            "--auth-failure",
            action="store_true",
            help="fail authentication on the first status query",
        )

    def prompt(self):
        return "ipmipower> "

    def unknown(self, line):
        self.write('unknown command - type "help"\n')

    def hosts(self, arg):
        return expand_hostlist(arg) if arg else list(self.power)

    @command(r"")
    def empty(self):
        pass

    @command(r"quit")
    def quit(self):
        self.running = False

    @command(r"stat(?: (\S+))?")
    def stat(self, arg):
        for host in self.hosts(arg):
            if host not in self.power:
                result = "invalid hostname"
            elif self.auth_failure:
                # The error string contains "on" (issue #14).
                result = "password verification timeout"
                self.auth_failure = False
            else:
                result = self.power[host]
            self.printf("%s: %s", host, result)

    @command(r"(on|off)(?: (\S+))?")
    def onoff(self, cmd, arg):
        for host in self.hosts(arg):
            if host in self.power:
                self.power[host] = cmd
                self.printf("%s: ok", host)
            else:
                self.printf("%s: invalid hostname", host)


class SunSP(Device):
    """Base class for Sun service processors with a login sequence.

    --access ssh starts at the password prompt, serial at the login
    prompt, and serial_loggedin at the command prompt.  Wrong input at
    the login or password prompt repeats that prompt.
    """

    LOGIN_PROMPT = "SUNSP00144FEE320F login: "
    USER = None
    PASSWORD_PROMPT = None
    PASSWORD = None
    PROMPT = None
    BANNER = None

    def __init__(self, args, infile, outfile):
        super().__init__(args, infile, outfile)
        self.state = {
            "serial": "login",
            "ssh": "password",
            "serial_loggedin": "command",
        }[args.access]
        self.power = "Off"

    @classmethod
    def add_arguments(cls, parser):
        parser.add_argument(
            "-a",
            "--access",
            choices=["ssh", "serial", "serial_loggedin"],
            required=True,
            help="how the session starts",
        )

    def prompt(self):
        if self.state == "login":
            return self.LOGIN_PROMPT
        if self.state == "password":
            return self.PASSWORD_PROMPT
        return self.PROMPT

    def dispatch(self, line):
        if self.state == "login":
            if line == self.USER:
                self.state = "password"
        elif self.state == "password":
            if line == self.PASSWORD:
                self.state = "command"
                self.write(self.BANNER)
        else:
            super().dispatch(line)

    @command(r"exit")
    def exit(self):
        self.running = False


@model("ilom")
class Ilom(SunSP):
    """Sun Integrated Lights Out Manager (ILOM).

    Log in as root with password changeme.  Only the commands that
    ilom.dev uses are simulated.
    """

    USER = "root"
    PASSWORD_PROMPT = "Password: "
    PASSWORD = "changeme"
    PROMPT = " -> "
    BANNER = (
        "\nSun(TM) Integrated Lights Out Manager\n\n"
        "Version 2.0.2.3\n\n"
        "Copyright 2007 Sun Microsystems, Inc. All rights reserved.\n"
        "Use is subject to license terms.\n\n"
        "Warning: password is set to factory default.\n\n"
    )
    PROPERTIES = (
        "  /SYS\n"
        "    Properties:\n"
        "        type = Host System\n"
        "        chassis_name = SUN FIRE X4140\n"
        "        chassis_part_number = 540-7618-XX\n"
        "        chassis_serial_number = 0226LHF-0823A600HM\n"
        "        chassis_manufacturer = SUN MICROSYSTEMS\n"
        "        product_name = SUN FIRE X4140\n"
        "        product_part_number = 602-4125-01\n"
        "        product_serial_number = 0826QAD075\n"
        "        product_manufacturer = SUN MICROSYSTEMS\n"
        "        power_state = %s\n\n\n"
    )

    def unknown(self, line):
        self.write(
            "Invalid command '%s' - type help for a list of commands.\n\n" % line
        )

    @command(r"show -d properties /SYS")
    def show(self):
        self.write(self.PROPERTIES % self.power)

    @command(r"start -script /SYS")
    def start(self):
        if self.power == "Off":
            self.power = "On"
            self.write("Starting /SYS\n\n")
        else:
            self.write("start: Target already started\n\n")

    @command(r"stop -script -force /SYS")
    def stop(self):
        if self.power == "On":
            self.power = "Off"
            self.write("Stopping /SYS immediately\n\n")
        else:
            self.write("stop: Target already stopped\n\n")

    @command(r"reset -script /SYS")
    def reset(self):
        if self.power == "On":
            self.write("Performing hard reset on /SYS\n\n")
        else:
            self.write(
                "Performing hard reset on /SYS failed\n"
                "reset: Target already stopped\n\n"
            )


@model("lom")
class Lom(SunSP):
    """Sun IPMI v1.5 service processor (LOM).

    Log in as admin with password admin.  Only the commands that lom.dev
    uses are simulated.
    """

    USER = "admin"
    PASSWORD_PROMPT = "admin@paradise-sp's password: "
    PASSWORD = "admin"
    PROMPT = "paradise $ "
    BANNER = "\nSun Microsystems\nIPMI v1.5 Service Processor\n\nVersion:  V2.1.0.16\n"

    def unknown(self, line):
        self.write("%s: not found\n" % line)

    @command(r"platform get power state")
    def get(self):
        self.printf("%s", self.power)

    @command(r"platform set power state -W -f -q (on|off)")
    def set(self, state):
        state = state.capitalize()
        if self.power != state:
            self.power = state
            self.printf("Scheduled platform %s", state.lower())


@model("openbmc")
class OpenBMC(Device):
    """OpenBMC REST API, as driven through httppower.

    This simulates httppower talking to the BMC, so commands are
    httppower's "get", "post", and "put", and replies are JSON.  Only the
    URLs that openbmc.dev uses are simulated.
    """

    UNAUTHENTICATED = (
        '{\n"data": {\n"description": "Login required"\n},\n'
        '"message": "401 Unauthorized",\n"status": "error"\n}\n'
    )

    def __init__(self, args, infile, outfile):
        super().__init__(args, infile, outfile)
        self.authenticated = False
        self.power = False

    def prompt(self):
        return "httppower> "

    def unknown(self, line):
        self.write("Error\n")

    def reply(self, data):
        self.write('{\n"data": %s,\n"message": "200 OK",\n"status": "ok"\n}\n' % data)

    @command(r"post login \S+")
    def login(self):
        self.authenticated = True
        self.reply("\"User 'root' logged in\"")

    @command(r"post logout \S+")
    def logout(self):
        if self.authenticated:
            self.authenticated = False
            self.reply("\"User 'root' logged in\"")
        else:
            self.reply('"No user logged in"')

    @command(r"get (\S+)")
    def get(self, url):
        if not self.authenticated:
            return self.write(self.UNAUTHENTICATED)
        if "CurrentPowerState" not in url:
            return self.unknown(url)
        state = "On" if self.power else "Off"
        self.reply('"xyz.openbmc_project.State.Chassis.PowerState.%s"' % state)

    @command(r"put xyz/openbmc_project/state/host0/attr/RequestedHostTransition (\S+)")
    def transition(self, data):
        if not self.authenticated:
            return self.write(self.UNAUTHENTICATED)
        if "On" in data or "Reboot" in data:
            self.power = True
        elif "Off" in data:
            self.power = False
        else:
            return self.unknown(data)
        self.reply("null")


@model("redfish")
class Redfish(Device):
    """Redfish API, as driven through httppower.

    This simulates httppower talking to a Redfish BMC, so commands are
    httppower's "auth", "get", and "post", and replies are JSON.  Only the
    URLs that redfish-supermicro.dev uses are simulated.  Credentials are
    not checked.
    """

    def __init__(self, args, infile, outfile):
        super().__init__(args, infile, outfile)
        self.power = False

    def prompt(self):
        return "httppower> "

    def unknown(self, line):
        self.write("Error\n")

    def reply(self):
        self.write('{\n"PowerState":"%s",\n}\n' % ("On" if self.power else "Off"))

    @command(r"auth \S+")
    def auth(self):
        pass

    @command(r"get (\S+)")
    def get(self, url):
        if "redfish" not in url:
            return self.unknown(url)
        self.reply()

    @command(r"post redfish/v1/Systems/1/Actions/ComputerSystem.Reset (\S+)")
    def reset(self, data):
        if "On" in data or "ForceRestart" in data:
            self.power = True
        elif "ForceOff" in data:
            self.power = False
        else:
            return self.unknown(data)
        self.reply()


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
        # Only --help, so a model can use -h, as ipmipower does.
        p = sub.add_parser(
            name, help=(cls.__doc__ or "").split("\n")[0], add_help=False
        )
        p.add_argument("--help", action="help", help="show this help message")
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
